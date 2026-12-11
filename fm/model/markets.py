"""Derive every market from ONE scoreline distribution.

Full-time matrix P[x, y] = P(home x, away y). Half-time / second-half
distributions are obtained by binomial thinning: given x full-time goals,
each is scored in the 1st half with prob s (independent Poisson halves imply
exactly this), so Q1 = B_h^T P B_a. All markets are consistent by construction.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import binom

TOTAL_LINES = (0.5, 1.5, 2.5, 3.5, 4.5, 5.5)
TEAM_LINES = (0.5, 1.5, 2.5, 3.5)
HALF_LINES = (0.5, 1.5, 2.5)


def thin(P: np.ndarray, s_h: float, s_a: float) -> np.ndarray:
    """Distribution of goals scored in a sub-period with shares s_h, s_a."""
    G = P.shape[0] - 1
    k = np.arange(G + 1)
    Bh = binom.pmf(k[None, :], k[:, None], s_h)   # [x, a]
    Ba = binom.pmf(k[None, :], k[:, None], s_a)
    return Bh.T @ P @ Ba


def _block(P: np.ndarray, prefix: str, total_lines, team_lines) -> dict:
    G = P.shape[0] - 1
    k = np.arange(G + 1)
    tot = np.add.outer(k, k)
    m = {}
    m[f"{prefix}H"] = float(np.tril(P, -1).sum())
    m[f"{prefix}A"] = float(np.triu(P, 1).sum())
    m[f"{prefix}D"] = float(np.trace(P))
    ph, pa = P.sum(axis=1), P.sum(axis=0)
    m[f"{prefix}xg_h"] = float(k @ ph)
    m[f"{prefix}xg_a"] = float(k @ pa)
    m[f"{prefix}xg_tot"] = m[f"{prefix}xg_h"] + m[f"{prefix}xg_a"]
    for L in total_lines:
        m[f"{prefix}O{L}"] = float(P[tot > L].sum())
        m[f"{prefix}U{L}"] = 1 - m[f"{prefix}O{L}"]
    for L in team_lines:
        m[f"{prefix}H_O{L}"] = float(ph[k > L].sum())
        m[f"{prefix}A_O{L}"] = float(pa[k > L].sum())
        m[f"{prefix}H_U{L}"] = 1 - m[f"{prefix}H_O{L}"]
        m[f"{prefix}A_U{L}"] = 1 - m[f"{prefix}A_O{L}"]
    m[f"{prefix}BTTS"] = float(P[1:, 1:].sum())
    return m


def all_markets(P: np.ndarray, s_h: float, s_a: float) -> dict:
    """Probabilities for full time (no prefix), 1st half ('1H_') and 2nd half ('2H_')."""
    m = _block(P, "", TOTAL_LINES, TEAM_LINES)
    m.update(_block(thin(P, s_h, s_a), "1H_", HALF_LINES, (0.5, 1.5)))
    m.update(_block(thin(P, 1 - s_h, 1 - s_a), "2H_", HALF_LINES, (0.5, 1.5)))
    # most likely scoreline
    x, y = np.unravel_index(np.argmax(P), P.shape)
    m["top_score"] = f"{x}-{y}"
    m["top_score_p"] = float(P[x, y])
    return m


def margin_dist(P: np.ndarray) -> dict[int, float]:
    G = P.shape[0] - 1
    d = {}
    for x in range(G + 1):
        for y in range(G + 1):
            d[x - y] = d.get(x - y, 0.0) + P[x, y]
    return d


def ah_expected_return(P: np.ndarray, line: float, side: str, odds: float) -> tuple[float, float, float]:
    """Expected profit per unit for an Asian handicap bet.

    line is the HOME handicap (football-data's AHh). side 'H' or 'A'.
    Quarter lines are split into two half-stakes. Returns (EV, p_win_equiv, p_push).
    """
    if side == "A":
        line = -line
    md = margin_dist(P)
    # quarter lines -> two halves
    if abs(line * 4 - round(line * 4)) < 1e-9 and abs(line * 2 - round(line * 2)) > 1e-9:
        parts = [line - 0.25, line + 0.25]
    else:
        parts = [line]
    ev = pwin = ppush = 0.0
    for L in parts:
        for diff, p in md.items():
            d = (diff if side == "H" else -diff) + L
            if d > 1e-9:
                ev += p * (odds - 1) / len(parts); pwin += p / len(parts)
            elif d < -1e-9:
                ev -= p / len(parts)
            else:
                ppush += p / len(parts)
    return ev, pwin, ppush
