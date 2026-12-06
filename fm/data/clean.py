"""Normalise football-data.co.uk CSVs into one tidy matches table.

Column naming changed over the years (e.g. BbAvH -> AvgH, Pinnacle columns
disappear in Oct 2025, xG appears in 2026/27), so everything is mapped to a
stable schema here and missing sources become NaN.
"""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pandas as pd

from fm.config import RAW_DIR

BASE = {
    "Date": "date_str", "Time": "time", "HomeTeam": "home", "AwayTeam": "away",
    "FTHG": "fthg", "FTAG": "ftag", "HTHG": "hthg", "HTAG": "htag",
    "HS": "hs", "AS": "as_", "HST": "hst", "AST": "ast",
    "HxG": "hxg", "AxG": "axg",
    "HC": "hc", "AC": "ac", "HF": "hf", "AF": "af",
    "HY": "hy", "AY": "ay", "HR": "hr", "AR": "ar", "Referee": "referee",
}

# Target name -> candidate source columns, first non-null wins (row-wise).
ODDS = {
    # pre-match (the price you could actually bet at; collected before kick-off)
    "o_h": ["B365H"], "o_d": ["B365D"], "o_a": ["B365A"],
    "o_over25": ["B365>2.5"], "o_under25": ["B365<2.5"],
    "ah_line": ["AHh"], "o_ahh": ["B365AHH"], "o_aha": ["B365AHA"],
    "best_h": ["MaxH", "BbMxH"], "best_d": ["MaxD", "BbMxD"], "best_a": ["MaxA", "BbMxA"],
    "best_over25": ["Max>2.5", "BbMx>2.5"], "best_under25": ["Max<2.5", "BbMx<2.5"],
    # closing, same bookmaker (for CLV on the price taken)
    "c_h": ["B365CH"], "c_d": ["B365CD"], "c_a": ["B365CA"],
    "c_over25": ["B365C>2.5"], "c_under25": ["B365C<2.5"],
    "ah_line_c": ["AHCh"], "c_ahh": ["B365CAHH"], "c_aha": ["B365CAHA"],
    # closing *benchmark* market: sharpest available close
    # (Pinnacle -> Betfair exchange -> market average)
    "m_h": ["PSCH", "BFECH", "AvgCH"], "m_d": ["PSCD", "BFECD", "AvgCD"],
    "m_a": ["PSCA", "BFECA", "AvgCA"],
    "m_over25": ["PC>2.5", "BFEC>2.5", "AvgC>2.5"],
    "m_under25": ["PC<2.5", "BFEC<2.5", "AvgC<2.5"],
}


def _read_csv(path: Path) -> pd.DataFrame:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    df = pd.read_csv(io.StringIO(text), on_bad_lines="skip")
    df = df.loc[:, ~df.columns.astype(str).str.startswith("Unnamed")]
    return df.dropna(subset=["HomeTeam", "AwayTeam", "FTHG", "FTAG"])


def _coalesce(df: pd.DataFrame, cands: list[str], is_price: bool = True) -> pd.Series:
    """First non-missing candidate column. Decimal prices <= 1 (e.g. 0.0 placeholders) count as missing."""
    out = pd.Series(np.nan, index=df.index, dtype=float)
    for c in cands:
        if c in df.columns:
            v = pd.to_numeric(df[c], errors="coerce")
            if is_price:
                v = v.where(v > 1)
            out = out.fillna(v)
    return out


def _season_label(code: str) -> str:
    return f"20{code[:2]}/{code[2:]}"


def normalise_file(path: Path, league: str) -> pd.DataFrame:
    df = _read_csv(path)
    code = path.stem.split("_")[-1]
    out = pd.DataFrame(index=df.index)
    for src, dst in BASE.items():
        out[dst] = df[src] if src in df.columns else np.nan
    for dst, cands in ODDS.items():
        out[dst] = _coalesce(df, cands, is_price=not dst.startswith("ah_line"))
    # dates come as dd/mm/yy or dd/mm/yyyy
    d = pd.to_datetime(out["date_str"], format="%d/%m/%Y", errors="coerce")
    d = d.fillna(pd.to_datetime(out["date_str"], format="%d/%m/%y", errors="coerce"))
    out["date"] = d
    out["league"] = league
    out["season"] = _season_label(code)
    out["home"] = out["home"].astype(str).str.strip()
    out["away"] = out["away"].astype(str).str.strip()
    num = ["fthg", "ftag", "hthg", "htag", "hs", "as_", "hst", "ast", "hxg", "axg",
           "hc", "ac", "hf", "af", "hy", "ay", "hr", "ar"]
    for c in num:
        out[c] = pd.to_numeric(out[c], errors="coerce")
    out = out.drop(columns=["date_str"])
    return out


def build_matches(league: str, raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    files = sorted((raw_dir / league).glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"no raw files for {league}; run `python -m fm download`")
    df = pd.concat([normalise_file(f, league) for f in files], ignore_index=True)
    df = df.dropna(subset=["date"]).sort_values(["date", "time", "home"], na_position="first")
    df = df.reset_index(drop=True)
    df["match_id"] = (df["league"] + "_" + df["date"].dt.strftime("%Y%m%d") + "_"
                      + df["home"].str.replace(" ", "") + "_" + df["away"].str.replace(" ", ""))
    df = df.drop_duplicates("match_id")
    cols = ["match_id", "league", "season", "date", "time", "home", "away"]
    return df[cols + [c for c in df.columns if c not in cols]]
