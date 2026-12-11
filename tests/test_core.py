import numpy as np
import pandas as pd
import pytest

from fm.config import ModelConfig
from fm.eval.betting import _settle_ah
from fm.model import dixon_coles as dc
from fm.model.markets import ah_expected_return, all_markets, thin
from fm.model.simulate import simulate


@pytest.fixture(scope="module")
def synthetic():
    """Two seasons of round-robin matches from known ratings."""
    rng = np.random.default_rng(1)
    teams = [f"T{i}" for i in range(10)]
    att = dict(zip(teams, np.linspace(-0.4, 0.4, 10)))
    dfn = dict(zip(teams, np.linspace(0.3, -0.3, 10)))
    rows, d = [], pd.Timestamp("2020-08-01")
    for rep in range(4):
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                lh = np.exp(0.15 + 0.25 + att[h] + dfn[a]); la = np.exp(0.15 + att[a] + dfn[h])
                gh, ga = rng.poisson(lh), rng.poisson(la)
                rows.append(dict(date=d, home=h, away=a, fthg=gh, ftag=ga,
                                 hthg=rng.binomial(gh, .45), htag=rng.binomial(ga, .45),
                                 hs=np.nan, as_=np.nan, hst=np.nan, ast=np.nan, hxg=np.nan, axg=np.nan))
                d += pd.Timedelta(days=1)
    return pd.DataFrame(rows), att


def test_recovers_ratings(synthetic):
    df, att = synthetic
    f = dc.fit(df, df.date.max() + pd.Timedelta(days=1), ModelConfig(xi=0.0, window_days=10_000, prior_sd=5))
    r = f.ratings().set_index("team").att
    est = r - r.mean()
    true = pd.Series(att) - np.mean(list(att.values()))
    assert np.corrcoef(est[true.index], true)[0, 1] > 0.9
    assert 0.1 < f.theta[1] < 0.4  # home advantage


def test_no_leakage(synthetic):
    df, _ = synthetic
    asof = df.date.iloc[200]
    a = dc.fit(df, asof, ModelConfig())
    tampered = df.copy()
    tampered.loc[tampered.date >= asof, ["fthg", "ftag"]] = 9
    b = dc.fit(tampered, asof, ModelConfig())
    assert np.allclose(a.theta, b.theta) and a.rho == b.rho


def test_markets_consistent(synthetic):
    df, _ = synthetic
    f = dc.fit(df, df.date.max(), ModelConfig())
    P = f.score_matrix("T9", "T0")
    m = all_markets(P, 0.45, 0.43)
    assert abs(m["H"] + m["D"] + m["A"] - 1) < 1e-9
    assert abs(m["O2.5"] + m["U2.5"] - 1) < 1e-9
    assert m["O1.5"] >= m["O2.5"] >= m["O3.5"]          # monotone lines never contradict
    assert abs(m["1H_xg_tot"] + m["2H_xg_tot"] - m["xg_tot"]) < 1e-6
    assert abs(thin(P, .4, .4).sum() - 1) < 1e-9


def test_monte_carlo_matches_exact(synthetic):
    df, _ = synthetic
    f = dc.fit(df, df.date.max(), ModelConfig())
    P = f.score_matrix("T5", "T4")
    m = all_markets(P, 0.45, 0.45)
    sim = simulate(P, 0.45, 0.45, n=200_000, seed=0)
    assert abs((sim.ft_h + sim.ft_a > 2.5).mean() - m["O2.5"]) < 0.005
    assert abs((sim.h2_h + sim.h2_a > 1.5).mean() - m["2H_O1.5"]) < 0.005


def test_uncertainty_widens_tails(synthetic):
    df, _ = synthetic
    f = dc.fit(df, df.date.max(), ModelConfig())
    with_u = all_markets(f.score_matrix("T0", "T9"), .45, .45)
    without = all_markets(f.score_matrix("T0", "T9", with_uncertainty=False), .45, .45)
    assert with_u["O4.5"] >= without["O4.5"]


@pytest.mark.parametrize("margin,line,side,odds,expected", [
    (1, -0.5, "H", 2.0, 1.0), (0, -0.5, "H", 2.0, -1.0), (1, -1.0, "H", 2.0, 0.0),
    (1, -0.75, "H", 2.0, 0.5), (0, -0.25, "H", 2.0, -0.5), (0, -0.25, "A", 2.0, 0.5),
    (-1, 0.5, "A", 1.9, 0.9),
])
def test_ah_settlement(margin, line, side, odds, expected):
    assert _settle_ah(margin, line, side, odds) == pytest.approx(expected)


def test_ah_ev_matches_settlement():
    P = np.zeros((11, 11)); P[2, 1] = 0.5; P[0, 0] = 0.5
    ev, _, _ = ah_expected_return(P, -0.25, "H", 2.0)
    assert ev == pytest.approx(0.5 * 1.0 + 0.5 * -0.5)


def test_zero_odds_fall_back_to_next_source():
    from fm.data.clean import _coalesce
    df = pd.DataFrame({"PSC": [0.0, 2.1, None], "AvgC": [1.9, 2.0, 2.2], "AHh": [-0.5, 0.0, 1.0]})
    assert _coalesce(df, ["PSC", "AvgC"]).tolist() == [1.9, 2.1, 2.2]
    assert _coalesce(df, ["AHh"], is_price=False).tolist() == [-0.5, 0.0, 1.0]
