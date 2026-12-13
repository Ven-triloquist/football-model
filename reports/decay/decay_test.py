"""Faster time decay: one grid step up per league. Decide on 2020/21-2021/22, confirm on 2022/23-2026/27."""
import json, sys, math
from dataclasses import replace
from multiprocessing import Pool
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
import numpy as np, pandas as pd

LEAGUES = ["premier_league", "la_liga", "bundesliga", "serie_a", "ligue_1", "primeira_liga", "eredivisie"]
GRID = [0.0005, 0.001, 0.0019, 0.0035, 0.006]
SEASONS = ["2020/21", "2021/22", "2022/23", "2023/24", "2024/25", "2025/26", "2026/27"]

def run(args):
    league, which = args
    from threadpoolctl import threadpool_limits
    threadpool_limits(1)
    from fm import db
    from fm.__main__ import _cfg, REPORTS_DIR
    from fm.backtest import walk_forward
    best = json.loads((REPORTS_DIR / league / "best_config.json").read_text())
    cfg = _cfg(best)
    xi = cfg.xi if which == "now" else GRID[min(GRID.index(min(GRID, key=lambda g: abs(g - cfg.xi))) + 1, len(GRID) - 1)]
    p = walk_forward(db.load_matches(league), SEASONS, replace(cfg, xi=xi), verbose=False)
    p = p.assign(league=league, which=which, xi=xi)
    return p[["league", "season", "match_id", "which", "xi", "H", "D", "A", "O2.5", "fthg", "ftag", "result"]]

if __name__ == "__main__":
    with Pool(8) as pool:
        out = pd.concat(pool.map(run, [(lg, w) for lg in LEAGUES for w in ("now", "faster")]))
    out.to_csv("decay_preds.csv", index=False)
    print("done", len(out))
