"""Value-pick selection and bet settlement.

A pick is published only when the model's expected value at the available
pre-match price clears `min_edge` -- *not* because a probability is high.
Bets are taken at the pre-match price (Bet365) and judged against the
closing price (CLV), which is the most reliable early signal of real edge.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from fm.config import BettingConfig
from fm.eval.metrics import devig


def _settle_ah(margin: int, line: float, side: str, odds: float) -> float:
    if side == "A":
        margin, line = -margin, -line
    if abs(line * 4 - round(line * 4)) < 1e-9 and abs(line * 2 - round(line * 2)) > 1e-9:
        parts = [line - 0.25, line + 0.25]
    else:
        parts = [line]
    pnl = 0.0
    for L in parts:
        d = margin + L
        pnl += ((odds - 1) if d > 1e-9 else (-1 if d < -1e-9 else 0.0)) / len(parts)
    return pnl


def candidates(preds: pd.DataFrame, cfg: BettingConfig, prob_prefix: str = "") -> pd.DataFrame:
    """All bets the model would consider, one row per (match, selection)."""
    rows = []
    P = lambda k: preds[f"{prob_prefix}{k}"] if f"{prob_prefix}{k}" in preds else preds[k]  # noqa: E731
    mH, mD, mA = devig(preds.m_h, preds.m_d, preds.m_a)
    mO, mU = devig(preds.m_over25, preds.m_under25)
    base = preds[["match_id", "date", "season", "home", "away", "fthg", "ftag", "result", "xg_tot"]]

    if "1x2" in cfg.markets:
        for sel, o, c, mfair, win in (("H", "o_h", "c_h", mH, preds.result == "H"),
                                      ("D", "o_d", "c_d", mD, preds.result == "D"),
                                      ("A", "o_a", "c_a", mA, preds.result == "A")):
            d = base.copy()
            d["market"], d["selection"] = "1x2", sel
            d["p"], d["odds"], d["close_odds"], d["p_close_fair"] = P(sel), preds[o], preds[c], mfair
            d["ev"] = d.p * d.odds - 1
            d["pnl"] = np.where(win, d.odds - 1, -1.0)
            rows.append(d)
    if "ou25" in cfg.markets:
        tot = preds.fthg + preds.ftag
        for sel, key, o, c, mfair, win in (("Over 2.5", "O2.5", "o_over25", "c_over25", mO, tot > 2.5),
                                           ("Under 2.5", "U2.5", "o_under25", "c_under25", mU, tot < 2.5)):
            d = base.copy()
            d["market"], d["selection"] = "ou25", sel
            d["p"], d["odds"], d["close_odds"], d["p_close_fair"] = P(key), preds[o], preds[c], mfair
            d["ev"] = d.p * d.odds - 1
            d["pnl"] = np.where(win, d.odds - 1, -1.0)
            d["line_distance"] = (2.5 - preds.xg_tot).abs()
            rows.append(d)
    if "ah" in cfg.markets and "ev_ahh" in preds:
        same_line = preds.ah_line == preds.ah_line_c
        cH, cA = devig(preds.c_ahh, preds.c_aha)
        for sel, o, c, cf, ev, pw in (("H", "o_ahh", "c_ahh", cH, "ev_ahh", "pw_ahh"),
                                      ("A", "o_aha", "c_aha", cA, "ev_aha", "pw_aha")):
            d = base.copy()
            d["market"] = "ah"
            d["selection"] = [f"{sel} {(l if sel == 'H' else -l):+g}" for l in preds.ah_line.fillna(0)]
            d["p"], d["odds"], d["close_odds"] = preds[pw], preds[o], preds[c]
            d["p_close_fair"] = np.where(same_line, cf, np.nan)
            d["ev"] = preds[ev]
            d["pnl"] = [(_settle_ah(int(h - a), l, sel, od) if np.isfinite(od) and np.isfinite(l) else np.nan)
                        for h, a, l, od in zip(preds.fthg, preds.ftag, preds.ah_line, preds[o])]
            rows.append(d)
    c = pd.concat(rows, ignore_index=True)
    c = c.dropna(subset=["p", "odds", "pnl"])
    # CLV: expected value of the price taken, valued at the fair closing probability
    c["clv"] = c.odds * c.p_close_fair - 1
    return c


def select_picks(cands: pd.DataFrame, cfg: BettingConfig) -> pd.DataFrame:
    c = cands[(cands.ev >= cfg.min_edge) & cands.odds.between(cfg.min_odds, cfg.max_odds)].copy()
    if "line_distance" in c and cfg.min_line_distance > 0:
        c = c[~(c.line_distance < cfg.min_line_distance)]   # NaN (non-totals markets) kept
    c = c.sort_values("ev", ascending=False)
    if cfg.one_pick_per_match:
        c = c.drop_duplicates("match_id")
    c = c.groupby(c.date.dt.date, group_keys=False).head(cfg.max_picks_per_day)
    c = c.sort_values(["date", "ev"], ascending=[True, False])
    # fractional Kelly with cap, bankroll simulated in date order
    f = (cfg.kelly_fraction * c.ev / (c.odds - 1)).clip(0, cfg.kelly_cap)
    c["kelly_frac"] = f
    bank, banks = 100.0, []
    for d, grp in c.groupby(c.date.dt.date, sort=True):
        stakes = grp.kelly_frac * bank           # stakes for the day fixed at day start
        bank += float((stakes * grp.pnl).sum())
        banks.extend([bank] * len(grp))
    c["bankroll_after_day"] = banks
    return c


def summarise(picks: pd.DataFrame, by: list[str] | None = None, n_boot: int = 2000, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)

    def agg(g: pd.DataFrame) -> pd.Series:
        n = len(g)
        roi = g.pnl.mean() if n else np.nan
        if n > 1:
            bs = rng.choice(g.pnl.values, size=(n_boot, n)).mean(axis=1)
            lo, hi = np.quantile(bs, [0.05, 0.95])
        else:
            lo = hi = np.nan
        return pd.Series({
            "bets": n, "hit_rate": (g.pnl > 0).mean(), "avg_odds": g.odds.mean(),
            "avg_model_p": g.p.mean(), "avg_edge": g.ev.mean(),
            "roi": roi, "roi_90lo": lo, "roi_90hi": hi,
            "avg_clv": g.clv.mean(), "clv_pos_share": (g.clv.dropna() > 0).mean(),
        })
    if by:
        return picks.groupby(by).apply(agg, include_groups=False).reset_index()
    return agg(picks).to_frame().T
