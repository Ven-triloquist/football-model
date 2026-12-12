"""Faster results from football-data.org (free plan, needs a free API key).

football-data.co.uk, our main source, publishes results in batches (seen: Monday night for the weekend).
football-data.org has them minutes after full time. Results from here are provisional: when the same
match arrives from football-data.co.uk, log_and_settle settles it again from that file.

Team names differ between the two sites ("Nott'm Forest" vs "Nottingham Forest FC"), so a match is
paired by league, date, kick-off time and both team names together, and only when one pairing is
clearly best.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
import urllib.request
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher

from . import data

API = "https://api.football-data.org/v4"
COMPETITIONS = {   # our league key -> football-data.org competition code
    "premier_league": "PL", "la_liga": "PD", "bundesliga": "BL1", "serie_a": "SA",
    "ligue_1": "FL1", "primeira_liga": "PPL", "eredivisie": "DED",
}
_NOISE = {"fc", "cf", "afc", "sc", "ac", "as", "ss", "ssc", "us", "sv", "vfb", "vfl", "tsg", "rc", "rcd", "ud",
          "cd", "sd", "ca", "fk", "bv", "club", "de", "calcio", "futbol", "football", "1", "1.", "04", "05",
          "1846", "1899", "1909", "1910", "1913"}
MIN_SCORE, MIN_MARGIN, MIN_SIDE = 1.2, 0.4, 0.5   # pair total, lead over the runner-up, each team alone


def api_key() -> str | None:
    return os.environ.get("FOOTBALL_DATA_ORG_KEY") or None


def _get(path: str, key: str) -> dict:
    req = urllib.request.Request(f"{API}{path}", headers={"X-Auth-Token": key, "User-Agent": "football-model"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def matches(league: str, since: date, until: date, key: str) -> list[dict]:
    """Every match of one league between two dates, whatever its status, flattened.

    One request gives both the scores and, for a match that has none yet, why: its status there
    (TIMED, IN_PLAY, PAUSED, POSTPONED ...)."""
    d = _get(f"/competitions/{COMPETITIONS[league]}/matches"
             f"?dateFrom={since.isoformat()}&dateTo={until.isoformat()}", key)
    out = []
    for m in d.get("matches", []):
        ft, ht = (m.get("score") or {}).get("fullTime") or {}, (m.get("score") or {}).get("halfTime") or {}
        out.append({"utc": m.get("utcDate", ""), "status": m.get("status", ""),
                    "home": _names(m.get("homeTeam")), "away": _names(m.get("awayTeam")),
                    "fthg": ft.get("home"), "ftag": ft.get("away"), "hthg": ht.get("home"), "htag": ht.get("away")})
    return out


def done(m: dict) -> bool:
    """Finished with a final score (a match without a half-time score still counts)."""
    return m.get("status", "FINISHED") == "FINISHED" and None not in (m.get("fthg"), m.get("ftag"))


def finished(league: str, since: date, until: date, key: str) -> list[dict]:
    """Finished matches of one league between two dates."""
    return [m for m in matches(league, since, until, key) if done(m)]


def _names(team: dict | None) -> list[str]:
    team = team or {}
    return [n for n in (team.get("shortName"), team.get("name"), team.get("tla")) if n]


def _norm(s: str) -> list[str]:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().replace("'", "")
    toks = [t for t in re.split(r"[^a-z0-9.]+", s) if t]
    return [t for t in toks if t not in _NOISE] or toks


def similarity(ours: str, theirs: list[str]) -> float:
    """0..1: how well one of our team names fits one of theirs (full name, short name or code)."""
    a = _norm(ours)
    best = 0.0
    for name in theirs:
        b = _norm(name)
        if not a or not b:
            continue
        ratio = SequenceMatcher(None, " ".join(a), " ".join(b)).ratio()
        prefix = sum(any(y.startswith(x) or x.startswith(y) for y in b) for x in a) / len(a)
        best = max(best, ratio, prefix)
    return best


def pair(entry: dict, candidates: list[dict]) -> dict | None:
    """The candidate that is clearly this logged match, or None."""
    ko = data.uk_to_utc(date.fromisoformat(entry["date"]), entry.get("time") or "")
    scored = []
    for c in candidates:
        sh, sa = similarity(entry["home"], c["home"]), similarity(entry["away"], c["away"])
        if min(sh, sa) < MIN_SIDE:   # both teams must fit: "Milan" alone also fits "Internazionale Milano"
            continue
        s = sh + sa
        try:
            same_time = ko is not None and datetime.fromisoformat(c["utc"].replace("Z", "+00:00")) == ko
        except ValueError:
            same_time = False
        scored.append((s + (0.5 if same_time else 0.0), c))
    scored.sort(key=lambda t: t[0], reverse=True)
    if not scored or scored[0][0] < MIN_SCORE:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < MIN_MARGIN:
        return None
    return scored[0][1]


def once_per_league(today: date, fetch=matches, days: int = 14):
    """One request per league and run (the free plan allows 10 a minute): the last `days` days, filtered."""
    got: dict[str, list[dict]] = {}

    def cached(league: str, since: date, until: date, key: str) -> list[dict]:
        if league not in got:
            got[league] = fetch(league, today - timedelta(days=days), today, key)
        return [m for m in got[league] if since.isoformat() <= m["utc"][:10] <= until.isoformat()]
    return cached


def scores(cards: list, now: datetime, key: str | None = None, fetch=matches, days: int = 3,
           stats: dict | None = None) -> list[dict]:
    """Final scores for matches that kicked off in the last few days, saved in the log or not.

    `stats`, if given, gets per league: kicked off / finished at football-data.org / paired (or the error)."""
    key = key or api_key()
    if not key:
        return []
    today = now.date()
    by_league: dict[str, list] = {}
    for c in cards:
        ko = data.uk_to_utc(date.fromisoformat(c.date), c.time or "")
        if c.league in COMPETITIONS and ko is not None and ko <= now and c.date >= (today - timedelta(days=days)).isoformat():
            by_league.setdefault(c.league, []).append(c)
    out = []
    for league, cs in by_league.items():
        try:
            matches = fetch(league, today - timedelta(days=days + 1), today, key)
        except Exception as ex:   # a missing score only means the card shows no score yet
            if stats is not None:
                stats[league] = f"error: {ex}"
            continue
        n0, notes = len(out), []
        over = [m for m in matches if done(m)]
        for c in cs:
            e = {"date": c.date, "time": c.time, "home": c.home, "away": c.away}
            m = pair(e, [m for m in over if m["utc"][:10] == c.date])
            if m:
                out.append({"league": league, "date": c.date, "home": c.home, "away": c.away,
                            "fthg": m["fthg"], "ftag": m["ftag"], "hthg": m["hthg"], "htag": m["htag"],
                            "src": "football-data.org"})
                continue
            any_status = pair(e, [m for m in matches if m["utc"][:10] == c.date])
            notes.append(f"{c.home} v {c.away}: " + ((any_status.get("status") or "?") if any_status else "not found there"))
        if stats is not None:
            stats[league] = (f"{len(cs)} kicked off, {len(over)} finished there, {len(out) - n0} paired"
                             + "".join(f"; {n}" for n in notes))
    return out


def settle(log: dict, today: date, key: str | None = None, fetch=matches) -> dict:
    """Settle open log entries from football-data.org. Returns counts per league; skips without a key."""
    key = key or api_key()
    if not key:
        return {}
    from .predict import settle_entry
    open_by_league: dict[str, list[dict]] = {}
    for e in log.values():
        if e.get("hit") is None and e["date"] <= today.isoformat() and e["league"] in COMPETITIONS:
            open_by_league.setdefault(e["league"], []).append(e)
    counts = {}
    for league, entries in open_by_league.items():
        since = min(date.fromisoformat(e["date"]) for e in entries)
        since = max(since, today - timedelta(days=14))
        try:
            matches = fetch(league, since, today, key)
        except Exception as ex:   # one league failing must not stop the others
            counts[league] = f"error: {ex}"
            continue
        n = 0
        for e in entries:
            same_day = [m for m in matches if m["utc"][:10] == e["date"] and done(m)]
            m = pair(e, same_day)
            if m and None not in (m["hthg"], m["htag"]):   # settling needs the half-time score too
                settle_entry(e, m["fthg"], m["ftag"], m["hthg"], m["htag"], src="football-data.org")
                n += 1
        counts[league] = n
    return counts
