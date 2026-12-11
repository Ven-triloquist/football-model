"""Pure-Python port of the backtested Dixon-Coles model (no numpy / scipy / pandas).

Why: the same file runs unchanged in the CLI, the Windows app and the Android
app, so every device gives identical numbers and no binary wheels are needed
on Android. tests/test_lite_parity.py checks it against fm.model.dixon_coles.

This module must stay self-contained (stdlib only): the app build copies the
fm/lite folder into the app as its own package.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import date

# Settings chosen on validation seasons 2016/17-2019/20 (reports/eredivisie/best_config.json)
DEFAULTS = dict(xi=0.001, window_days=1095, prior_sd=0.35, promoted_att=-0.20, promoted_def=0.15,
                xg_weight=0.4, max_goals=10, fit_rho=True, fit_draw_inflation=False, stretch=1.0,
                stretch_mode="all", draw_boost=0.0)

GH_X = [-3.7504397177257425, -2.366759410734541, -1.1544053947399682, 0.0,
        1.1544053947399682, 2.366759410734541, 3.7504397177257425]
GH_W = [0.000548268855972217, 0.03075712396758652, 0.2401231786050127, 0.45714285714285724,
        0.2401231786050127, 0.03075712396758652, 0.000548268855972217]


# --------------------------------------------------------------------------- linear algebra
def _cholesky(A: list[list[float]]) -> list[list[float]]:
    n = len(A)
    L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        Li = L[i]
        for j in range(i + 1):
            Lj = L[j]
            s = A[i][j] - sum(Li[k] * Lj[k] for k in range(j))
            if i == j:
                Li[i] = math.sqrt(max(s, 1e-300))
            else:
                Li[j] = s / Lj[j]
    return L


def _chol_solve(L, b):
    n = len(b)
    y = [0.0] * n
    for i in range(n):
        y[i] = (b[i] - sum(L[i][k] * y[k] for k in range(i))) / L[i][i]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (y[i] - sum(L[k][i] * x[k] for k in range(i + 1, n))) / L[i][i]
    return x


def _forward(L, b):
    n = len(b)
    y = [0.0] * n
    for i in range(n):
        y[i] = (b[i] - sum(L[i][k] * y[k] for k in range(i))) / L[i][i]
    return y


# --------------------------------------------------------------------------- distributions
def poisson_pmf(lam: float, G: int) -> list[float]:
    p = [math.exp(-lam)]
    for k in range(1, G + 1):
        p.append(p[-1] * lam / k)
    return p


def dc_matrix(lh: float, la: float, rho: float, G: int, delta: float = 0.0) -> list[list[float]]:
    ph, pa = poisson_pmf(lh, G), poisson_pmf(la, G)
    M = [[ph[x] * pa[y] for y in range(G + 1)] for x in range(G + 1)]
    M[0][0] *= 1 - lh * la * rho
    M[0][1] *= 1 + lh * rho
    M[1][0] *= 1 + la * rho
    M[1][1] *= 1 - rho
    if delta:
        for x in range(G + 1):
            M[x][x] *= 1 + delta
    s = 0.0
    for x in range(G + 1):
        for y in range(G + 1):
            if M[x][y] < 0:
                M[x][y] = 0.0
            s += M[x][y]
    return [[v / s for v in row] for row in M]


# --------------------------------------------------------------------------- model
@dataclass
class Match:
    date: date
    home: str
    away: str
    fthg: float | None = None
    ftag: float | None = None
    hthg: float | None = None
    htag: float | None = None
    hs: float | None = None
    as_: float | None = None
    hst: float | None = None
    ast: float | None = None
    hxg: float | None = None
    axg: float | None = None
    season: str = ""
    odds: dict = field(default_factory=dict)


@dataclass
class LiteModel:
    teams: list[str]
    theta: list[float]
    chol: list[list[float]]
    rho: float
    s_home: float
    s_away: float
    G: int
    n_train: int
    delta: float = 0.0
    stretch: float = 1.0      # stretches team ratings at prediction time, as in the numpy model
    stretch_mode: str = "all"
    draw_boost: float = 0.0   # extra draw weight at prediction time, as in the numpy model

    @property
    def delta_pred(self) -> float:
        return (1 + self.delta) * (1 + self.draw_boost) - 1

    def _x(self, home: str, away: str):
        n, ix = len(self.teams), {t: i for i, t in enumerate(self.teams)}
        P = 2 + 2 * n
        xh, xa = [0.0] * P, [0.0] * P
        xh[0] = xa[0] = 1.0
        xh[1] = 1.0
        xh[2 + ix[home]] = 1.0; xh[2 + n + ix[away]] = 1.0
        xa[2 + ix[away]] = 1.0; xa[2 + n + ix[home]] = 1.0
        k = self.stretch
        if k == 1.0:
            return xh, xa
        if self.stretch_mode == "supremacy":   # stretch only the strength gap; expected total unchanged
            th = [(a + b + k * (a - b)) / 2 for a, b in zip(xh[2:], xa[2:])]
            ta = [(a + b - k * (a - b)) / 2 for a, b in zip(xh[2:], xa[2:])]
            return xh[:2] + th, xa[:2] + ta
        return xh[:2] + [v * k for v in xh[2:]], xa[:2] + [v * k for v in xa[2:]]

    def log_rates(self, home: str, away: str):
        """Mean (mh, ma) and covariance (vh, va, cov) of the log scoring rates."""
        xh, xa = self._x(home, away)
        mh = sum(a * b for a, b in zip(xh, self.theta))
        ma = sum(a * b for a, b in zip(xa, self.theta))
        zh, za = _forward(self.chol, xh), _forward(self.chol, xa)   # x' H^-1 x = |L^-1 x|^2
        vh = sum(v * v for v in zh); va = sum(v * v for v in za)
        c = sum(a * b for a, b in zip(zh, za))
        return mh, ma, vh, va, c

    def score_matrix(self, home: str, away: str) -> list[list[float]]:
        """Scoreline probabilities integrated over rating uncertainty (7x7 Gauss-Hermite)."""
        mh, ma, vh, va, c = self.log_rates(home, away)
        l11 = math.sqrt(max(vh, 1e-12)); l21 = c / l11; l22 = math.sqrt(max(va - l21 * l21, 1e-12))
        G = self.G
        acc = [[0.0] * (G + 1) for _ in range(G + 1)]
        for xi_, wi in zip(GH_X, GH_W):
            for xj, wj in zip(GH_X, GH_W):
                w = wi * wj
                if w < 1e-9:
                    continue
                # meshgrid order in the numpy version: z0 varies along columns, z1 along rows
                z0, z1 = xj, xi_
                eh = mh + l11 * z0
                ea = ma + l21 * z0 + l22 * z1
                M = dc_matrix(math.exp(eh), math.exp(ea), self.rho, G, self.delta_pred)
                for x in range(G + 1):
                    row, arow = M[x], acc[x]
                    for y in range(G + 1):
                        arow[y] += w * row[y]
        s = sum(map(sum, acc))
        return [[v / s for v in row] for row in acc]

    def band(self, home: str, away: str, n: int = 300, q=(0.1, 0.9), seed: int = 0) -> dict:
        """80% band of H/D/A across plausible ratings (Monte Carlo, fixed seed -> reproducible)."""
        mh, ma, vh, va, c = self.log_rates(home, away)
        l11 = math.sqrt(max(vh, 1e-12)); l21 = c / l11; l22 = math.sqrt(max(va - l21 * l21, 1e-12))
        rng = random.Random(seed)
        H, D, A = [], [], []
        for _ in range(n):
            z0, z1 = rng.gauss(0, 1), rng.gauss(0, 1)
            M = dc_matrix(math.exp(mh + l11 * z0), math.exp(ma + l21 * z0 + l22 * z1), self.rho, self.G, self.delta_pred)
            h, d, a = outcome_probs(M)
            H.append(h); D.append(d); A.append(a)
        out = {}
        for k, v in (("H", H), ("D", D), ("A", A)):
            v.sort()
            out[f"{k}_lo"] = v[int(q[0] * (n - 1))]
            out[f"{k}_hi"] = v[int(q[1] * (n - 1))]
        return out

    def ratings(self) -> list[dict]:
        n = len(self.teams)
        return sorted(({"team": t, "att": self.theta[2 + i], "def": self.theta[2 + n + i]}
                       for i, t in enumerate(self.teams)), key=lambda r: r["def"] - r["att"])


def _ok(v) -> bool:
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def _xg_proxy_coefs(tr: list[Match]) -> tuple[float, float]:
    on, off, g = [], [], []
    for m in tr:
        if all(_ok(v) for v in (m.hst, m.ast, m.hs, m.as_, m.fthg, m.ftag)):
            on += [m.hst, m.ast]; off += [m.hs - m.hst, m.as_ - m.ast]; g += [m.fthg, m.ftag]
    if len(on) < 100:
        return 0.30, 0.03
    a11 = sum(x * x for x in on); a12 = sum(x * y for x, y in zip(on, off)); a22 = sum(y * y for y in off)
    b1 = sum(x * z for x, z in zip(on, g)); b2 = sum(y * z for y, z in zip(off, g))
    det = a11 * a22 - a12 * a12
    k_on = (b1 * a22 - b2 * a12) / det
    k_off = (a11 * b2 - a12 * b1) / det
    return max(k_on, 0.05), max(k_off, 0.0)


def _blend(m: Match, a: float, k_on: float, k_off: float) -> tuple[float, float]:
    gh, ga = float(m.fthg), float(m.ftag)
    if a <= 0:
        return gh, ga
    def one(goals, xg, s, st):
        if _ok(xg):
            return (1 - a) * goals + a * xg
        if _ok(s) and _ok(st):
            return (1 - a) * goals + a * (k_on * st + k_off * (s - st))
        return goals
    return one(gh, m.hxg, m.hs, m.hst), one(ga, m.axg, m.as_, m.ast)


def fit(matches: list[Match], asof: date, extra_teams=(), promoted=frozenset(), **kw) -> LiteModel:
    """Fit on played matches strictly before `asof`."""
    cfg = {**DEFAULTS, **kw}
    tr = [m for m in matches if m.date < asof and (asof - m.date).days <= cfg["window_days"]
          and _ok(m.fthg) and _ok(m.ftag)]
    teams = sorted({m.home for m in tr} | {m.away for m in tr} | set(extra_teams))
    n = len(teams); P = 2 + 2 * n
    ix = {t: i for i, t in enumerate(teams)}
    k_on, k_off = _xg_proxy_coefs(tr)
    rows = []   # (w, y, [param indices])
    for m in tr:
        w = math.exp(-cfg["xi"] * (asof - m.date).days)
        yh, ya = _blend(m, cfg["xg_weight"], k_on, k_off)
        h, a = ix[m.home], ix[m.away]
        rows.append((w, yh, (0, 1, 2 + h, 2 + n + a)))
        rows.append((w, ya, (0, 2 + a, 2 + n + h)))

    prec = [1e-6, 1e-6] + [1 / cfg["prior_sd"] ** 2] * (2 * n)
    theta0 = [0.0] * P
    for t in set(promoted) & set(teams):
        theta0[2 + ix[t]] = cfg["promoted_att"]
        theta0[2 + n + ix[t]] = cfg["promoted_def"]
    theta = theta0[:]
    sw = sum(r[0] for r in rows)
    theta[0] = math.log(max(sum(r[0] * r[1] for r in rows) / sw, 0.1)) if rows else 0.3
    theta[1] = 0.2

    def grad_hess(th):
        g = [-prec[i] * (th[i] - theta0[i]) for i in range(P)]
        H = [[0.0] * P for _ in range(P)]
        for i in range(P):
            H[i][i] = prec[i]
        for w, y, idx in rows:
            eta = min(max(sum(th[i] for i in idx), -5.0), 3.0)
            lam = math.exp(eta)
            r, c = w * (y - lam), w * lam
            for i in idx:
                g[i] += r
                Hi = H[i]
                for j in idx:
                    Hi[j] += c
        return g, H

    for _ in range(50):
        g, H = grad_hess(theta)
        step = _chol_solve(_cholesky(H), g)
        theta = [a + b for a, b in zip(theta, step)]
        if max(abs(s) for s in step) < 1e-8:
            break
    _, H = grad_hess(theta)
    L = _cholesky(H)

    # rho / draw inflation: weighted log-likelihood of actual scores given the ratings
    G = cfg["max_goals"]
    obs = []
    for m in tr:
        w = math.exp(-cfg["xi"] * (asof - m.date).days)
        h, a = ix[m.home], ix[m.away]
        lh = math.exp(min(max(theta[0] + theta[1] + theta[2 + h] + theta[2 + n + a], -5), 3))
        la = math.exp(min(max(theta[0] + theta[2 + a] + theta[2 + n + h], -5), 3))
        ph, pa = poisson_pmf(lh, G), poisson_pmf(la, G)
        diag_rest = sum(ph[i] * pa[i] for i in range(2, G + 1))
        obs.append((w, lh, la, min(int(m.fthg), G), min(int(m.ftag), G), ph, pa, sum(ph) * sum(pa), diag_rest))

    def nll(rho, delta):
        tot = 0.0
        for w, lh, la, x, y, ph, pa, base, diag_rest in obs:
            taus = {(0, 0): 1 - lh * la * rho, (0, 1): 1 + lh * rho, (1, 0): 1 + la * rho, (1, 1): 1 - rho}
            Z = base + sum((max(t, 0.0) - 1) * ph[i] * pa[j] for (i, j), t in taus.items())
            Z += delta * (max(taus[(0, 0)], 0.0) * ph[0] * pa[0] + max(taus[(1, 1)], 0.0) * ph[1] * pa[1]
                          + diag_rest)
            t = max(taus.get((x, y), 1.0), 0.0) * (1 + delta if x == y else 1.0)
            p = t * ph[x] * pa[y] / Z
            tot -= w * math.log(max(p, 1e-12))
        return tot

    def golden(f, lo, hi, tol=1e-5):
        gr = (math.sqrt(5) - 1) / 2
        c, d = hi - gr * (hi - lo), lo + gr * (hi - lo)
        fc, fd = f(c), f(d)
        while hi - lo > tol:
            if fc < fd:
                hi, d, fd = d, c, fc
                c = hi - gr * (hi - lo); fc = f(c)
            else:
                lo, c, fc = c, d, fd
                d = lo + gr * (hi - lo); fd = f(d)
        return (lo + hi) / 2

    rho = delta = 0.0
    if len(obs) > 30:
        sweeps = 6 if (cfg["fit_rho"] and cfg["fit_draw_inflation"]) else 1
        for _ in range(sweeps):   # coordinate descent; one pass when only one parameter is free
            if cfg["fit_rho"]:
                rho = golden(lambda r: nll(r, delta), -0.25, 0.25)
            if cfg["fit_draw_inflation"]:
                delta = golden(lambda d: nll(rho, d), -0.3, 0.6)

    # share of goals in the first half
    num_h = den_h = num_a = den_a = 0.0
    for m in tr:
        if _ok(m.hthg) and _ok(m.htag):
            w = math.exp(-cfg["xi"] * (asof - m.date).days)
            num_h += w * m.hthg; den_h += w * m.fthg; num_a += w * m.htag; den_a += w * m.ftag
    s_h = num_h / den_h if den_h else 0.44
    s_a = num_a / den_a if den_a else 0.44
    return LiteModel(teams, theta, L, rho, s_h, s_a, G, len(tr), delta, cfg["stretch"], cfg["stretch_mode"],
                     cfg["draw_boost"])


# --------------------------------------------------------------------------- markets
def outcome_probs(M) -> tuple[float, float, float]:
    G = len(M) - 1
    h = sum(M[x][y] for x in range(G + 1) for y in range(x))
    a = sum(M[x][y] for x in range(G + 1) for y in range(x + 1, G + 1))
    return h, 1 - h - a, a


def _binom_matrix(G: int, s: float):
    B = [[0.0] * (G + 1) for _ in range(G + 1)]
    for x in range(G + 1):
        for a in range(x + 1):
            B[x][a] = math.comb(x, a) * s ** a * (1 - s) ** (x - a)
    return B


def thin(M, s_h: float, s_a: float):
    """Goals in a sub-period: Q = Bh^T M Ba (binomial thinning, exact for Poisson halves)."""
    G = len(M) - 1
    Bh, Ba = _binom_matrix(G, s_h), _binom_matrix(G, s_a)
    T = [[sum(M[x][y] * Ba[y][b] for y in range(G + 1)) for b in range(G + 1)] for x in range(G + 1)]
    return [[sum(Bh[x][a] * T[x][b] for x in range(G + 1)) for b in range(G + 1)] for a in range(G + 1)]


def _block(M, prefix: str, total_lines, team_lines) -> dict:
    G = len(M) - 1
    out = {}
    h, d, a = outcome_probs(M)
    out[prefix + "H"], out[prefix + "D"], out[prefix + "A"] = h, d, a
    ph = [sum(M[x]) for x in range(G + 1)]
    pa = [sum(M[x][y] for x in range(G + 1)) for y in range(G + 1)]
    out[prefix + "xg_h"] = sum(k * p for k, p in enumerate(ph))
    out[prefix + "xg_a"] = sum(k * p for k, p in enumerate(pa))
    out[prefix + "xg_tot"] = out[prefix + "xg_h"] + out[prefix + "xg_a"]
    for L in total_lines:
        o = sum(M[x][y] for x in range(G + 1) for y in range(G + 1) if x + y > L)
        out[f"{prefix}O{L}"], out[f"{prefix}U{L}"] = o, 1 - o
    for L in team_lines:
        oh = sum(p for k, p in enumerate(ph) if k > L); oa = sum(p for k, p in enumerate(pa) if k > L)
        out[f"{prefix}H_O{L}"], out[f"{prefix}H_U{L}"] = oh, 1 - oh
        out[f"{prefix}A_O{L}"], out[f"{prefix}A_U{L}"] = oa, 1 - oa
    out[prefix + "BTTS"] = sum(M[x][y] for x in range(1, G + 1) for y in range(1, G + 1))
    return out


def all_markets(M, s_h: float, s_a: float) -> dict:
    out = _block(M, "", (0.5, 1.5, 2.5, 3.5, 4.5, 5.5), (0.5, 1.5, 2.5, 3.5))
    out.update(_block(thin(M, s_h, s_a), "1H_", (0.5, 1.5, 2.5), (0.5, 1.5)))
    out.update(_block(thin(M, 1 - s_h, 1 - s_a), "2H_", (0.5, 1.5, 2.5), (0.5, 1.5)))
    G = len(M) - 1
    best = max(((x, y) for x in range(G + 1) for y in range(G + 1)), key=lambda t: M[t[0]][t[1]])
    out["top_score"], out["top_score_p"] = f"{best[0]}-{best[1]}", M[best[0]][best[1]]
    return out


def ah_expected_return(M, line: float, side: str, odds: float) -> float:
    """EV per unit of an Asian handicap bet. `line` is the HOME handicap; quarter lines split."""
    if side == "A":
        line = -line
    G = len(M) - 1
    quarter = abs(line * 4 - round(line * 4)) < 1e-9 and abs(line * 2 - round(line * 2)) > 1e-9
    parts = [line - 0.25, line + 0.25] if quarter else [line]
    ev = 0.0
    for L in parts:
        for x in range(G + 1):
            for y in range(G + 1):
                diff = (x - y) if side == "H" else (y - x)
                d = diff + L
                if d > 1e-9:
                    ev += M[x][y] * (odds - 1) / len(parts)
                elif d < -1e-9:
                    ev -= M[x][y] / len(parts)
    return ev
