"""Daily cards: probabilities, one pick per match, value flags, and a self-settling pick log.

Shared by `python -m fm predict` and both apps, so every surface shows the same numbers.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from . import data, engine
from .params import PARAMS
from .version import VERSION

PICK_CAP = 0.80          # the pick is the most likely market at or below this probability
VALUE_EDGE = 0.05        # flag a price when model EV >= 5% (backtest: these edges did NOT pay)

# key -> (label template, settle(fthg, ftag, hthg, htag) -> bool)
PICK_MARKETS = {
    "H": ("{home} to win", lambda h, a, hh, ha: h > a),
    "A": ("{away} to win", lambda h, a, hh, ha: a > h),
    "D": ("Draw", lambda h, a, hh, ha: h == a),
    "O1.5": ("Over 1.5 goals", lambda h, a, hh, ha: h + a > 1.5),
    "O2.5": ("Over 2.5 goals", lambda h, a, hh, ha: h + a > 2.5),
    "U2.5": ("Under 2.5 goals", lambda h, a, hh, ha: h + a < 2.5),
    "O3.5": ("Over 3.5 goals", lambda h, a, hh, ha: h + a > 3.5),
    "U3.5": ("Under 3.5 goals", lambda h, a, hh, ha: h + a < 3.5),
    "BTTS": ("Both teams to score", lambda h, a, hh, ha: h > 0 and a > 0),
    "H_O0.5": ("{home} to score", lambda h, a, hh, ha: h > 0),
    "A_O0.5": ("{away} to score", lambda h, a, hh, ha: a > 0),
    "H_O1.5": ("{home} over 1.5 goals", lambda h, a, hh, ha: h > 1.5),
    "A_O1.5": ("{away} over 1.5 goals", lambda h, a, hh, ha: a > 1.5),
    "H_U1.5": ("{home} under 1.5 goals", lambda h, a, hh, ha: h < 1.5),
    "A_U1.5": ("{away} under 1.5 goals", lambda h, a, hh, ha: a < 1.5),
    "H_U2.5": ("{home} under 2.5 goals", lambda h, a, hh, ha: h < 2.5),
    "A_U2.5": ("{away} under 2.5 goals", lambda h, a, hh, ha: a < 2.5),
    "1H_O0.5": ("Goal in the 1st half", lambda h, a, hh, ha: hh + ha > 0.5),
    "1H_U1.5": ("Under 1.5 1st-half goals", lambda h, a, hh, ha: hh + ha < 1.5),
    "2H_O0.5": ("Goal in the 2nd half", lambda h, a, hh, ha: (h - hh) + (a - ha) > 0.5),
    "2H_O1.5": ("Over 1.5 2nd-half goals", lambda h, a, hh, ha: (h - hh) + (a - ha) > 1.5),
    "2H_U1.5": ("Under 1.5 2nd-half goals", lambda h, a, hh, ha: (h - hh) + (a - ha) < 1.5),
}


@dataclass
class Card:
    league: str
    date: str
    time: str
    home: str
    away: str
    p_home: float
    p_draw: float
    p_away: float
    band: dict
    xg_home: float
    xg_away: float
    top_score: str
    pick_key: str
    pick_label: str
    pick_p: float
    pick_odds: float | None
    values: list = field(default_factory=list)   # [{market, odds, p, edge}]
    markets: dict = field(default_factory=dict)
    promoted: list = field(default_factory=list)
    odds: dict = field(default_factory=dict)      # {oH, oD, oA, oO, oU} when the fixture file has them
    scores: list = field(default_factory=list)    # 6x6 correct-score probabilities, home goals 0-5 by away 0-5


def choose_pick(mk: dict, home: str, away: str, cap: float = PICK_CAP) -> tuple[str, str, float]:
    best = max((k for k in PICK_MARKETS if mk.get(k, 0) <= cap), key=lambda k: mk[k])
    return best, PICK_MARKETS[best][0].format(home=home, away=away), mk[best]


def _odds_for(key: str, odds: dict) -> float | None:
    return {"H": odds.get("o_h"), "D": odds.get("o_d"), "A": odds.get("o_a"),
            "O2.5": odds.get("o_over25"), "U2.5": odds.get("o_under25")}.get(key)


def value_flags(M, mk: dict, odds: dict, home: str, away: str) -> list[dict]:
    out = []
    names = {"H": f"{home} to win", "D": "Draw", "A": f"{away} to win",
             "O2.5": "Over 2.5 goals", "U2.5": "Under 2.5 goals"}
    for k, label in names.items():
        o = _odds_for(k, odds)
        if o:
            out.append({"market": label, "odds": o, "p": mk[k], "edge": mk[k] * o - 1})
    line = odds.get("ah_line")
    if line is not None:
        for side, team, key in (("H", home, "o_ahh"), ("A", away, "o_aha")):
            o = odds.get(key)
            if o:
                l = line if side == "H" else -line
                out.append({"market": f"{team} {l:+g} (Asian handicap)", "odds": o, "p": None,
                            "edge": engine.ah_expected_return(M, line, side, o)})
    return [v for v in out if v["edge"] >= VALUE_EDGE]


def _inputs_key(hist, fixtures, today: date, league: str) -> str:
    """Everything the fit depends on; if this is unchanged the cached cards are still exact."""
    h = hashlib.sha1(f"{league}|{today}|{VERSION}|{json.dumps(PARAMS.get(league, {}), sort_keys=True)}".encode())
    for m in hist:
        h.update(f"{m.date}{m.home}{m.away}{m.fthg}{m.ftag}{m.hthg}{m.htag}{m.hxg}{m.axg}{m.hst}{m.ast}".encode())
    for f in fixtures:
        h.update(f"{f.date}{f.home}{f.away}{sorted(f.odds.items())}".encode())
    return h.hexdigest()


def _cards_path(cache: Path, league: str) -> Path:
    return cache / "cards" / f"{league}.json"


def cached_cards(league: str, cache: Path | None = None) -> tuple[list[Card], dict] | None:
    """The last cards computed for this league, for an instant start before any download."""
    p = _cards_path(cache or data.default_cache_dir(), league)
    try:
        d = json.loads(p.read_text())
        return [Card(**c) for c in d["cards"]], d["meta"]
    except Exception:
        return None


def build_cards(league: str, today: date | None = None, cache: Path | None = None,
                days_ahead: int = 7, now: datetime | None = None, log: bool = True) -> tuple[list[Card], dict]:
    """`now` (UTC) decides which matches have kicked off: the real time unless a caller (a test) sets it.
    It must not follow `today`: the app passes today's date, and midnight would let it save matches that
    already kicked off."""
    now = now or datetime.now(timezone.utc)
    today = today or date.today()
    cache = cache or data.default_cache_dir()
    hist = data.load_history(league, today, cache=cache)
    fixtures = [f for f in data.load_fixtures(league, today, cache=cache)
                if f.date <= today + timedelta(days=days_ahead)]
    key = _inputs_key(hist, fixtures, today, league)
    p = _cards_path(cache, league)
    try:
        d = json.loads(p.read_text())
        if d.get("key") != key:
            raise ValueError("stale")
        cards, meta = [Card(**c) for c in d["cards"]], d["meta"]
    except Exception:
        cards, meta = _fit_cards(league, hist, fixtures, today)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"key": key, "meta": meta, "cards": [asdict(c) for c in cards]}))
    if log:   # the scheduled job keeps the record; the app passes log=False and shows that record
        log_and_settle(cards, hist, cache, today, now)
    return cards, meta


def _fit_cards(league: str, hist, fixtures, today: date) -> tuple[list[Card], dict]:
    promo = data.promoted(hist)
    teams = {f.home for f in fixtures} | {f.away for f in fixtures}
    model = engine.fit(hist, today, extra_teams=teams, promoted=promo, **PARAMS.get(league, {}))
    cards = []
    for f in sorted(fixtures, key=lambda m: (m.date, m.odds.get("time", ""))):
        M = model.score_matrix(f.home, f.away)
        mk = engine.all_markets(M, model.s_home, model.s_away)
        key, label, p = choose_pick(mk, f.home, f.away)
        cards.append(Card(
            league=league, date=f.date.isoformat(), time=f.odds.get("time", ""), home=f.home, away=f.away,
            p_home=mk["H"], p_draw=mk["D"], p_away=mk["A"], band=model.band(f.home, f.away),
            xg_home=mk["xg_h"], xg_away=mk["xg_a"], top_score=mk["top_score"],
            pick_key=key, pick_label=label, pick_p=p, pick_odds=_odds_for(key, f.odds),
            values=value_flags(M, mk, f.odds, f.home, f.away),
            markets={k: round(v, 4) for k, v in mk.items() if isinstance(v, float)},
            promoted=sorted({f.home, f.away} & promo),
            odds={k: f.odds.get(c) for k, c in (("oH", "o_h"), ("oD", "o_d"), ("oA", "o_a"),
                                                ("oO", "o_over25"), ("oU", "o_under25"))},
            scores=[[round(M[x][y], 4) for y in range(6)] for x in range(6)]))
    meta = {"league": league, "asof": today.isoformat(), "n_train": model.n_train, "rho": model.rho,
            "backtested": league in data.BACKTESTED}
    return cards, meta


# ------------------------------------------------------------------------- pick log
def _log_path(cache: Path) -> Path:
    return cache / "pick_log.json"


def load_log(cache: Path | None = None) -> dict:
    p = _log_path(cache or data.default_cache_dir())
    return json.loads(p.read_text()) if p.exists() else {}


def kicked_off(c: "Card", today: date, now: datetime) -> bool:
    """True once the match has started (UTC); without a kick-off time, from the day after."""
    ko = data.uk_to_utc(date.fromisoformat(c.date), c.time) if c.time else None
    return ko <= now if ko else c.date < today.isoformat()


def log_and_settle(cards: list[Card], hist, cache: Path, today: date, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    log = load_log(cache)
    for c in cards:   # record / refresh only matches that have not kicked off yet
        k = f"{c.league}|{c.date}|{c.home}|{c.away}"
        if not kicked_off(c, today, now) and (k not in log or log[k].get("hit") is None):
            log[k] = {"league": c.league, "date": c.date, "time": c.time, "home": c.home, "away": c.away,
                      "v": VERSION, "saved": now.strftime("%Y-%m-%dT%H:%MZ"),
                      "pick_key": c.pick_key, "pick": c.pick_label, "p": round(c.pick_p, 4),
                      "odds": c.pick_odds, "hit": None, "score": None,
                      "pH": round(c.p_home, 4), "pD": round(c.p_draw, 4), "pA": round(c.p_away, 4),
                      "pO25": c.markets.get("O2.5"), **c.odds}
    results = {(m.date.isoformat(), m.home, m.away): m for m in hist if m.fthg is not None}
    for k, e in log.items():
        # open entries, and ones settled early from football-data.org: football-data.co.uk has the final word
        if e["hit"] is None or e.get("src") == "football-data.org":
            m = results.get((e["date"], e["home"], e["away"]))
            if m and m.hthg is not None:
                settle_entry(e, m.fthg, m.ftag, m.hthg, m.htag, src="football-data.co.uk")
    _log_path(cache).write_text(json.dumps(log, indent=1))
    return log


def settle_entry(e: dict, fthg, ftag, hthg, htag, src: str) -> None:
    """Score one log entry from a final and half-time score."""
    fthg, ftag, hthg, htag = int(fthg), int(ftag), int(hthg), int(htag)
    e["hit"] = bool(PICK_MARKETS[e["pick_key"]][1](fthg, ftag, hthg, htag))
    e["score"] = f"{fthg}-{ftag} (HT {hthg}-{htag})"
    e.update(fthg=fthg, ftag=ftag, hthg=hthg, htag=htag, src=src)


def track_record(league: str | None = None, days: int = 30, cache: Path | None = None,
                 today: date | None = None) -> dict:
    today = today or date.today()
    since = (today - timedelta(days=days)).isoformat()
    rows = [e for e in load_log(cache).values() if e["hit"] is not None and e["date"] >= since
            and (league is None or e["league"] == league)]
    n = len(rows)
    return {"n": n, "hits": sum(e["hit"] for e in rows),
            "hit_rate": (sum(e["hit"] for e in rows) / n) if n else None,
            "avg_claimed": (sum(e["p"] for e in rows) / n) if n else None, "days": days}


def cards_json(cards: list[Card], meta: dict) -> str:
    return json.dumps({"meta": meta, "cards": [asdict(c) for c in cards]}, indent=1)
