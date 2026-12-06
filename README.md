# football-model

Football match prediction model: team-strength goal model → one scoreline
distribution per match → every market (1X2, totals, team totals, half markets,
Asian handicap) derived from it, calibrated, and judged against bookmaker
closing prices in a leakage-free walk-forward backtest.

**Status: seven leagues backtested** (Eredivisie, Premier League, La Liga, Bundesliga, Serie A,
Ligue 1, Primeira Liga). Cross-league table: [`reports/README.md`](reports/README.md); one full
report per league in `reports/<league>/README.md`.

## Quick start

```bash
pip install -r requirements.txt
python -m fm download --league eredivisie   # free CSVs from football-data.co.uk -> data/raw
python -m fm build-db --league eredivisie   # tidy table -> data/football.db (SQLite)
python -m fm tune     --league eredivisie   # grid search on validation seasons only (~2 min, 4 cores)
python -m fm backtest --league eredivisie   # walk-forward 2016/17-2026/27 + report (~30 s)
python -m fm predict  --league eredivisie   # upcoming fixtures: 1X2 %, pick, value flags
python -m fm compare                        # cross-league table -> reports/README.md
python -m fm export-params                  # tuned settings -> fm/lite/params.py (used by the apps)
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
1e-6, markets to 0.1 pp), including the draw-inflation variant. Each league uses its own tuned
settings from `fm/lite/params.py`.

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
| `fm/model/dixon_coles.py` | Time-weighted Dixon-Coles fitted as a penalised Poisson regression (Newton/IRLS, ~0.1 s per fit). Ridge prior on ratings; **promoted teams get a below-average prior**, estimated per league from 2013/14–2019/20 promoted sides (e.g. Eredivisie −0.20 attack, +0.15 defence). Laplace covariance → **rating uncertainty is integrated into every prediction** and gives 1X2 confidence bands. Response can blend goals with xG / a shots-based xG proxy. Low-score correction `rho` and optional league draw inflation. |
| `fm/model/markets.py` | All markets from one score matrix. Halves via exact binomial thinning (`Q1 = Bᵀ P B`), so 1H/2H markets are consistent with FT. Quarter-line AH EV. |
| `fm/model/simulate.py` | Monte Carlo scorelines (FT + halves). Tests confirm it matches the exact matrix; the backtest uses the matrix (same distribution, no sampling noise). |
| `fm/eval/` | RPS / Brier / log-loss / ECE / reliability tables; walk-forward Platt & isotonic calibration; value-pick selection (edge threshold, odds range, line-distance rule, one pick per match, daily cap, ¼-Kelly), settlement, CLV, bootstrap ROI intervals. |
| `fm/backtest.py` | Weekly refit using only matches strictly before that week. |
| `fm/report.py` | Markdown report + reliability and bankroll charts + pick log. |

## Evaluation design

* **Warm-up** 2012/13–2015/16 (training only) · **validation** 2016/17–2019/20
  (all hyper-parameter choices) · **sealed test** 2020/21–2026/27 (1,900–2,400 matches per league).
* Per league, a 45-setting grid (time decay × xG weight × draw treatment) is scored on validation.
  Selection rule, fixed before any results: lowest validation RPS; among settings within 0.0005 RPS
  of the best, the lowest O/U 2.5 log-loss.
* Bets are placed at **Bet365 pre-match** prices and compared with the sharpest available
  **closing** price (Pinnacle until Oct 2025, then Betfair exchange, then market average).
* Calibrators for season S are trained only on out-of-sample predictions from seasons < S.

## Results across seven leagues (test 2020/21 – 2026/27)

| League | RPS model | RPS close | O/U 2.5 log-loss model | O/U close | Value-bet ROI (90% CI) | CLV |
|---|---|---|---|---|---|---|
| Eredivisie | 0.1945 | **0.1860** | 0.6677 | **0.6554** | −8% (−14%, −2%) | −5.0% |
| Premier League | 0.2046 | **0.1971** | 0.6808 | **0.6756** | −2% (−7%, +3%) | −5.2% |
| La Liga | 0.1982 | **0.1914** | 0.6767 | **0.6650** | −12% (−18%, −6%) | −5.2% |
| Bundesliga | 0.2039 | **0.1970** | 0.6559 | **0.6442** | −12% (−18%, −6%) | −4.5% |
| Serie A | 0.1957 | **0.1890** | 0.6873 | **0.6808** | −5% (−10%, 0%) | −4.3% |
| Ligue 1 | 0.2090 | **0.2019** | 0.6849 | **0.6719** | −6% (−12%, −1%) | −4.4% |
| Primeira Liga | 0.1864 | **0.1788** | 0.6819 | **0.6703** | −8% (−14%, −3%) | −6.3% |

* **Same picture in every league.** The model is behind the closing price by 0.007–0.009 RPS everywhere.
  No league has a market the model can beat. Value bets lose in all seven, with negative CLV in all seven.
  The Premier League's −2% is the least bad, but its CLV is −5% like the rest, so that is luck, not edge.
* **The probabilities are trustworthy as probabilities.** Median calibration error is 1–3% across 22 markets.
  The "most likely pick" claims 81–83% and hits 80–84% in every league.
* **Blending:** in six leagues the validation-optimal model weight on top of the pre-match odds is 0.
  In the Eredivisie it was 0.3, which then made test RPS worse (0.1879 → 0.1890).
* **Draws are under-predicted** in five of seven leagues (worst: Eredivisie 22.6% vs 24.6%, Primeira 22.9% vs 24.7%).
* **Settings differ by league, but mostly within noise.** Validation RPS is flat across the top settings
  (the best eight Eredivisie settings span 0.0005 RPS), so the per-league choices
  (decay 0.0005–0.0035, xG weight 0–0.7, rho vs draw inflation) should not be read as real league traits.
* The Eredivisie numbers changed slightly from phase 1 (RPS 0.1931 → 0.1945). The written selection rule
  replaced my earlier hand-picked middle value. I kept the rule's choice rather than the
  setting that happened to score better on test, because picking by test would leak.

## Data limitations (free sources)

* xG only for 2026/27. Earlier seasons use a shots/shots-on-target proxy, re-estimated at every refit.
* No lineups, injuries or kick-off context. Only the Premier League files have a referee column, so a cards model for the other six needs another referee source. The cards model needs a referee source.
* Pinnacle odds stop in Oct 2025.
