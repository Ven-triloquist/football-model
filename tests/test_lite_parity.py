"""The app/CLI predictor (pure Python) must reproduce the backtested numpy model."""
import math

import numpy as np
import pandas as pd
import pytest

from fm.config import ModelConfig
from fm.lite import engine
from fm.lite.predict import PICK_MARKETS, choose_pick
from fm.model import dixon_coles as dc
from fm.model.markets import all_markets


def _synthetic(seed=3):
    rng = np.random.default_rng(seed)
    teams = [f"T{i}" for i in range(12)]
    att = dict(zip(teams, rng.normal(0, 0.3, 12)))
    dfn = dict(zip(teams, rng.normal(0, 0.3, 12)))
    rows, d = [], pd.Timestamp("2023-08-01")
    for rep in range(3):
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                gh = rng.poisson(np.exp(0.2 + 0.25 + att[h] + dfn[a]))
                ga = rng.poisson(np.exp(0.2 + att[a] + dfn[h]))
                hs, as_ = rng.poisson(14), rng.poisson(11)
                rows.append(dict(date=d, home=h, away=a, fthg=gh, ftag=ga,
                                 hthg=rng.binomial(gh, .45), htag=rng.binomial(ga, .45),
                                 hs=hs, as_=as_, hst=rng.binomial(hs, .35), ast=rng.binomial(as_, .35),
                                 hxg=np.nan, axg=np.nan, season="2324" if rep < 2 else "2425"))
                d += pd.Timedelta(days=2)
    return pd.DataFrame(rows)


def test_engine_matches_numpy_model():
    df = _synthetic()
    asof = df.date.max() + pd.Timedelta(days=1)
    promo = {"T3"}
    cfg = ModelConfig(xi=0.001, xg_weight=0.4, fit_draw_inflation=False)
    ref = dc.fit(df, asof, cfg, promoted=promo)
    lite_matches = [engine.Match(date=r.date.date(), home=r.home, away=r.away, fthg=r.fthg, ftag=r.ftag,
                                 hthg=r.hthg, htag=r.htag, hs=r.hs, as_=r.as_, hst=r.hst, ast=r.ast)
                    for r in df.itertuples()]
    lite = engine.fit(lite_matches, asof.date(), promoted=promo)
    assert np.allclose(lite.theta, ref.theta, atol=1e-6)
    assert lite.rho == pytest.approx(ref.rho, abs=2e-3)
    assert lite.s_home == pytest.approx(ref.half_share_home, abs=1e-9)
    for h, a in (("T0", "T5"), ("T3", "T11"), ("T7", "T2")):
        m_ref = all_markets(ref.score_matrix(h, a), ref.half_share_home, ref.half_share_away)
        m_lite = engine.all_markets(lite.score_matrix(h, a), lite.s_home, lite.s_away)
        for k in ("H", "D", "A", "O2.5", "BTTS", "H_O1.5", "1H_O0.5", "2H_U1.5", "xg_tot"):
            assert m_lite[k] == pytest.approx(m_ref[k], abs=1e-3), k
        assert m_lite["top_score"] == m_ref["top_score"]


def test_pick_and_settlement_keys():
    M = engine.dc_matrix(1.6, 1.1, -0.05, 10)
    mk = engine.all_markets(M, 0.44, 0.45)
    key, label, p = choose_pick(mk, "Ajax", "PSV")
    assert p <= 0.80 and key in PICK_MARKETS and "{" not in label
    assert all(k in mk for k in PICK_MARKETS)
    assert math.isclose(mk["H"] + mk["D"] + mk["A"], 1, abs_tol=1e-9)


@pytest.mark.parametrize("fit_rho,fit_inf", [(False, True), (True, True)])
def test_engine_matches_numpy_model_draw_modes(fit_rho, fit_inf):
    df = _synthetic(seed=5)
    asof = df.date.max() + pd.Timedelta(days=1)
    ref = dc.fit(df, asof, ModelConfig(xi=0.001, xg_weight=0.4, fit_rho=fit_rho, fit_draw_inflation=fit_inf))
    lite_matches = [engine.Match(date=r.date.date(), home=r.home, away=r.away, fthg=r.fthg, ftag=r.ftag,
                                 hthg=r.hthg, htag=r.htag, hs=r.hs, as_=r.as_, hst=r.hst, ast=r.ast)
                    for r in df.itertuples()]
    lite = engine.fit(lite_matches, asof.date(), fit_rho=fit_rho, fit_draw_inflation=fit_inf)
    assert lite.rho == pytest.approx(ref.rho, abs=3e-3)
    assert lite.delta == pytest.approx(ref.delta, abs=3e-3)
    for h, a in (("T0", "T5"), ("T7", "T2")):
        m_ref = all_markets(ref.score_matrix(h, a), ref.half_share_home, ref.half_share_away)
        m_lite = engine.all_markets(lite.score_matrix(h, a), lite.s_home, lite.s_away)
        for k in ("H", "D", "A", "O2.5", "BTTS"):
            assert m_lite[k] == pytest.approx(m_ref[k], abs=1e-3), k


@pytest.mark.parametrize("mode", ["all", "supremacy"])
def test_engine_matches_numpy_model_with_stretch(mode):
    df = _synthetic(seed=7)
    asof = df.date.max() + pd.Timedelta(days=1)
    cfg = ModelConfig(xi=0.001, xg_weight=0.4, fit_draw_inflation=False, stretch=1.2, stretch_mode=mode)
    ref = dc.fit(df, asof, cfg)
    base = dc.fit(df, asof, ModelConfig(xi=0.001, xg_weight=0.4, fit_draw_inflation=False))
    lite_matches = [engine.Match(date=r.date.date(), home=r.home, away=r.away, fthg=r.fthg, ftag=r.ftag,
                                 hthg=r.hthg, htag=r.htag, hs=r.hs, as_=r.as_, hst=r.hst, ast=r.ast)
                    for r in df.itertuples()]
    lite = engine.fit(lite_matches, asof.date(), fit_draw_inflation=False, stretch=1.2, stretch_mode=mode)
    for h, a in (("T0", "T5"), ("T7", "T2")):
        m_ref = all_markets(ref.score_matrix(h, a), ref.half_share_home, ref.half_share_away)
        m_lite = engine.all_markets(lite.score_matrix(h, a), lite.s_home, lite.s_away)
        for k in ("H", "D", "A", "O2.5", "BTTS"):
            assert m_lite[k] == pytest.approx(m_ref[k], abs=1e-3), k
        mu, _ = ref.log_rates(h, a)
        mu0, _ = base.log_rates(h, a)
        if mode == "supremacy":   # the expected total is untouched, only the gap widens
            assert mu.sum() == pytest.approx(mu0.sum(), abs=1e-9)
        gap_home = mu0[0] - mu0[1] - ref.theta[1]
        assert (mu[0] - mu[1] - ref.theta[1]) == pytest.approx(1.2 * gap_home, abs=1e-9)


@pytest.mark.parametrize("draw", ["rho", "both"])
def test_engine_matches_numpy_model_with_draw_boost(draw):
    df = _synthetic(seed=11)
    asof = df.date.max() + pd.Timedelta(days=1)
    kw = dict(xi=0.001, xg_weight=0.4, fit_rho=True, fit_draw_inflation=draw == "both",
              stretch=1.2, stretch_mode="supremacy")
    ref = dc.fit(df, asof, ModelConfig(**kw, draw_boost=0.12))
    base = dc.fit(df, asof, ModelConfig(**kw))
    lite_matches = [engine.Match(date=r.date.date(), home=r.home, away=r.away, fthg=r.fthg, ftag=r.ftag,
                                 hthg=r.hthg, htag=r.htag, hs=r.hs, as_=r.as_, hst=r.hst, ast=r.ast)
                    for r in df.itertuples()]
    lite = engine.fit(lite_matches, asof.date(), **kw, draw_boost=0.12)
    assert ref.delta == pytest.approx(base.delta) and ref.rho == pytest.approx(base.rho)  # fit untouched
    for h, a in (("T0", "T5"), ("T7", "T2")):
        P, P0 = ref.score_matrix(h, a), base.score_matrix(h, a)
        m_ref = all_markets(P, ref.half_share_home, ref.half_share_away)
        m_lite = engine.all_markets(lite.score_matrix(h, a), lite.s_home, lite.s_away)
        for k in ("H", "D", "A", "O2.5", "BTTS"):
            assert m_lite[k] == pytest.approx(m_ref[k], abs=1e-3), k
        assert np.trace(P) > np.trace(P0)
        # for one matrix only the normalisation changes off the diagonal, so home/away keep their ratio
        # (after averaging over rating uncertainty it moves slightly, since each node renormalises)
        Q, Q0 = ref.score_matrix(h, a, with_uncertainty=False), base.score_matrix(h, a, with_uncertainty=False)
        assert np.tril(Q, -1).sum() / np.triu(Q, 1).sum() == pytest.approx(
            np.tril(Q0, -1).sum() / np.triu(Q0, 1).sum(), rel=1e-9)
