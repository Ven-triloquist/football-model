"""Download raw season CSVs from football-data.co.uk (free, no key)."""
from __future__ import annotations

import time
import urllib.request
from pathlib import Path

from fm.config import FOOTBALL_DATA_URL, LEAGUES, RAW_DIR, season_codes


def download_league(league: str, seasons: list[str] | None = None, force_current: bool = True,
                    raw_dir: Path = RAW_DIR) -> list[Path]:
    code = LEAGUES[league]
    seasons = seasons or season_codes()
    out_dir = raw_dir / league
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, s in enumerate(seasons):
        path = out_dir / f"{code}_{s}.csv"
        is_current = i == len(seasons) - 1
        if path.exists() and not (is_current and force_current):
            paths.append(path)
            continue
        url = FOOTBALL_DATA_URL.format(season=s, code=code)
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "football-model/0.1"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    body = r.read()
                break
            except Exception as e:  # network hiccup: back off and retry
                if attempt == 3:
                    print(f"  ! {url}: {e}")
                    body = None
                time.sleep(2 ** attempt)
        if body and len(body) > 200:
            path.write_bytes(body)
            paths.append(path)
            print(f"  downloaded {path.name} ({len(body)//1024} KB)")
    return paths
