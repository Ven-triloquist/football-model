"""Walk-forward backtest: refit weekly on data strictly before each week."""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

from fm.config import ModelConfig
from fm.model import dixon_coles as dc
from fm.model.markets import all_markets, ah_expected_return

KEEP_MARKETS = None  # all


def promoted_teams(matches: pd.DataFrame) -> dict[str, set[str]]:
    """Teams in a season that were not in the previous season (newcomers/promoted)."""
    seasons = sorted(matches.season.unique())
    out: dict[str, set[str]] = {seasons[0]: set()}
    for prev, cur in zip(seasons, seasons[1:]):
        tp = set(matches.loc[matches.season == prev, "home"])
        tc = set(matches.loc[matches.season == cur, "home"])
        out[cur] = tc - tp
    return out


def walk_forward(matches: pd.DataFrame, seasons: list[str], cfg: ModelConfig,
                 with_bands: bool = False, verbose: bool = True) -> pd.DataFrame:
    matches = matches.sort_values("date").reset_index(drop=True)
    promo = promoted_teams(matches)
    out = []
    t0 = time.time()
    for season in seasons:
        sdf = matches[matches.season == season]
        week = sdf.date.dt.isocalendar()
        keys = week.year.astype(str) + "-" + week.week.astype(str).str.zfill(2)
        for _, block in sdf.groupby(keys, sort=True):
            asof = block.date.min().normalize()
            teams = sorted(set(block.home) | set(block.away))
            model = dc.fit(matches, asof, cfg, extra_teams=teams, promoted=promo.get(season, set()))
            for r in block.itertuples(index=False):
                P = model.score_matrix(r.home, r.away)
                m = all_markets(P, model.half_share_home, model.half_share_away)
                rec = {"match_id": r.match_id, "rho": model.rho, "delta": model.delta,
                       "n_train": model.n_train, **m}
                if np.isfinite(r.ah_line) and np.isfinite(r.o_ahh) and np.isfinite(r.o_aha):
                    rec["ev_ahh"], rec["pw_ahh"], _ = ah_expected_return(P, r.ah_line, "H", r.o_ahh)
                    rec["ev_aha"], rec["pw_aha"], _ = ah_expected_return(P, r.ah_line, "A", r.o_aha)
                if with_bands:
                    rec.update(model.prob_band(r.home, r.away))
                mu, S = model.log_rates(r.home, r.away)
                rec["lam_h"], rec["lam_a"] = float(np.exp(mu[0])), float(np.exp(mu[1]))
                rec["sd_log_lam_h"], rec["sd_log_lam_a"] = float(np.sqrt(S[0, 0])), float(np.sqrt(S[1, 1]))
                rec["home_promoted"] = r.home in promo.get(season, set())
                rec["away_promoted"] = r.away in promo.get(season, set())
                out.append(rec)
        if verbose:
            print(f"  {season}: {len(sdf)} matches  ({time.time() - t0:.0f}s)")
    preds = pd.DataFrame(out)
    res = matches.merge(preds, on="match_id", how="inner")
    res["result"] = np.where(res.fthg > res.ftag, "H", np.where(res.fthg < res.ftag, "A", "D"))
    return res
