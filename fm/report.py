"""Backtest report: probability quality, calibration, draws, promoted teams, betting."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from fm.config import BettingConfig  # noqa: E402
from fm.eval import metrics as M  # noqa: E402
from fm.eval.betting import candidates, select_picks, summarise  # noqa: E402
from fm.eval.calibration import calibrate_1x2, walk_forward_calibrate  # noqa: E402

BLUE, ORANGE, GREY, INK, INK2 = "#257de0", "#f47230", "#9a9a9a", "#191919", "#666666"

# binary markets: column -> outcome function
def binary_outcomes(p: pd.DataFrame) -> dict[str, pd.Series]:
    tot = p.fthg + p.ftag
    h1 = p.hthg + p.htag
    h2 = tot - h1
    o = {
        "H": p.result == "H", "D": p.result == "D", "A": p.result == "A",
        "O1.5": tot > 1.5, "O2.5": tot > 2.5, "O3.5": tot > 3.5, "O4.5": tot > 4.5,
        "BTTS": (p.fthg > 0) & (p.ftag > 0),
        "H_O0.5": p.fthg > 0.5, "H_O1.5": p.fthg > 1.5, "H_O2.5": p.fthg > 2.5,
        "A_O0.5": p.ftag > 0.5, "A_O1.5": p.ftag > 1.5, "A_O2.5": p.ftag > 2.5,
        "1H_O0.5": h1 > 0.5, "1H_O1.5": h1 > 1.5, "1H_O2.5": h1 > 2.5,
        "2H_O0.5": h2 > 0.5, "2H_O1.5": h2 > 1.5, "2H_O2.5": h2 > 2.5,
        "1H_D": p.hthg == p.htag, "2H_D": (p.fthg - p.hthg) == (p.ftag - p.htag),
    }
    return {k: v.astype(int) for k, v in o.items()}


def _fmt(df: pd.DataFrame, digits: int = 4) -> str:
    return df.to_markdown(index=False, floatfmt=f".{digits}f")


def _rel_plot(ax, p_raw, p_cal, y, title):
    ax.plot([0, 1], [0, 1], color=GREY, lw=1, ls="--", zorder=1)
    for p, col, lab in ((p_raw, BLUE, "model (raw)"), (p_cal, ORANGE, "calibrated")):
        if p is None:
            continue
        t = M.reliability(p, y, bins=10)
        t = t[t.n >= 15]
        ax.errorbar(t.mean_pred, t.obs_freq, yerr=[t.obs_freq - t.ci_lo, t.ci_hi - t.obs_freq],
                    color=col, lw=2, marker="o", ms=5, capsize=0, elinewidth=1, label=lab, zorder=3)
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.set_title(title, fontsize=10, color=INK, loc="left")
    ax.grid(color="#e6e6e6", lw=0.6); ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(colors=INK2, labelsize=8)


NAMES = {"eredivisie": "Eredivisie", "premier_league": "Premier League", "la_liga": "La Liga",
         "bundesliga": "Bundesliga", "serie_a": "Serie A", "ligue_1": "Ligue 1", "primeira_liga": "Primeira Liga"}


def build(preds: pd.DataFrame, test_seasons: list[str], out_dir: Path, meta: dict) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    name = NAMES.get(meta.get("league", ""), meta.get("league", "League"))
    preds = preds.sort_values("date").reset_index(drop=True)
    outs = binary_outcomes(preds)

    # ---- walk-forward calibration (trained on earlier seasons only) --------------
    cal = {}
    for method in ("platt", "isotonic"):
        c1 = calibrate_1x2(preds, method)
        cal[method] = {k: c1[k] for k in "HDA"}
        for k, y in outs.items():
            if k in "HDA":
                continue
            tmp = preds.assign(_y=y)
            cal[method][k] = walk_forward_calibrate(tmp, k, "_y", method)
    for k in ("O2.5",):
        preds[f"platt_{k}"] = cal["platt"][k]
        preds[f"platt_U2.5"] = 1 - cal["platt"]["O2.5"]
    for k in "HDA":
        preds[f"platt_{k}"] = cal["platt"][k]

    T = preds.season.isin(test_seasons)
    t = preds[T]
    mk = t.dropna(subset=["m_h", "m_d", "m_a"])
    mH, mD, mA = M.devig(mk.m_h, mk.m_d, mk.m_a)
    to = t.dropna(subset=["m_over25", "m_under25"])
    mO, _ = M.devig(to.m_over25, to.m_under25)

    # ---- 1. headline probability quality -----------------------------------------
    def q1x2(df, pH, pD, pA):
        return {"RPS": M.rps_1x2(pH, pD, pA, df.result.values).mean(),
                "logloss": M.logloss_1x2(pH, pD, pA, df.result.values)}
    rows = []
    for name, (pH, pD, pA) in {
        "model raw": (mk.H, mk.D, mk.A),
        "model + Platt": (cal["platt"]["H"][mk.index], cal["platt"]["D"][mk.index], cal["platt"]["A"][mk.index]),
        "model + isotonic": (cal["isotonic"]["H"][mk.index], cal["isotonic"]["D"][mk.index], cal["isotonic"]["A"][mk.index]),
        "market close (de-vigged)": (mH, mD, mA),
        "naive (season-to-date base rates)": (None, None, None),
    }.items():
        if pH is None:
            # base rates from previous seasons: home/draw/away frequencies
            prior = preds[~T]
            br = prior.result.value_counts(normalize=True)
            pH, pD, pA = (np.full(len(mk), br.get(k, 0)) for k in "HDA")
        rows.append({"forecast": name, "n": len(mk), **q1x2(mk, np.asarray(pH), np.asarray(pD), np.asarray(pA))})
    tab_1x2 = pd.DataFrame(rows)

    rows = []
    yO = outs["O2.5"][to.index]
    for name, p in {"model raw": to["O2.5"], "model + Platt": cal["platt"]["O2.5"][to.index],
                    "model + isotonic": cal["isotonic"]["O2.5"][to.index], "market close (de-vigged)": mO}.items():
        rows.append({"forecast": name, "n": len(to), "Brier": M.brier(p, yO),
                     "logloss": M.logloss(p, yO), "ECE": M.ece(p, yO)})
    tab_ou = pd.DataFrame(rows)

    # per season
    rows = []
    for s, g in mk.groupby("season"):
        gH, gD, gA = M.devig(g.m_h, g.m_d, g.m_a)
        rows.append({"season": s, "n": len(g),
                     "RPS model": M.rps_1x2(g.H, g.D, g.A, g.result.values).mean(),
                     "RPS market": M.rps_1x2(gH, gD, gA, g.result.values).mean(),
                     "draws actual": (g.result == "D").mean(), "draws model": g.D.mean(),
                     "draws market": gD.mean(), "rho": g.rho.mean(), "draw_infl": g.delta.mean()})
    tab_season = pd.DataFrame(rows)

    # ---- 2. calibration of every derived market ----------------------------------
    rows = []
    for k, y in outs.items():
        if k not in preds:
            continue
        yt, pr, pc = y[T], preds.loc[T, k], cal["platt"][k][T]
        rows.append({"market": k, "mean_pred": pr.mean(), "observed": yt.mean(),
                     "ECE raw": M.ece(pr, yt), "ECE Platt": M.ece(pc, yt),
                     "Brier raw": M.brier(pr, yt), "Brier Platt": M.brier(pc, yt),
                     "Brier base-rate": M.brier(np.full(len(yt), y[~T].mean()), yt)})
    tab_cal = pd.DataFrame(rows)

    panels = ["H", "D", "A", "O2.5", "BTTS", "H_O1.5", "A_O1.5", "1H_O0.5", "1H_O1.5", "2H_O1.5", "O3.5", "2H_O0.5"]
    fig, axes = plt.subplots(3, 4, figsize=(13, 10))
    for ax, k in zip(axes.ravel(), panels):
        _rel_plot(ax, preds.loc[T, k], cal["platt"][k][T], outs[k][T], k)
    axes[0, 0].legend(frameon=False, fontsize=8, loc="upper left")
    fig.supxlabel("predicted probability", color=INK2); fig.supylabel("observed frequency (90% CI)", color=INK2)
    fig.suptitle(f"{name} reliability, test seasons {test_seasons[0]}–{test_seasons[-1]}", x=0.01, ha="left", color=INK)
    fig.tight_layout()
    fig.savefig(out_dir / "calibration.png", dpi=110)
    plt.close(fig)

    # Pythia-style "highest-probability pick" check
    pick_markets = ["O1.5", "U3.5", "U4.5", "H_O0.5", "A_O0.5", "H_U2.5", "A_U2.5", "1H_U1.5", "2H_U2.5", "BTTS"]
    for k in ("U3.5", "U4.5", "H_U2.5", "A_U2.5", "1H_U1.5", "2H_U2.5"):
        base = k.replace("U", "O")
        outs[k] = 1 - outs[base]
        cal["platt"][k] = 1 - cal["platt"][base]
    tp = preds[T]
    pm = np.column_stack([cal["platt"][k][T].values for k in pick_markets])
    pm_raw = np.column_stack([tp[k].values for k in pick_markets])
    choose = np.argmax(np.where(pm <= 0.85, pm, -1), axis=1)  # highest prob pick capped at 85%
    hit = np.array([outs[pick_markets[j]][T].values[i] for i, j in enumerate(choose)])
    pp = pm[np.arange(len(choose)), choose]
    ppr = pm_raw[np.arange(len(choose)), choose]
    tab_pick = pd.DataFrame({"claimed (calibrated)": [pp.mean()], "claimed (raw)": [ppr.mean()],
                             "hit rate": [hit.mean()], "n": [len(hit)]})
    pick_mix = pd.Series([pick_markets[j] for j in choose]).value_counts().head(6)

    # ---- 1b. does the model add information beyond the pre-match market? --------
    pb = preds.dropna(subset=["o_h", "o_d", "o_a"])
    qH, qD, qA = M.devig(pb.o_h, pb.o_d, pb.o_a)
    lg = lambda x: np.log(np.clip(np.asarray(x, float), 1e-6, 1))  # noqa: E731
    vb = ~pb.season.isin(test_seasons)
    rows = []
    for w in (0.0, 0.1, 0.2, 0.3, 0.5, 1.0):
        a = np.exp(w * lg(pb.H) + (1 - w) * lg(qH)); b = np.exp(w * lg(pb.D) + (1 - w) * lg(qD))
        c = np.exp(w * lg(pb.A) + (1 - w) * lg(qA)); z = a + b + c
        r = M.rps_1x2(a / z, b / z, c / z, pb.result.values)
        rows.append({"model weight": w, "RPS validation": r[vb].mean(), "RPS test": r[~vb].mean()})
    tab_blend = pd.DataFrame(rows)

    # ---- 3. promoted teams & uncertainty -----------------------------------------
    tp = tp.assign(rnd=tp.groupby("season").cumcount() // 9 + 1)
    promo = tp[(tp.home_promoted | tp.away_promoted)]
    rows = []
    for lab, g in (("promoted involved, rounds 1-10", promo[promo.rnd <= 10]),
                   ("promoted involved, rounds 11+", promo[promo.rnd > 10]),
                   ("no promoted team", tp[~(tp.home_promoted | tp.away_promoted)])):
        rows.append({"subset": lab, "n": len(g), "RPS": M.rps_1x2(g.H, g.D, g.A, g.result.values).mean(),
                     "sd(log rate)": (g.sd_log_lam_h + g.sd_log_lam_a).mean() / 2,
                     "pred goals": g.xg_tot.mean(), "actual goals": (g.fthg + g.ftag).mean(),
                     "pred O3.5": g["O3.5"].mean(), "actual O3.5": ((g.fthg + g.ftag) > 3.5).mean()})
    tab_promo = pd.DataFrame(rows)

    # favourites & draws (the Inter 59% / Porto 60% failure mode)
    fav = tp.assign(pfav=np.maximum(tp.H, tp.A))
    rows = []
    for lo, hi in ((0.45, 0.55), (0.55, 0.65), (0.65, 0.75), (0.75, 1.0)):
        g = fav[(fav.pfav >= lo) & (fav.pfav < hi)]
        won = np.where(g.H >= g.A, g.result == "H", g.result == "A")
        rows.append({"fav prob": f"{lo:.2f}-{hi:.2f}", "n": len(g), "pred fav win": g.pfav.mean(),
                     "actual fav win": won.mean(), "pred draw": g.D.mean(), "actual draw": (g.result == "D").mean()})
    tab_fav = pd.DataFrame(rows)

    # ---- 4. betting ----------------------------------------------------------------
    bet_rows, pick_sets = [], {}
    for probs in ("raw", "platt"):
        for edge in (0.03, 0.05, 0.08):
            for line_rule in (0.0, 0.5):
                cfg = BettingConfig(min_edge=edge, min_line_distance=line_rule)
                c = candidates(t, cfg, prob_prefix="platt_" if probs == "platt" else "")
                pk = select_picks(c, cfg)
                pick_sets[(probs, edge, line_rule)] = pk
                s = summarise(pk).iloc[0].to_dict()
                bet_rows.append({"probs": probs, "min_edge": edge, "line_rule": line_rule, **s,
                                 "kelly_bank_end": pk.bankroll_after_day.iloc[-1] if len(pk) else 100.0})
    tab_bet = pd.DataFrame(bet_rows)
    main_pk = pick_sets[("platt", 0.05, 0.5)]
    tab_bet_mkt = summarise(main_pk, by=["market"])
    tab_bet_season = summarise(main_pk, by=["season"])
    allc = candidates(t, BettingConfig(min_edge=-1, markets=("1x2", "ou25")), prob_prefix="platt_")
    allc["edge_bucket"] = pd.cut(allc.ev, [-1, -0.05, 0, 0.03, 0.05, 0.08, 0.15, 10])
    tab_edge = allc.groupby("edge_bucket", observed=True).agg(
        bets=("pnl", "size"), roi=("pnl", "mean"), avg_clv=("clv", "mean")).reset_index()
    tab_edge["edge_bucket"] = tab_edge.edge_bucket.astype(str)

    # bankroll plot for the main configuration
    if len(main_pk):
        fig, ax = plt.subplots(figsize=(9, 3.2))
        b = main_pk.groupby(main_pk.date.dt.date).bankroll_after_day.last()
        ax.plot(pd.to_datetime(b.index), b.values, color=BLUE, lw=2)
        ax.axhline(100, color=GREY, lw=1, ls="--")
        ax.set_title("Bankroll, ¼-Kelly, Platt-calibrated, edge ≥5%, line rule on (start = 100)",
                     fontsize=10, loc="left", color=INK)
        ax.grid(color="#e6e6e6", lw=0.6)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        ax.tick_params(colors=INK2, labelsize=8)
        fig.tight_layout(); fig.savefig(out_dir / "bankroll.png", dpi=110); plt.close(fig)
        main_pk.to_csv(out_dir / "picks_log.csv", index=False,
                       columns=["date", "season", "home", "away", "market", "selection", "p", "odds", "ev",
                                "close_odds", "p_close_fair", "clv", "kelly_frac", "fthg", "ftag", "pnl"])

    # ---- write markdown ------------------------------------------------------------
    summary = {
        "test_seasons": test_seasons, "n_test": int(T.sum()),
        "rps_model": float(tab_1x2.loc[0, "RPS"]), "rps_market": float(tab_1x2.loc[3, "RPS"]),
        "ou_logloss_model": float(tab_ou.loc[0, "logloss"]), "ou_logloss_market": float(tab_ou.loc[3, "logloss"]),
        "betting_main": {k: (float(v) if isinstance(v, (int, float, np.floating)) else v)
                         for k, v in tab_bet[(tab_bet.probs == "platt") & (tab_bet.min_edge == 0.05)
                                             & (tab_bet.line_rule == 0.5)].iloc[0].items()},
        "blend_best_weight_validation": float(tab_blend.loc[tab_blend["RPS validation"].idxmin(), "model weight"]),
        "blend_rps_test_market_only": float(tab_blend.loc[0, "RPS test"]),
        "blend_rps_test_at_val_best": float(tab_blend.loc[tab_blend["RPS validation"].idxmin(), "RPS test"]),
        "ece_median_raw": float(tab_cal["ECE raw"].median()), "ece_max_raw": float(tab_cal["ECE raw"].max()),
        "draw_pred": float(t.D.mean()), "draw_actual": float((t.result == "D").mean()),
        "pick_claimed": float(tab_pick.iloc[0]["claimed (calibrated)"]), "pick_hit": float(tab_pick.iloc[0]["hit rate"]),
        **meta,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, default=str))

    md = [f"# {name} backtest report\n",
          f"Walk-forward, refit weekly on data strictly before each week. Test seasons "
          f"**{test_seasons[0]} – {test_seasons[-1]}** ({int(T.sum())} matches). Hyper-parameters were chosen on "
          f"validation seasons {meta.get('validation_seasons')} only; test seasons were not used for any choice.\n",
          f"Model config: `{json.dumps(meta.get('model_config'))}`\n",
          "## 1. Probability quality vs the market\n",
          "### 1X2 (lower is better)\n", _fmt(tab_1x2), "\n",
          "### Over/Under 2.5\n", _fmt(tab_ou), "\n",
          "### Does the model add information beyond the Bet365 pre-match price?\n",
          "Log-linear pool of model and de-vigged pre-match odds (weight 0 = market only). "
          "If the model knew something the market did not, some weight > 0 would lower test RPS.\n",
          _fmt(tab_blend), "\n",
          "### Per season (1X2)\n", _fmt(tab_season, 3), "\n",
          "## 2. Calibration of all derived markets (test seasons)\n",
          "Every market comes from the same scoreline matrix. Platt = walk-forward logistic recalibration "
          "trained only on earlier seasons' out-of-sample predictions.\n",
          "![calibration](calibration.png)\n", _fmt(tab_cal), "\n",
          "### 'Highest-probability pick' check (Pythia-style, capped at 85%)\n",
          "For each match the single most likely of: " + ", ".join(pick_markets) + ".\n",
          _fmt(tab_pick, 3), "\n", "Most chosen markets: " + ", ".join(f"{k} ({v})" for k, v in pick_mix.items()) + "\n",
          "## 3. Failure modes from the brief\n",
          "### Favourites and draws\n", _fmt(tab_fav, 3), "\n",
          "### Promoted teams / rating uncertainty\n", _fmt(tab_promo, 3), "\n",
          "## 4. Value picks vs Bet365 pre-match prices\n",
          "Bets placed at Bet365 pre-match odds; CLV measured against the de-vigged sharpest closing price "
          "(Pinnacle → Betfair exchange → market average). One pick per match, max 5 per day, odds 1.30–6.00. "
          "line_rule = skip totals within 0.5 goals of the expected total. ROI is per 1u flat stake with a "
          "bootstrap 90% interval.\n",
          _fmt(tab_bet, 3), "\n",
          "### Main configuration (Platt, edge ≥5%, line rule) by market\n", _fmt(tab_bet_mkt, 3), "\n",
          "### Main configuration by season\n", _fmt(tab_bet_season, 3), "\n",
          "### All 1X2 + O/U 2.5 selections by model edge bucket (no filters)\n", _fmt(tab_edge, 3), "\n",
          "![bankroll](bankroll.png)\n",
          "Full pick log: [`picks_log.csv`](picks_log.csv)\n"]
    text = "\n".join(md)
    (out_dir / "README.md").write_text(text)
    return text


def compare_leagues(reports_dir: Path | None = None) -> str:
    """Cross-league table from each reports/<league>/summary.json -> reports/README.md."""
    from fm.config import REPORTS_DIR
    reports_dir = reports_dir or REPORTS_DIR
    rows = []
    for key, name in NAMES.items():
        f = reports_dir / key / "summary.json"
        if not f.exists():
            continue
        s = json.loads(f.read_text())
        b = s["betting_main"]
        cf = reports_dir / key / "best_config.json"
        c = json.loads(cf.read_text()) if cf.exists() else {}
        rows.append({"league": name, "n test": s["n_test"],
                     "RPS model": s["rps_model"], "RPS close": s["rps_market"],
                     "gap": s["rps_model"] - s["rps_market"],
                     "O/U ll model": s["ou_logloss_model"], "O/U ll close": s["ou_logloss_market"],
                     "blend w (val)": s.get("blend_best_weight_validation"),
                     "ECE med": s.get("ece_median_raw"), "ECE max": s.get("ece_max_raw"),
                     "draw pred": s.get("draw_pred"), "draw act": s.get("draw_actual"),
                     "bets": int(b.get("bets") or 0), "ROI": b.get("roi"), "CLV": b.get("avg_clv"),
                     "xi": c.get("xi"), "xG w": c.get("xg_weight"), "draw": c.get("draw"),
                     "promoted att/def": f"{c.get('promoted_att', 0):+.2f}/{c.get('promoted_def', 0):+.2f}"})
    tab = pd.DataFrame(rows)
    md = ["# All leagues, sealed test seasons\n",
          "One row per league, from `reports/<league>/summary.json`. Each league's settings were tuned on its own "
          "2016/17–2019/20 seasons; test = 2020/21 onwards. RPS and O/U log-loss: lower is better. "
          "`gap` > 0 means the model is worse than the de-vigged closing price. `blend w (val)` is the model weight "
          "in a model+pre-match-odds pool that minimised validation RPS (0 = the model adds nothing). Betting row: "
          "Platt-calibrated, edge ≥ 5%, 0.5-goal line rule, ¼-Kelly.\n", _fmt(tab), "\n"]
    (reports_dir / "README.md").write_text("\n".join(md))
    return _fmt(tab)
