"""Stdlib-only data access: football-data.co.uk results + upcoming fixtures, cached on disk."""
from __future__ import annotations

import csv
import io
import os
import ssl
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .engine import Match
from .version import VERSION

BASE = "https://football-data.co.uk"   # www. only redirects here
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
    """Certificate checks to try, in order. Verification is never switched off.

    Windows/macOS: the OS verifier via `truststore` first; it sees certificates that antivirus
    HTTPS scanning adds to the system store and fetches missing intermediates itself, as a
    browser does. Then the bundled `certifi` roots (Android's Python has no system store), then
    Python's own default. Intermediates learned with `_learn_intermediates` are added to both.
    """
    out = []
    if sys.platform in ("win32", "darwin"):
        try:
            import truststore
            out.append(truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
        except Exception:
            pass
    extra = _extra_ca()
    plain = []
    try:
        import certifi
        plain.append(ssl.create_default_context(cafile=certifi.where()))
    except Exception:
        pass
    plain.append(ssl.create_default_context())
    for ctx in plain:
        if extra:
            # Learned intermediates only help build the chain: it must still end at a trusted root.
            ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_PARTIAL_CHAIN", 0)
            try:
                ctx.load_verify_locations(cadata=extra)
            except ssl.SSLError:
                pass
        out.append(ctx)
    return out


def _is_cert_error(e: Exception) -> bool:
    return isinstance(e, ssl.SSLCertVerificationError) or isinstance(
        getattr(e, "reason", None), ssl.SSLCertVerificationError)


# ---- missing intermediate certificates (what browsers do via "Authority Information Access") ----
_CA_ISSUERS_OID = bytes.fromhex("06082b06010505073002")   # id-ad-caIssuers


def _tlv(der: bytes, i: int) -> tuple[int, int, int]:
    """DER tag/length at i -> (tag, start of value, end of value)."""
    tag, n, j = der[i], der[i + 1], i + 2
    if n & 0x80:
        k = n & 0x7F
        n, j = int.from_bytes(der[j:j + k], "big"), j + k
    return tag, j, j + n


def _issuer_and_subject(der: bytes) -> tuple[bytes, bytes]:
    _, c0, _ = _tlv(der, 0)                 # Certificate
    _, t0, _ = _tlv(der, c0)                # TBSCertificate
    fields, i = [], t0
    tag, _, end = _tlv(der, i)
    if tag == 0xA0:                         # [0] version
        i = end
    for _ in range(5):                      # serial, signature alg, issuer, validity, subject
        _, s, e = _tlv(der, i)
        fields.append(der[i:e]); i = e
    return fields[2], fields[4]


def _ca_issuer_urls(der: bytes) -> list[str]:
    urls, i = [], 0
    while (i := der.find(_CA_ISSUERS_OID, i)) >= 0:
        j = i + len(_CA_ISSUERS_OID)
        if j < len(der) and der[j] == 0x86:   # [6] uniformResourceIdentifier
            _, s, e = _tlv(der, j)
            urls.append(der[s:e].decode("ascii", "replace"))
        i = j
    return urls


def _extra_ca_file() -> Path:
    return default_cache_dir() / "intermediates.pem"


def _extra_ca() -> str:
    try:
        f = _extra_ca_file()
        return f.read_text() if f.exists() else ""
    except OSError:
        return ""


def _server_cert(host: str, port: int = 443) -> bytes:
    """The server's own certificate, read without trusting it (only to find its issuer's URL)."""
    import socket
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=20) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            return tls.getpeercert(binary_form=True)


def _learn_intermediates(host: str, port: int = 443) -> bool:
    """Fetch the issuing certificates the server should have sent, as browsers do.

    Safe to fetch over plain HTTP: a fetched certificate is only used to build the chain,
    the chain must still end at a root in certifi, and self-signed downloads are refused.
    """
    der, learned = _server_cert(host, port), []
    for _ in range(3):
        urls = [u for u in _ca_issuer_urls(der) if u.startswith("http") and not u.endswith(".p7c")]
        if not urls:
            break
        with urllib.request.urlopen(urls[0], timeout=20) as r:
            blob = r.read()
        pem = blob.decode("ascii", "ignore") if b"BEGIN CERTIFICATE" in blob else ssl.DER_cert_to_PEM_cert(blob)
        der = ssl.PEM_cert_to_DER_cert(pem)
        issuer, subject = _issuer_and_subject(der)
        if issuer == subject:                # a root: never add one we did not ship
            break
        learned.append(pem)
    old = _extra_ca()
    new = [p for p in learned if p not in old]
    if new:
        _extra_ca_file().write_text(old + "".join(new))
    return bool(new)


def _download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"football-model/{VERSION}"})
    last = None
    for attempt in range(2):
        for ctx in _ssl_contexts():
            try:
                with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
                    return r.read()
            except Exception as e:
                if not _is_cert_error(e):
                    raise
                last = e   # this verifier rejected the certificate: try the next one
        # every verifier failed: the server may be leaving out an intermediate certificate
        if attempt == 0:
            try:
                u = urllib.parse.urlsplit(url)
                if not _learn_intermediates(u.hostname, u.port or 443):
                    break
            except Exception:
                break
    raise last


def fetch(url: str, path: Path, max_age_h: float = 6.0, on_stale=None) -> bytes:
    """Download with a disk cache. Falls back to the cached copy when offline.

    `on_stale(error)` is called when the download failed and the older saved copy is used, so a caller
    can say so: before 0.10.1 that fallback was silent, and a phone that could not download for days
    showed "Updated" over a fixtures list whose matches had all been played.
    """
    if path.exists() and (time.time() - path.stat().st_mtime) < max_age_h * 3600:
        return path.read_bytes()
    try:
        body = _download(url)
        if len(body) > 200:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            return body
    except Exception as e:
        if path.exists():
            if on_stale:
                on_stale(e)
            return path.read_bytes()
        raise
    return path.read_bytes() if path.exists() else body


def saved_on(path: Path) -> date | None:
    """The day a cached file was last downloaded, or None if there is none."""
    try:
        return date.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return None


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


def uk_to_utc(d: date, hhmm: str) -> datetime | None:
    """football-data.co.uk kick-off times are UK local time (GMT, or BST in summer)."""
    try:
        h, m = (int(x) for x in hhmm.strip().split(":"))
    except (ValueError, AttributeError):
        return None

    def last_sunday(year: int, month: int) -> date:
        d31 = date(year, month, 31)
        return d31 - timedelta(days=(d31.weekday() + 1) % 7)

    naive = datetime(d.year, d.month, d.day, h, m)
    bst = (datetime.combine(last_sunday(d.year, 3), datetime.min.time()).replace(hour=1) <= naive
           < datetime.combine(last_sunday(d.year, 10), datetime.min.time()).replace(hour=2))
    return (naive - timedelta(hours=1 if bst else 0)).replace(tzinfo=timezone.utc)


def kickoff_local(d: date, hhmm: str) -> datetime | None:
    """Kick-off in this device's own time zone (naive), or None without a time."""
    utc = uk_to_utc(d, hhmm)
    return utc.astimezone().replace(tzinfo=None) if utc else None


def season_code(start_year: int) -> str:
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def current_season_start(today: date) -> int:
    return today.year if today.month >= 7 else today.year - 1


def _season_files(league: str, today: date, n_seasons: int, cache: Path) -> list[tuple[str, str, Path, float]]:
    code = LEAGUES[league][0]
    start = current_season_start(today)
    out = []
    for y in range(start - n_seasons + 1, start + 1):
        s = season_code(y)
        # past seasons never change: keep for a year; current season: refresh every 6 h
        out.append((s, f"{BASE}/mmz4281/{s}/{code}.csv", cache / league / f"{code}_{s}.csv",
                    6.0 if y == start else 24 * 365))
    return out


def load_history(league: str, today: date, n_seasons: int = 4, cache: Path | None = None) -> list[Match]:
    cache = cache or default_cache_dir()
    files = _season_files(league, today, n_seasons, cache)
    with ThreadPoolExecutor(max_workers=len(files)) as pool:   # downloads overlap; parsing stays in order
        futures = [pool.submit(fetch, url, path, age) for _, url, path, age in files]
    matches, last_error = [], None
    for (s, *_), fut in zip(files, futures):
        try:
            body = fut.result()
        except Exception as e:
            last_error = e   # a single missing season is fine (e.g. a new season's file not yet up)
            continue
        matches += parse_rows(body, season=s)
    if not matches and last_error is not None:
        raise last_error   # nothing downloaded at all: report it instead of fitting on no data
    return sorted(matches, key=lambda m: m.date)


def prefetch(leagues, today: date, n_seasons: int = 4, cache: Path | None = None,
             force_current: bool = False) -> dict[str, Exception]:
    """Download every stale file for these leagues at once. Returns {league: error} for failures, and
    {"fixtures": error} when the fixtures list failed. A download that failed counts even when an older
    saved copy is used instead.

    `force_current` re-downloads the current season and the fixtures even when the cache is fresh.
    """
    cache = cache or default_cache_dir()
    jobs = [("fixtures", f"{BASE}/fixtures.csv", cache / "fixtures.csv", 0.0 if force_current else 3.0)]
    for lg in leagues:
        files = _season_files(lg, today, n_seasons, cache)
        for i, (_, url, path, age) in enumerate(files):
            jobs.append((lg, url, path, 0.0 if force_current and i == len(files) - 1 else age))
    errors: dict[str, Exception] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [(lg, pool.submit(fetch, url, path, age, lambda e, lg=lg: errors.setdefault(lg, e)))
                   for lg, url, path, age in jobs]
    for lg, fut in futures:
        try:
            fut.result()
        except Exception as e:
            errors.setdefault(lg, e)
    return errors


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
