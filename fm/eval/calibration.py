"""Walk-forward probability calibration (isotonic / Platt).

A calibrator for season S is trained ONLY on out-of-sample predictions from
seasons before S, so calibrated test numbers are leakage-free.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression


class Calibrator:
    def __init__(self, method: str = "platt"):
        self.method = method
        self.model = None

    def fit(self, p, y) -> "Calibrator":
        p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4); y = np.asarray(y, int)
        if self.method == "isotonic":
            self.model = IsotonicRegression(y_min=0.005, y_max=0.995, out_of_bounds="clip").fit(p, y)
        else:  # Platt on the logit: p' = sigmoid(a*logit(p)+b)
            z = np.log(p / (1 - p)).reshape(-1, 1)
            self.model = LogisticRegression(C=1e6).fit(z, y)
        return self

    def __call__(self, p) -> np.ndarray:
        p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4)
        if self.model is None:
            return p
        if self.method == "isotonic":
            return self.model.predict(p)
        z = np.log(p / (1 - p)).reshape(-1, 1)
        return self.model.predict_proba(z)[:, 1]


def walk_forward_calibrate(preds: pd.DataFrame, market: str, outcome_col: str,
                           method: str, min_train: int = 600) -> pd.Series:
    """Return calibrated probabilities for `market` column, season by season."""
    out = pd.Series(np.nan, index=preds.index)
    seasons = sorted(preds.season.unique())
    for s in seasons:
        past = preds[(preds.season < s)].dropna(subset=[market, outcome_col])
        cur = preds.season == s
        if len(past) < min_train:
            out[cur] = preds.loc[cur, market]
            continue
        cal = Calibrator(method).fit(past[market], past[outcome_col])
        out[cur] = cal(preds.loc[cur, market])
    return out


def calibrate_1x2(preds: pd.DataFrame, method: str, min_train: int = 600) -> pd.DataFrame:
    """One-vs-rest calibration of H/D/A, then renormalised to sum to 1."""
    y = {"H": (preds.result == "H").astype(int), "D": (preds.result == "D").astype(int),
         "A": (preds.result == "A").astype(int)}
    tmp = preds.copy()
    for k in "HDA":
        tmp[f"y_{k}"] = y[k]
    cal = pd.DataFrame({k: walk_forward_calibrate(tmp, k, f"y_{k}", method, min_train) for k in "HDA"})
    return cal.div(cal.sum(axis=1), axis=0)
