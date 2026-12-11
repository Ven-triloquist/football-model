"""Time-weighted Dixon-Coles team-strength model with Bayesian-style ridge priors.

log E[home goals] = c + home_adv + att[home] + def[away]
log E[away goals] = c            + att[away] + def[home]
(def > 0 means the team concedes more than average)

Fitting
-------
1. Ratings: penalised weighted Poisson regression solved by Newton/IRLS.
   * weights  w = exp(-xi * days_ago)        -> form / fast updates
   * response y = (1-a)*goals + a*xG_or_proxy -> less luck-driven ratings
   * Gaussian prior on att/def (sd=prior_sd). Promoted teams get a prior
     centred below average instead of at 0.
   The inverse Hessian at the optimum is the Laplace covariance of the
   parameters; it is used to propagate rating uncertainty into predictions
   (wide for promoted / little-data teams -> fatter tails, fewer 80% picks).
2. Low-score dependence rho (Dixon & Coles 1997) and a league-level draw
   inflation delta are fitted on *actual* scorelines given the ratings.

Prediction returns a full scoreline probability matrix, integrated over
rating uncertainty by Gauss-Hermite quadrature. Every market is derived from
that one matrix (see fm.model.markets), so markets can never contradict.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import poisson

from fm.config import ModelConfig


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def xg_proxy_coefs(train: pd.DataFrame) -> tuple[float, float]:
    """Goals per shot on target / per off-target shot, least squares (no intercept)."""
    m = train[["hst", "ast", "hs", "as_", "fthg", "ftag"]].dropna()
    if len(m) < 50:
        return 0.30, 0.03
    on = np.r_[m.hst.values, m.ast.values]
    off = np.r_[m.hs.values - m.hst.values, m.as_.values - m.ast.values]
    g = np.r_[m.fthg.values, m.ftag.values]
    A = np.c_[on, off]
    coef, *_ = np.linalg.lstsq(A, g, rcond=None)
    k_on, k_off = float(max(coef[0], 0.05)), float(max(coef[1], 0.0))
    return k_on, k_off


def blended_goals(df: pd.DataFrame, a: float, k_on: float, k_off: float) -> tuple[np.ndarray, np.ndarray]:
    """Blend actual goals with xG (if present) else a shots-based proxy."""
    gh, ga = df.fthg.values.astype(float), df.ftag.values.astype(float)
    if a <= 0:
        return gh, ga
    px_h = k_on * df.hst.values + k_off * (df.hs.values - df.hst.values)
    px_a = k_on * df.ast.values + k_off * (df.as_.values - df.ast.values)
    xh = np.where(np.isfinite(df.hxg.values), df.hxg.values, px_h)
    xa = np.where(np.isfinite(df.axg.values), df.axg.values, px_a)
    yh = np.where(np.isfinite(xh), (1 - a) * gh + a * xh, gh)
    ya = np.where(np.isfinite(xa), (1 - a) * ga + a * xa, ga)
    return yh, ya


def dc_matrix(lh: np.ndarray, la: np.ndarray, rho: float, delta: float, G: int) -> np.ndarray:
    """Score matrices for arrays of rates. Returns shape (n, G+1, G+1)."""
    lh, la = np.atleast_1d(lh), np.atleast_1d(la)
    k = np.arange(G + 1)
    ph = poisson.pmf(k[None, :], lh[:, None])
    pa = poisson.pmf(k[None, :], la[:, None])
    M = ph[:, :, None] * pa[:, None, :]
    M[:, 0, 0] *= 1 - lh * la * rho
    M[:, 0, 1] *= 1 + lh * rho
    M[:, 1, 0] *= 1 + la * rho
    M[:, 1, 1] *= 1 - rho
    if delta:
        idx = np.arange(G + 1)
        M[:, idx, idx] *= 1 + delta
    M = np.clip(M, 0, None)
    M /= M.sum(axis=(1, 2), keepdims=True)
    return M


def stretch_design(xh: np.ndarray, xa: np.ndarray, k: float, mode: str) -> tuple[np.ndarray, np.ndarray]:
    """Stretch the team part of the design vectors; mean and covariance follow since both are linear in x.

    all:       every rating x k.
    supremacy: only the gap. With s = xh + xa and d = xh - xa (team part), xh' = (s + k d)/2 and
               xa' = (s - k d)/2, so log lambda_h + log lambda_a is unchanged and the difference is
               home advantage + k x (strength gap).
    """
    if k == 1.0:
        return xh, xa
    xh, xa = xh.copy(), xa.copy()
    if mode == "supremacy":
        s, d = xh[2:] + xa[2:], xh[2:] - xa[2:]
        xh[2:], xa[2:] = (s + k * d) / 2, (s - k * d) / 2
    else:
        xh[2:] *= k; xa[2:] *= k
    return xh, xa


@dataclass
class FittedModel:
    teams: list[str]
    theta: np.ndarray          # [c, home, att..., def...]
    cov: np.ndarray
    rho: float
    delta: float
    half_share_home: float     # share of home goals scored in 1st half
    half_share_away: float
    cfg: ModelConfig
    n_train: int
    asof: pd.Timestamp

    @property
    def idx(self) -> dict[str, int]:
        return {t: i for i, t in enumerate(self.teams)}

    def ratings(self) -> pd.DataFrame:
        n = len(self.teams)
        sd = np.sqrt(np.diag(self.cov))
        return pd.DataFrame({
            "team": self.teams,
            "att": self.theta[2:2 + n], "att_sd": sd[2:2 + n],
            "def": self.theta[2 + n:], "def_sd": sd[2 + n:],
        }).sort_values("att", ascending=False)

    def _design(self, home: str, away: str) -> tuple[np.ndarray, np.ndarray]:
        n, ix = len(self.teams), self.idx
        xh = np.zeros(2 + 2 * n); xa = np.zeros(2 + 2 * n)
        xh[0] = xa[0] = 1
        xh[1] = 1
        xh[2 + ix[home]] = 1; xh[2 + n + ix[away]] = 1
        xa[2 + ix[away]] = 1; xa[2 + n + ix[home]] = 1
        return stretch_design(xh, xa, getattr(self.cfg, "stretch", 1.0), getattr(self.cfg, "stretch_mode", "all"))

    @property
    def delta_pred(self) -> float:
        """Draw inflation used for predictions: the fitted delta combined with the draw boost."""
        return (1 + self.delta) * (1 + getattr(self.cfg, "draw_boost", 0.0)) - 1

    def log_rates(self, home: str, away: str) -> tuple[np.ndarray, np.ndarray]:
        """Mean and 2x2 covariance of (log lambda_home, log lambda_away)."""
        xh, xa = self._design(home, away)
        X = np.vstack([xh, xa])
        return X @ self.theta, X @ self.cov @ X.T

    def score_matrix(self, home: str, away: str, with_uncertainty: bool = True) -> np.ndarray:
        mu, S = self.log_rates(home, away)
        G = self.cfg.max_goals
        if not with_uncertainty:
            return dc_matrix(np.exp(mu[0]), np.exp(mu[1]), self.rho, self.delta_pred, G)[0]
        x, w = np.polynomial.hermite_e.hermegauss(self.cfg.gh_nodes)  # N(0,1) nodes
        w = w / w.sum()
        L = np.linalg.cholesky(S + 1e-12 * np.eye(2))
        z = np.array(np.meshgrid(x, x)).reshape(2, -1)
        ww = np.outer(w, w).ravel()
        eta = mu[:, None] + L @ z
        Ms = dc_matrix(np.exp(eta[0]), np.exp(eta[1]), self.rho, self.delta_pred, G)
        return np.tensordot(ww, Ms, axes=1)

    def prob_band(self, home: str, away: str, n: int = 300, q=(0.1, 0.9), seed: int = 0) -> dict:
        """Spread of 1X2 probabilities across plausible ratings (confidence band)."""
        mu, S = self.log_rates(home, away)
        rng = np.random.default_rng(seed)
        eta = rng.multivariate_normal(mu, S, size=n)
        Ms = dc_matrix(np.exp(eta[:, 0]), np.exp(eta[:, 1]), self.rho, self.delta_pred, self.cfg.max_goals)
        pH = np.tril(Ms, -1).sum(axis=(1, 2))
        pA = np.triu(Ms, 1).sum(axis=(1, 2))
        pD = 1 - pH - pA
        out = {}
        for name, v in (("H", pH), ("D", pD), ("A", pA)):
            lo, hi = np.quantile(v, q)
            out[f"{name}_lo"], out[f"{name}_hi"] = float(lo), float(hi)
        return out


# --------------------------------------------------------------------------
# fitting
# --------------------------------------------------------------------------
def fit(matches: pd.DataFrame, asof: pd.Timestamp, cfg: ModelConfig,
        extra_teams: list[str] | None = None, promoted: set[str] | None = None) -> FittedModel:
    """Fit on matches strictly before `asof` (no leakage)."""
    promoted = promoted or set()
    lo = asof - pd.Timedelta(days=cfg.window_days)
    tr = matches[(matches.date < asof) & (matches.date >= lo)].dropna(subset=["fthg", "ftag"])
    teams = sorted(set(tr.home) | set(tr.away) | set(extra_teams or []))
    n, P = len(teams), 2 + 2 * len(teams)
    ix = {t: i for i, t in enumerate(teams)}

    days = (asof - tr.date).dt.days.values.astype(float)
    w = np.exp(-cfg.xi * days)
    k_on, k_off = xg_proxy_coefs(tr)
    yh, ya = blended_goals(tr, cfg.xg_weight, k_on, k_off)

    N = len(tr)
    hi = tr.home.map(ix).values
    ai = tr.away.map(ix).values
    rows = np.arange(N)
    X = np.zeros((2 * N, P))
    X[:, 0] = 1
    X[rows, 1] = 1
    X[rows, 2 + hi] = 1; X[rows, 2 + n + ai] = 1
    X[N + rows, 2 + ai] = 1; X[N + rows, 2 + n + hi] = 1
    y = np.r_[yh, ya]
    ww = np.r_[w, w]

    prec = np.full(P, 1 / cfg.prior_sd ** 2)
    prec[:2] = 1e-6
    theta0 = np.zeros(P)
    for t in promoted & set(teams):
        theta0[2 + ix[t]] = cfg.promoted_att
        theta0[2 + n + ix[t]] = cfg.promoted_def

    theta = theta0.copy()
    theta[0] = np.log(max(np.average(y, weights=ww), 0.1)) if N else 0.3
    theta[1] = 0.2
    for _ in range(50):
        eta = np.clip(X @ theta, -5, 3)
        lam = np.exp(eta)
        g = X.T @ (ww * (y - lam)) - prec * (theta - theta0)
        H = (X * (ww * lam)[:, None]).T @ X + np.diag(prec)
        step = np.linalg.solve(H, g)
        theta += step
        if np.max(np.abs(step)) < 1e-8:
            break
    lam = np.exp(np.clip(X @ theta, -5, 3))
    H = (X * (ww * lam)[:, None]).T @ X + np.diag(prec)
    cov = np.linalg.inv(H)

    # --- rho and draw inflation on actual integer scores ----------------------
    rho, delta = 0.0, 0.0
    if N > 30 and (cfg.fit_rho or cfg.fit_draw_inflation):
        lh, la = lam[:N], lam[N:]
        gh = tr.fthg.values.astype(int).clip(0, cfg.max_goals)
        ga = tr.ftag.values.astype(int).clip(0, cfg.max_goals)

        def nll(p):
            r = p[0] if cfg.fit_rho else 0.0
            d = p[1] if cfg.fit_draw_inflation else 0.0
            M = dc_matrix(lh, la, r, d, cfg.max_goals)
            pr = M[np.arange(N), gh, ga]
            return -np.sum(w * np.log(np.clip(pr, 1e-12, None)))

        res = minimize(nll, x0=[-0.05, 0.0], method="L-BFGS-B",
                       bounds=[(-0.25, 0.25), (-0.3, 0.6)])
        rho = float(res.x[0]) if cfg.fit_rho else 0.0
        delta = float(res.x[1]) if cfg.fit_draw_inflation else 0.0

    # --- half split -----------------------------------------------------------
    h = tr.dropna(subset=["hthg", "htag"])
    wh = np.exp(-cfg.xi * (asof - h.date).dt.days.values)
    s_h = float(np.sum(wh * h.hthg) / max(np.sum(wh * h.fthg), 1e-9)) if len(h) else 0.44
    s_a = float(np.sum(wh * h.htag) / max(np.sum(wh * h.ftag), 1e-9)) if len(h) else 0.44

    return FittedModel(teams=teams, theta=theta, cov=cov, rho=rho, delta=delta,
                       half_share_home=s_h, half_share_away=s_a, cfg=cfg, n_train=N, asof=asof)
