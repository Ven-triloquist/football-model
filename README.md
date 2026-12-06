# football-model

Football match prediction model: team-strength goal model → one scoreline
distribution per match → every market (1X2, totals, team totals, half markets,
Asian handicap) derived from it, calibrated, and judged against bookmaker
closing prices in a leakage-free walk-forward backtest.

**Status (phase 1): Eredivisie only.** Report: [`reports/eredivisie/README.md`](reports/eredivisie/README.md)

## Quick start

```bash
pip install -r requirements.txt
python -m fm download --league eredivisie   # free CSVs from football-data.co.uk -> data/raw
python -m fm build-db --league eredivisie   # tidy table -> data/football.db (SQLite)
python -m fm tune     --league eredivisie   # grid search on validation seasons only (~10 min, 4 cores)
python -m fm backtest --league eredivisie   # walk-forward 2016/17-2026/27 + report (~30 s)
python -m fm predict  --league eredivisie   # upcoming fixtures: 1X2 %, pick, value flags
pytest -q
```

## Daily predictions and the apps

`python -m fm predict --league <league>` and the Windows/Android apps run **the same
stdlib-only predictor** (`fm/lite/`). It downloads the free football-data.co.uk files,
fits the backtested model on the device and prints one card per upcoming match:

* home/draw/away %, expected goals, likeliest score, an 80% band on the home-win chance
* **PICK**: the most likely of ~20 markets (1X2, totals, team totals, BTTS, half goals) at or below 80%
* "model vs odds" flags where the model's EV at Bet365 prices is ≥5%. These are shown for
  transparency only: in the backtest such edges *lost* money.
* a pick log that settles itself from later results and shows a 30-day hit rate vs claimed probability

`tests/test_lite_parity.py` checks the predictor against the backtested numpy model (ratings to
1e-6, markets to 0.1 pp). Leagues other than Eredivisie work but are labelled *untested*.

### Getting the apps

The apps are built by GitHub Actions (`.github/workflows/build-apps.yml`), no local Flutter/Android SDK needed:

1. GitHub → **Actions** → **Build apps** → **Run workflow** (or push a tag `v0.2.0` to also create a Release).
2. When it finishes (~20 min), download the artifacts from the run page:
   * `football-model-android` → the `.apk`. On the phone allow "install unknown apps" for your browser/files app and open it.
   * `football-model-windows` → unzip, run `football-model.exe`. Windows SmartScreen will warn
     ("unrecognised app", the exe is not code-signed) → *More info* → *Run anyway*.
3. Updates: run the workflow again and install over the old app. The APK is always signed with the
   same key (repo secrets `ANDROID_KEYSTORE_*`), so the pick log survives updates.

Local desktop run without building: `pip install flet==1.1.4 && flet run app/src/main.py`.

## What's inside

| Module | What it does |
|---|---|
| `fm/data/download.py` | Season CSVs from football-data.co.uk (free, no key). |
| `fm/data/clean.py` | Normalises 14 seasons of changing column names into one schema: goals per half, shots, SoT, xG (2026/27 only), cards, corners, pre-match + closing odds (1X2, O/U 2.5, AH). |
| `fm/db.py` | SQLite store (`matches`, `predictions`). |
| `fm/model/dixon_coles.py` | Time-weighted Dixon-Coles fitted as a penalised Poisson regression (Newton/IRLS, ~0.1 s per fit). Ridge prior on ratings; **promoted teams get a below-average prior** (estimated from 2013–2020 promoted sides: −0.20 attack, +0.15 defence). Laplace covariance → **rating uncertainty is integrated into every prediction** and gives 1X2 confidence bands. Response can blend goals with xG / a shots-based xG proxy. Low-score correction `rho` and optional league draw inflation. |
| `fm/model/markets.py` | All markets from one score matrix. Halves via exact binomial thinning (`Q1 = Bᵀ P B`), so 1H/2H markets are consistent with FT. Quarter-line AH EV. |
| `fm/model/simulate.py` | Monte Carlo scorelines (FT + halves). Tests confirm it matches the exact matrix; the backtest uses the matrix (same distribution, no sampling noise). |
| `fm/eval/` | RPS / Brier / log-loss / ECE / reliability tables; walk-forward Platt & isotonic calibration; value-pick selection (edge threshold, odds range, line-distance rule, one pick per match, daily cap, ¼-Kelly), settlement, CLV, bootstrap ROI intervals. |
| `fm/backtest.py` | Weekly refit using only matches strictly before that week. |
| `fm/report.py` | Markdown report + reliability and bankroll charts + pick log. |

## Evaluation design

* **Warm-up** 2012/13–2015/16 (training only) · **validation** 2016/17–2019/20
  (all hyper-parameter choices) · **sealed test** 2020/21–2026/27 (1,962 matches).
* Bets are placed at **Bet365 pre-match** prices and compared with the sharpest available
  **closing** price (Pinnacle until Oct 2025, then Betfair exchange, then market average).
* Calibrators for season S are trained only on out-of-sample predictions from seasons < S.

## Phase-1 results (Eredivisie, test 2020/21 – 2026/27)

| | Model | Closing market |
|---|---|---|
| 1X2 RPS (lower = better) | 0.1931 | **0.1860** |
| O/U 2.5 log-loss | 0.6665 | **0.6554** |
| Calibration error (ECE), 22 markets | 0.01–0.04 | – |

* **The model is well calibrated** (Pythia-style "most likely pick" claims 80–81%, hits 81.6%)
  **but less accurate than the market.** Blending it into the Bet365 pre-match price makes that price *worse*
  on the test seasons, so the model contains no information the market lacks.
* **Every value-betting configuration loses** (ROI −7% to −13%, 90% CIs below zero; average CLV −5%).
  Bigger "edges" lose *more*: they are model error, not value. ¼-Kelly would have taken 100 → ~1.
* Failure modes from the brief: draws are under-predicted (22.2% predicted vs 24.6% observed); rho alone does not fix it.
  Calibration is fine for promoted teams early in the season, but totals are over-predicted later in the season.
  The line-distance rule had no measurable effect.

See the [full report](reports/eredivisie/README.md) for every table.

## Data limitations (free sources)

* xG only for 2026/27. Earlier seasons use a shots/shots-on-target proxy, re-estimated at every refit.
* No referee, lineups, injuries or kick-off context in the Eredivisie files. The cards model needs a referee source.
* Pinnacle odds stop in Oct 2025.
