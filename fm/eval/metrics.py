"""Probability scoring rules and calibration diagnostics."""
from __future__ import annotations

import numpy as np
import pandas as pd


def rps_1x2(pH, pD, pA, outcome) -> np.ndarray:
    """Ranked probability score for ordered outcomes H < D < A (lower is better)."""
    oH = (outcome == "H").astype(float); oD = (outcome == "D").astype(float)
    c1 = pH - oH
    c2 = (pH + pD) - (oH + oD)
    return 0.5 * (c1 ** 2 + c2 ** 2)


def brier(p, y) -> float:
    p, y = np.asarray(p, float), np.asarray(y, float)
    return float(np.mean((p - y) ** 2))


def logloss(p, y, eps: float = 1e-12) -> float:
    p = np.clip(np.asarray(p, float), eps, 1 - eps); y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def logloss_1x2(pH, pD, pA, outcome, eps=1e-12) -> float:
    p = np.where(outcome == "H", pH, np.where(outcome == "D", pD, pA))
    return float(-np.mean(np.log(np.clip(p, eps, None))))


def reliability(p, y, bins: int = 10) -> pd.DataFrame:
    """Equal-width reliability table with Wilson 90% intervals."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    edges = np.linspace(0, 1, bins + 1)
    b = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    rows = []
    for i in range(bins):
        m = b == i
        n = int(m.sum())
        if n == 0:
            continue
        ph, k = float(y[m].mean()), y[m].sum()
        z = 1.645
        den = 1 + z ** 2 / n
        centre = (ph + z ** 2 / (2 * n)) / den
        half = z * np.sqrt(ph * (1 - ph) / n + z ** 2 / (4 * n ** 2)) / den
        rows.append({"bin_lo": edges[i], "bin_hi": edges[i + 1], "n": n,
                     "mean_pred": float(p[m].mean()), "obs_freq": ph,
                     "ci_lo": centre - half, "ci_hi": centre + half})
    return pd.DataFrame(rows)


def ece(p, y, bins: int = 10) -> float:
    t = reliability(p, y, bins)
    if t.empty:
        return float("nan")
    return float(np.sum(t.n * np.abs(t.mean_pred - t.obs_freq)) / t.n.sum())


def devig(*odds) -> list[np.ndarray]:
    """Proportional (multiplicative) de-vig of a set of decimal odds."""
    inv = [1 / np.asarray(o, float) for o in odds]
    s = sum(inv)
    return [i / s for i in inv]
