"""Stdlib-only data access: football-data.co.uk results + upcoming fixtures, cached on disk."""
from __future__ import annotations

import csv
import io
import os
import ssl
import sys
import time
import urllib.request
from datetime import date, datetime
from pathlib import Path

from .engine import Match

BASE = "https://www.football-data.co.uk"
LEAGUES = {  # key: (football-data division code, display name)
    "eredivisie": ("N1", "Eredivisie"),
    "premier_league": ("E0", "Premier League"),
    "la_liga": ("SP1", "La Liga"),
    "bundesliga": ("D1", "Bundesliga"),
    "serie_a": ("I1", "Serie A"),
    "ligue_1": ("F1", "Ligue 1"),
    "primeira_liga": ("P1", "Primeira Liga"),
}
from .params import PARAMS  # noqa: E402
BACKTESTED = set(PARAMS)   # leagues with a walk-forward backtest and tuned settings

ODDS_COLS = {"o_h": "B365H", "o_d": "B365D", "o_a": "B365A", "o_over25": "B365>2.5",
             "o_under25": "B365<2.5", "ah_line": "AHh", "o_ahh": "B365AHH", "o_aha": "B365AHA"}


def default_cache_dir() -> Path:
    base = os.environ.get("FLET_APP_STORAGE_DATA") or os.environ.get("FM_CACHE_DIR")
    p = Path(base) if base else Path.home() / ".football-model"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _ssl_contexts() -> list:
    """Certificate checks to try, in order.

    Windows/macOS: the OS verifier via `truststore` first. It sees certificates that antivirus
    HTTPS scanning adds to the Windows store and fetches missing intermediate certificates,
    as a browser does. Then the bundled `certifi` roots (Android's Python has no system store),
    then Python's own default. Verification is never switched off.
    """
    out = []
    if sys.platform in ("win32", "darwin"):
        try:
            import truststore
            out.append(truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
        except Exception:
            pass
    try:
        import certifi
        out.append(ssl.create_default_context(cafile=certifi.where()))
    except Exception:
        pass
    out.append(ssl.create_default_context())
    return out


def _is_cert_error(e: Exception) -> bool:
    return isinstance(e, ssl.SSLCertVerificationError) or isinstance(
        getattr(e, "reason", None), ssl.SSLCertVerificationError)


def _download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "football-model/0.2.1"})
    last = None
    for ctx in _ssl_contexts():
        try:
            with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
                return r.read()
        except Exception as e:
            if not _is_cert_error(e):
                raise
            last = e   # this verifier rejected the certificate: try the next one
    raise last


def fetch(url: str, path: Path, max_age_h: float = 6.0) -> bytes:
    """Download with a disk cache. Falls back to the cached copy when offline."""
    if path.exists() and (time.time() - path.stat().st_mtime) < max_age_h * 3600:
        return path.read_bytes()
    try:
        body = _download(url)
        if len(body) > 200:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            return body
    except Exception:
        if path.exists():
            return path.read_bytes()
        raise
    return path.read_bytes() if path.exists() else body


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def _date(s: str) -> date | None:
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(s.strip(), fmt).date()
        except (ValueError, AttributeError):
            pass
    return None


def parse_rows(body: bytes, division: str | None = None, season: str = "") -> list[Match]:
    text = body.decode("utf-8-sig", errors="replace")
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        if division and r.get("Div") != division:
            continue
        d = _date(r.get("Date", ""))
        if not d or not r.get("HomeTeam"):
            continue
        m = Match(date=d, home=r["HomeTeam"].strip(), away=r["AwayTeam"].strip(),
                  fthg=_num(r.get("FTHG")), ftag=_num(r.get("FTAG")),
                  hthg=_num(r.get("HTHG")), htag=_num(r.get("HTAG")),
                  hs=_num(r.get("HS")), as_=_num(r.get("AS")), hst=_num(r.get("HST")), ast=_num(r.get("AST")),
                  hxg=_num(r.get("HxG")), axg=_num(r.get("AxG")), season=season)
        m.odds = {k: _num(r.get(c)) for k, c in ODDS_COLS.items()}
        m.odds["time"] = (r.get("Time") or "").strip()
        out.append(m)
    return out


def season_code(start_year: int) -> str:
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def current_season_start(today: date) -> int:
    return today.year if today.month >= 7 else today.year - 1


def load_history(league: str, today: date, n_seasons: int = 4, cache: Path | None = None) -> list[Match]:
    cache = cache or default_cache_dir()
    code = LEAGUES[league][0]
    start = current_season_start(today)
    matches, last_error = [], None
    for y in range(start - n_seasons + 1, start + 1):
        s = season_code(y)
        url = f"{BASE}/mmz4281/{s}/{code}.csv"
        # past seasons never change: keep for a year; current season: refresh every 6 h
        age = 6.0 if y == start else 24 * 365
        try:
            body = fetch(url, cache / league / f"{code}_{s}.csv", max_age_h=age)
        except Exception as e:
            last_error = e   # a single missing season is fine (e.g. a new season's file not yet up)
            continue
        matches += parse_rows(body, season=s)
    if not matches and last_error is not None:
        raise last_error   # nothing downloaded at all: report it instead of fitting on no data
    return sorted(matches, key=lambda m: m.date)


def load_fixtures(league: str, today: date, cache: Path | None = None) -> list[Match]:
    cache = cache or default_cache_dir()
    body = fetch(f"{BASE}/fixtures.csv", cache / "fixtures.csv", max_age_h=3.0)
    code = LEAGUES[league][0]
    return [m for m in parse_rows(body, division=code) if m.date >= today]


def promoted(history: list[Match]) -> set[str]:
    seasons = sorted({m.season for m in history})
    if len(seasons) < 2:
        return set()
    cur = {m.home for m in history if m.season == seasons[-1]}
    prev = {m.home for m in history if m.season == seasons[-2]}
    return cur - prev
