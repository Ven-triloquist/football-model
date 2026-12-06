"""CLI.

python -m fm download  --league eredivisie
python -m fm build-db  --league eredivisie
python -m fm tune      --league eredivisie      # grid on validation seasons only
python -m fm backtest  --league eredivisie      # walk-forward with tuned config + report
python -m fm predict   --league eredivisie      # upcoming fixtures: card per match + pick
"""
from __future__ import annotations

import argparse
import itertools
import json
from multiprocessing import Pool

import numpy as np
import pandas as pd

from fm import db
from fm.config import REPORTS_DIR, ModelConfig
from fm.data.clean import build_matches
from fm.data.download import download_league
from fm.eval import metrics as M

VALIDATION = ["2016/17", "2017/18", "2018/19", "2019/20"]
TEST = ["2020/21", "2021/22", "2022/23", "2023/24", "2024/25", "2025/26", "2026/27"]

GRID = {
    "xi": [0.0005, 0.001, 0.0019, 0.0035, 0.006],  # half-life ~1400/700/365/200/115 days
    "xg_weight": [0.0, 0.4, 0.7],
    "draw": ["rho", "inflate", "both"],
}


def _score(args):
    league, params = args
    from threadpoolctl import threadpool_limits
    from fm.backtest import walk_forward
    threadpool_limits(1)
    m = db.load_matches(league)
    cfg = ModelConfig(xi=params["xi"], xg_weight=params["xg_weight"],
                      fit_rho=params["draw"] in ("rho", "both"),
                      fit_draw_inflation=params["draw"] in ("inflate", "both"))
    p = walk_forward(m, VALIDATION, cfg, verbose=False)
    y = (p.fthg + p.ftag > 2.5).astype(int)
    return {**params, "n": len(p),
            "rps": M.rps_1x2(p.H, p.D, p.A, p.result.values).mean(),
            "logloss_1x2": M.logloss_1x2(p.H, p.D, p.A, p.result.values),
            "logloss_o25": M.logloss(p["O2.5"], y),
            "draw_pred": p.D.mean(), "draw_act": (p.result == "D").mean()}


def cmd_tune(league: str) -> None:
    combos = [dict(zip(GRID, v)) for v in itertools.product(*GRID.values())]
    with Pool(4) as pool:
        rows = pool.map(_score, [(league, c) for c in combos])
    res = pd.DataFrame(rows).sort_values("rps")
    out = REPORTS_DIR / league
    out.mkdir(parents=True, exist_ok=True)
    res.to_csv(out / "tuning_validation.csv", index=False)
    best = res.iloc[0].to_dict()
    (out / "best_config.json").write_text(json.dumps(
        {k: best[k] for k in GRID}, indent=2))
    print(res.round(4).to_string(index=False))


def cmd_backtest(league: str) -> None:
    from fm.backtest import walk_forward
    from fm.report import build
    out = REPORTS_DIR / league
    best = json.loads((out / "best_config.json").read_text())
    cfg = ModelConfig(xi=best["xi"], xg_weight=best["xg_weight"],
                      fit_rho=best["draw"] in ("rho", "both"),
                      fit_draw_inflation=best["draw"] in ("inflate", "both"))
    m = db.load_matches(league)
    preds = walk_forward(m, VALIDATION + TEST, cfg)
    keep = [c for c in preds.columns if c not in ("time",)]
    db.write(preds[keep].assign(model=json.dumps(cfg.as_dict())), "predictions",
             replace_where=f"league='{league}'")
    build(preds, TEST, out, {"validation_seasons": f"{VALIDATION[0]}–{VALIDATION[-1]}",
                             "model_config": cfg.as_dict()})
    print(f"report written to {out / 'README.md'}")


def cmd_predict(league: str, days: int, as_json: str | None) -> None:
    from fm.lite.data import LEAGUES
    from fm.lite.predict import build_cards, cards_json, track_record
    cards, meta = build_cards(league, days_ahead=days)
    if as_json:
        open(as_json, "w").write(cards_json(cards, meta))
    name = LEAGUES[league][1]
    print(f"\n{name} - model as of {meta['asof']}"
          + ("" if meta["backtested"] else "  [NOT BACKTESTED for this league yet]"))
    if not cards:
        print("  no fixtures in the next", days, "days")
    for c in cards:
        band = c.band
        print(f"\n{c.date} {c.time}  {c.home} v {c.away}")
        print(f"  1X2  {c.p_home:5.1%} / {c.p_draw:5.1%} / {c.p_away:5.1%}"
              f"   (home 80% band {band['H_lo']:.0%}-{band['H_hi']:.0%})"
              f"   xG {c.xg_home:.2f}-{c.xg_away:.2f}, likeliest {c.top_score}")
        odds = f" @ {c.pick_odds:.2f}" if c.pick_odds else ""
        print(f"  PICK {c.pick_label} {c.pick_p:.0%}{odds}")
        for v in c.values:
            print(f"  model edge {v['edge']:+.0%}: {v['market']} @ {v['odds']:.2f}"
                  "  (backtest: such edges lost money)")
        if c.promoted:
            print(f"  note: promoted team(s) {', '.join(c.promoted)} -> wider uncertainty")
    tr = track_record(league)
    if tr["n"]:
        print(f"\nLast {tr['days']} days: {tr['hits']}/{tr['n']} picks hit ({tr['hit_rate']:.0%}), "
              f"average claimed {tr['avg_claimed']:.0%}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="fm")
    ap.add_argument("cmd", choices=["download", "build-db", "tune", "backtest", "predict", "all"])
    ap.add_argument("--league", default="eredivisie")
    ap.add_argument("--days", type=int, default=7, help="predict: days ahead")
    ap.add_argument("--json", default=None, help="predict: also write cards to this JSON file")
    a = ap.parse_args()
    if a.cmd == "predict":
        cmd_predict(a.league, a.days, a.json)
        return
    if a.cmd in ("download", "all"):
        download_league(a.league)
    if a.cmd in ("build-db", "all"):
        db.write(build_matches(a.league), "matches", replace_where=f"league='{a.league}'")
    if a.cmd in ("tune", "all"):
        cmd_tune(a.league)
    if a.cmd in ("backtest", "all"):
        cmd_backtest(a.league)


if __name__ == "__main__":
    main()
