"""Monte Carlo scorelines (full time + halves) from the model distribution.

The backtest uses the exact score matrix (same distribution, zero sampling
noise). This sampler exists for things the matrix cannot express directly
(e.g. combined HT/FT or "team wins either half") and for the daily cards.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def simulate(P: np.ndarray, s_h: float, s_a: float, n: int = 20_000, seed: int | None = None) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    G = P.shape[0] - 1
    flat = rng.choice(P.size, size=n, p=P.ravel() / P.sum())
    ft_h, ft_a = np.divmod(flat, G + 1)
    ht_h = rng.binomial(ft_h, s_h)
    ht_a = rng.binomial(ft_a, s_a)
    return pd.DataFrame({"ht_h": ht_h, "ht_a": ht_a, "ft_h": ft_h, "ft_a": ft_a,
                         "h2_h": ft_h - ht_h, "h2_a": ft_a - ht_a})
