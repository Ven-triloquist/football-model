"""Tiny SQLite store: matches, predictions, picks."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from fm.config import DB_PATH


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path)


def write(df: pd.DataFrame, table: str, path: Path = DB_PATH, replace_where: str | None = None) -> None:
    """Write a frame. With replace_where (e.g. "league='eredivisie'") only those rows are replaced."""
    with connect(path) as con:
        exists = con.execute("select name from sqlite_master where type='table' and name=?",
                             (table,)).fetchone()
        if exists and replace_where:
            con.execute(f"delete from {table} where {replace_where}")
            df.to_sql(table, con, if_exists="append", index=False)
        else:
            df.to_sql(table, con, if_exists="replace", index=False)


def read(query: str, path: Path = DB_PATH, **kw) -> pd.DataFrame:
    with connect(path) as con:
        df = pd.read_sql_query(query, con, **kw)
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
    return df


def load_matches(league: str, path: Path = DB_PATH) -> pd.DataFrame:
    return read("select * from matches where league = ? order by date", path, params=(league,))
