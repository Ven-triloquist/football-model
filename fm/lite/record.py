"""Track record: how the model's past predictions did, against the results and against the bookmaker.

Two sources, never mixed:
- live: every match saved before kick-off by the scheduled job on GitHub (fm/lite/scheduled.py,
  .github/workflows/live-log.yml), settled from results. One record for every device: the app
  downloads it from the live-log branch (LIVE_URL) and keeps the last copy for when it is offline.
- backtest: the walk-forward test seasons 2020/21 onward, bundled as backtest_record.csv.gz
  (written by `python -m fm export-record`). Every prediction there was made with data from
  before the match only, by the full model with the same tuned settings the app uses.

Both are scored by the same code, with the app's own pick rule and value-flag rule.
"""
from __future__ import annotations

import csv
import gzip
import io
import math
from datetime import date, timedelta
from pathlib import Path

from . import data
from .predict import PICK_MARKETS, VALUE_EDGE, load_log

LIVE_URL = "https://raw.githubusercontent.com/Ven-triloquist/football-model/live-log/pick_log.json"
SCORES_URL = "https://raw.githubusercontent.com/Ven-triloquist/football-model/live-log/scores.json"

BACKTEST_FILE = Path(__file__).with_name("backtest_record.csv.gz")
GAP_FLAG = 0.10   # model and bookmaker differ by this much on home, draw or away: "check team news"
OUTCOME_NAMES = {"H": "home win", "D": "draw", "A": "away win"}
FIELDS = ["league", "season", "date", "home", "away", "pH", "pD", "pA", "pO25", "pick_key", "pick_p",
          "oH", "oD", "oA", "oO", "oU", "fthg", "ftag", "hthg", "htag"]
_NUM = {"pH", "pD", "pA", "pO25", "pick_p", "oH", "oD", "oA", "oO", "oU", "fthg", "ftag", "hthg", "htag"}


def _f(v):
    if v in (None, ""):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _row(d: dict, source: str) -> dict:
    r = {k: (_f(d.get(k)) if k in _NUM else d.get(k)) for k in FIELDS}
    r["source"] = source
    r["v"] = d.get("v")                       # live only: app version that saved it (None = 0.4.0 or earlier)
    if r["pick_p"] is None:
        r["pick_p"] = _f(d.get("p"))          # live log stores the pick probability as "p"
    if r["pick_key"] in PICK_MARKETS and None not in (r["fthg"], r["ftag"], r["hthg"], r["htag"]):
        r["hit"] = bool(PICK_MARKETS[r["pick_key"]][1](r["fthg"], r["ftag"], r["hthg"], r["htag"]))
    else:
        r["hit"] = None
    return r


def load_backtest() -> list[dict]:
    if not BACKTEST_FILE.exists():
        return []
    with gzip.open(BACKTEST_FILE, "rt", encoding="utf-8", newline="") as fh:
        return [_row(d, "backtest") for d in csv.DictReader(fh)]


def _live_rows(log: dict) -> list[dict]:
    out = []
    for e in log.values():
        r = _row(e, "live")
        if r["hit"] is None and e.get("hit") is not None:   # entries logged before 0.3.0 kept no half-time score
            r["hit"] = bool(e["hit"])
        r["provisional"] = e.get("src") == "football-data.org"
        out.append(r)
    return out


def load_live(cache: Path | None = None) -> list[dict]:
    """The pick log in a cache folder (the scheduled job's own working copy)."""
    return _live_rows(load_log(cache))


def shared_live_path(cache: Path | None = None) -> Path:
    return (cache or data.default_cache_dir()) / "live_log.json"


def fetch_shared_live(cache: Path | None = None) -> None:
    """Download the shared live log; on failure the last copy stays (raises only if there is none)."""
    data.fetch(LIVE_URL, shared_live_path(cache), max_age_h=0)


def load_shared_live(cache: Path | None = None) -> list[dict]:
    """The shared live log as last downloaded; empty before the first download."""
    import json
    p = shared_live_path(cache)
    try:
        return _live_rows(json.loads(p.read_text()))
    except (OSError, ValueError):
        return []


def scores_path(cache: Path | None = None) -> Path:
    return (cache or data.default_cache_dir()) / "scores.json"


def fetch_scores(cache: Path | None = None) -> None:
    """Download the recent final scores the scheduled job writes; keeps the last copy on failure."""
    import json
    p = scores_path(cache)
    try:
        body = data._download(SCORES_URL)
        json.loads(body)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
    except Exception:
        if not p.exists():
            raise


def load_scores(cache: Path | None = None) -> dict:
    """(league, date, home, away) -> final score, from the job's scores file and the settled live log.

    The live log wins: once football-data.co.uk has a match, that result replaces football-data.org's."""
    import json
    out: dict = {}
    try:
        for s in json.loads(scores_path(cache).read_text()).get("scores", []):
            out[(s["league"], s["date"], s["home"], s["away"])] = {**s, "provisional": True}
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    for r in load_shared_live(cache):
        if r["fthg"] is not None and r["ftag"] is not None:
            out[(r["league"], r["date"], r["home"], r["away"])] = {
                "fthg": r["fthg"], "ftag": r["ftag"], "hthg": r["hthg"], "htag": r["htag"],
                "provisional": r.get("provisional", False)}
    return out


def load_schedule(cache: Path | None = None) -> dict | None:
    """When the scheduled job runs ({"runs_per_day": n, "slots_utc": ["HH:MM", ...]}), as it last said."""
    import json
    try:
        sch = json.loads(scores_path(cache).read_text()).get("schedule")
        return sch if isinstance(sch, dict) and isinstance(sch.get("slots_utc"), list) else None
    except (OSError, ValueError, AttributeError):
        return None


def write_backtest(rows: list[dict], path: Path = BACKTEST_FILE) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: (round(r[k], 4) if isinstance(r.get(k), float) else r.get(k)) for k in FIELDS})
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as fh:
        fh.write(buf.getvalue().encode("utf-8"))   # fixed mtime: same rows give the same bytes


# ------------------------------------------------------------------------------------- filters
def select(rows: list[dict], league: str | None = None, period: str = "all",
           today: date | None = None, version: str = "all") -> list[dict]:
    """period: 'all', '7d', '30d', '90d', or a season like '2024/25'. version: 'all', a version
    like '0.5.0', or 'old' for live entries saved before versions were recorded."""
    today = today or date.today()
    out = [r for r in rows if league in (None, "all") or r["league"] == league]
    if version != "all":
        out = [r for r in out if (r.get("v") or "old") == version]
    if period.endswith("d") and period[:-1].isdigit():
        since = (today - timedelta(days=int(period[:-1]))).isoformat()
        out = [r for r in out if r["date"] >= since]
    elif period != "all":
        out = [r for r in out if r.get("season") == period]
    return out


# ------------------------------------------------------------------------------------- scoring
def _result(r) -> str | None:
    if r["fthg"] is None or r["ftag"] is None:
        return None
    return "H" if r["fthg"] > r["ftag"] else ("A" if r["fthg"] < r["ftag"] else "D")


def rps(pH: float, pD: float, pA: float, res: str) -> float:
    """Ranked probability score for an ordered home/draw/away forecast. Lower is better."""
    yH, yD = float(res == "H"), float(res == "D")
    return 0.5 * ((pH - yH) ** 2 + (pH + pD - yH - yD) ** 2)


def devig(*odds: float) -> list[float]:
    inv = [1 / o for o in odds]
    s = sum(inv)
    return [x / s for x in inv]


def book_probs(oH, oD, oA) -> list[float] | None:
    """Bookmaker home/draw/away probabilities with the margin removed, or None without three prices."""
    if not all(isinstance(o, (int, float)) and o > 1 for o in (oH, oD, oA)):
        return None
    return devig(oH, oD, oA)


def biggest_gap(model: list[float], book: list[float]) -> tuple[float, str]:
    """Largest model-minus-bookmaker difference over home/draw/away, signed, with its outcome."""
    k = max(range(3), key=lambda i: abs(model[i] - book[i]))
    return model[k] - book[k], "HDA"[k]


def value_bets(r: dict) -> list[tuple[str, float, float, bool]]:
    """The app's value flags for one match: (market, odds, edge, won), flat 1 unit each."""
    res = _result(r)
    if res is None:
        return []
    goals = r["fthg"] + r["ftag"]
    pO = r["pO25"]
    cands = [("H", r["pH"], r["oH"], res == "H"), ("D", r["pD"], r["oD"], res == "D"),
             ("A", r["pA"], r["oA"], res == "A")]
    if pO is not None:
        cands += [("O2.5", pO, r["oO"], goals > 2.5), ("U2.5", 1 - pO, r["oU"], goals < 2.5)]
    out = []
    for k, p, o, won in cands:
        if p is not None and o and o > 1 and p * o - 1 >= VALUE_EDGE:
            out.append((k, o, p * o - 1, won))
    return out


def _ci90(xs: list[float]) -> tuple[float, float] | None:
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    h = 1.645 * sd / math.sqrt(n)
    return m - h, m + h


def summarize(rows: list[dict]) -> dict:
    settled = [r for r in rows if _result(r) is not None]
    # 1. model vs bookmaker on the same matches (1X2, bookmaker margin removed)
    both = [r for r in settled if None not in (r["pH"], r["pD"], r["pA"], r["oH"], r["oD"], r["oA"])]
    rm = [rps(r["pH"], r["pD"], r["pA"], _result(r)) for r in both]
    rb = [rps(*devig(r["oH"], r["oD"], r["oA"]), _result(r)) for r in both]
    closer = sum(a < b for a, b in zip(rm, rb))
    vs_book = {"n": len(both), "rps_model": (sum(rm) / len(rm)) if rm else None,
               "rps_book": (sum(rb) / len(rb)) if rb else None,
               "model_closer": (closer / len(both)) if both else None}
    # 1b. the matches where they disagree by GAP_FLAG or more on one outcome
    big = [i for i, r in enumerate(both)
           if abs(biggest_gap([r["pH"], r["pD"], r["pA"]], devig(r["oH"], r["oD"], r["oA"]))[0]) >= GAP_FLAG]
    disagree = {"n": len(big), "share": (len(big) / len(both)) if both else None,
                "rps_model": (sum(rm[i] for i in big) / len(big)) if big else None,
                "rps_book": (sum(rb[i] for i in big) / len(big)) if big else None,
                "model_closer": (sum(rm[i] < rb[i] for i in big) / len(big)) if big else None}
    # 2. betting every value flag at the listed odds, 1 unit each
    pnl = [(o - 1) if won else -1.0 for r in settled for _, o, _, won in value_bets(r)]
    ci = _ci90(pnl)
    bets = {"n": len(pnl), "profit": sum(pnl), "roi": (sum(pnl) / len(pnl)) if pnl else None,
            "roi_lo": ci[0] if ci else None, "roi_hi": ci[1] if ci else None}
    # 3. the pick: claimed vs hit, overall and by claimed band
    pk = [r for r in rows if r["hit"] is not None and r["pick_p"] is not None]
    picks = {"n": len(pk), "hits": sum(r["hit"] for r in pk),
             "hit_rate": (sum(r["hit"] for r in pk) / len(pk)) if pk else None,
             "claimed": (sum(r["pick_p"] for r in pk) / len(pk)) if pk else None,
             "bands": _bands([(r["pick_p"], r["hit"]) for r in pk], [0, .7, .74, .77, .8001]),
             "types": pick_types(pk)}
    # 4. every home/draw/away probability: does "40%" happen 40% of the time?
    pairs = []
    for r in settled:
        if None in (r["pH"], r["pD"], r["pA"]):
            continue
        res = _result(r)
        pairs += [(r["pH"], res == "H"), (r["pD"], res == "D"), (r["pA"], res == "A")]
    cal = _bands(pairs, [0, .1, .2, .3, .4, .5, .6, .7, 1.0001])
    return {"n": len(rows), "settled": len(settled), "vs_book": vs_book, "disagree": disagree, "bets": bets,
            "picks": picks,
            "calibration": cal}


FEW = 30   # fewer picks of a type than this: too few to say anything


def pick_types(pk: list[dict]) -> list[dict]:
    """Per pick type: how often it came true against what the model claimed, most picked first.

    Every type is only picked when it is the likeliest market up to 80%, so raw hit rates are alike by
    design; the verdict compares each type with its own claim and only says above/below when the gap is
    wider than chance alone would make it 95% of the time."""
    by: dict[str, list[dict]] = {}
    for r in pk:
        by.setdefault(r["pick_key"], []).append(r)
    out = []
    for k, g in by.items():
        n = len(g)
        hit, said = sum(r["hit"] for r in g) / n, sum(r["pick_p"] for r in g) / n
        margin = 1.96 * math.sqrt(max(said * (1 - said), 1e-9) / n)
        verdict = ("few" if n < FEW else "above" if hit - said > margin
                   else "below" if said - hit > margin else "in line")
        out.append({"key": k, "label": pick_label({"pick_key": k, "home": "Home team", "away": "Away team"}),
                    "n": n, "hits": sum(r["hit"] for r in g), "hit_rate": hit, "claimed": said,
                    "margin": margin, "verdict": verdict})
    return sorted(out, key=lambda t: (-t["n"], t["label"]))


def _bands(pairs, edges) -> list[dict]:
    out = []
    for lo, hi in zip(edges, edges[1:]):
        g = [(p, y) for p, y in pairs if lo <= p < hi]
        if g:
            out.append({"lo": lo, "hi": min(hi, 1.0), "n": len(g), "said": sum(p for p, _ in g) / len(g),
                        "happened": sum(y for _, y in g) / len(g)})
    return out


def pick_label(r: dict) -> str:
    k = r.get("pick_key")
    return PICK_MARKETS[k][0].format(home=r["home"], away=r["away"]) if k in PICK_MARKETS else (k or "")


def versions(rows: list[dict]) -> list[str]:
    """Versions present in live rows, newest first; 'old' for entries without one."""
    def key(v):
        return tuple(int(x) for x in v.split(".")) if v != "old" else (-1,)
    return sorted({r.get("v") or "old" for r in rows}, key=key, reverse=True)


def seasons(rows: list[dict]) -> list[str]:
    return sorted({r["season"] for r in rows if r.get("season")}, reverse=True)
