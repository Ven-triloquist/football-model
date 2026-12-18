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
* Bet365's home/draw/away % (margin removed) under the model's, and a "check team news" note when the two
  differ by 10 points or more on one outcome (in the backtest Bet365 was closer in about 60% of those matches)
* a pick log that settles itself from later results

The apps have two screens. On a phone they sit in a bottom bar; on a window 840 px or wider (desktop,
tablet) in a side rail, with the match cards in a grid of two or three columns.

Look (0.8.0): a dark "matchday" theme, one colour per league and per team, the Barlow typeface (bundled in
`app/src/assets/fonts`, SIL Open Font License) and an app icon of a football inside a percentage arc
(drawn by `app/icon_svg.py`; `assets/icon.png` for Android, `assets/icon_windows.png` for Windows).

* **Matches**: all seven leagues together, *Today / Tomorrow / 7 days*, filter by league, sort by kick-off,
  clearest favourite or biggest gap with Bet365. A strip on top counts the matches, the ones to check and the
  next kick-off. Each card shows the teams with their expected goals, the model's home/draw/away bar with
  Bet365's thinner bar under it, the pick and any notes (check team news, promoted team). Once a match has kicked off the card says *Live*,
  then *Result soon*; with the final score it shows *Full time*, the score and whether the pick came true. Scores
  come from `scores.json`, which the scheduled job writes next to the live log (football-data.org, minutes after
  the match, for every recent match whether saved or not), and from the settled live log. Next to the status line a
  chip counts down to the job's next run (*Next update ~14:37 · in 1h 52m*); the job saves its run times in
  `scores.json`, so the app follows `LIVE_LOG_RUNS_PER_DAY` once the job has run with a new value. While the
  app is open it fetches the new data by itself about 12 minutes after each run. Tap a card for the
  full match: model vs Bet365 per outcome with the gap, the 80% band, over/under goal lines, team-to-score and
  half markets, and a correct-score heatmap (0–5 goals each). Kick-off times are converted from UK time to the device's own time zone. The last
  cards show instantly at start; downloads (in parallel) and refits run in the background, and a league is
  only refitted when its data changed. When a download fails the app keeps using the copy it saved before,
  and since 0.10.1 the status line says so (*could not download any new data (using what was saved 13 Dec):
  the reason*); before, it said *Updated* over an old fixtures list whose matches had all been played, which
  left an empty match list with no explanation.
* **Track record**, two sources that are never mixed:
  * *Backtest*: every test-season prediction (2020/21 onward, about 15,000 matches) bundled with the app
    (`fm/lite/backtest_record.csv.gz`, written by `python -m fm export-record`), scored with the app's own
    pick rule.
  * *Live*: the one shared record kept by the scheduled job below. The app downloads `pick_log.json` from
    the public `live-log` branch each time it updates (and shows the last copy when offline), so the phone
    and the desktop show the same matches whether or not they were open. Each entry is marked with the
    version that saved it; results marked *early result* come from football-data.org and are confirmed or
    replaced by football-data.co.uk a few days later. Since 0.7.0 the app no longer keeps a log of its own;
    entries that only an older app saved on a device are not shown. (Before 0.6.1 the app judged kick-off
    from midnight, so it could still save a match that had started that day.)
  Once matches are settled, both start with up to four tiles (matches, picks that came true, model error, Bet365 closer on big gaps), then: model vs bookmaker (RPS against Bet365 with the margin removed), the matches where the two disagreed by 10+ points, the picks (hit rate vs claimed, by band), each pick type against its own claim (*more than claimed* or *less than claimed* only when the gap is bigger than luck explains at 95%; under 30 picks greyed out; also in `LIVE.md`), whether the
  home/draw/away percentages come true, then every match with filters for league, period and hits/misses.

### The scheduled live log (no app needed)

`.github/workflows/live-log.yml` calls `python -m fm.lite.scheduled`. It saves every upcoming match of the
seven leagues before kick-off and settles finished ones, on the `live-log` branch: `pick_log.json` (same
format as the app's log), `scores.json` (final scores of recent matches, for the cards) and `LIVE.md`, a page
to read on GitHub with the totals, the latest results and the saved upcoming matches. Each run takes about
ten seconds. The repository is public, so GitHub's standard runners cost nothing.

**What starts it.** GitHub's own schedule did not fire reliably for this repository (no run for the first
day, then hours late), so [cron-job.org](https://cron-job.org) (free) starts the workflow through GitHub's
API, one job that fires five times a day, all at :37 past the hour:

| UTC | Suriname | Why |
|---|---|---|
| 05:37 | 02:37 | overnight results |
| 10:37 | 07:37 | before the weekend's early kick-offs |
| 13:37 | 10:37 | after football-data.co.uk publishes the fixtures |
| 17:37 | 14:37 | before the evening kick-offs |
| 21:37 | 18:37 | the evening's results |

Its crontab in cron-job.org, with time zone America/Cayenne (UTC−3, as Suriname): `37 2,7,10,14,18 * * *`.

The job: POST to
`https://api.github.com/repos/Ven-triloquist/football-model/actions/workflows/live-log.yml/dispatches`,
body `{"ref":"main"}`, headers `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`,
`Content-Type: application/json`; a good call answers 204. The token is a GitHub fine-grained token limited
to this repository with only *Actions: read and write* (it can start and cancel workflows here, nothing
else). **It expires after a year (December 2027)**: make a new one under *GitHub → Settings → Developer
settings → Fine-grained tokens* and paste it into the job; until then the jobs answer 401 and the
log stops updating. A run by hand (*Actions → Live log → Run workflow*) always works.

The repository variable `LIVE_LOG_RUNS_PER_DAY` (*Settings → Secrets and variables → Actions →
Variables*, default 5) no longer decides whether a run goes; it tells the app's countdown which times to
expect, counting in the order 13:37, 17:37, 10:37, 05:37, 21:37 (then 15:37, 19:37, 01:37 UTC). To run
fewer, drop hours from the end of that order in the crontab and set the variable to match.

Results come from football-data.co.uk (final) and, if the repository has a `FOOTBALL_DATA_ORG_KEY` secret,
earlier from [football-data.org](https://www.football-data.org)'s free plan (`fm/lite/fdorg.py`). Its team
names differ, so a match is only paired when league, date, kick-off time and both teams fit, and one pairing
is clearly best; football-data.co.uk's result replaces it when it arrives. To add the key: sign up at
football-data.org (free), then on GitHub *Settings → Secrets and variables → Actions → New repository
secret*, name `FOOTBALL_DATA_ORG_KEY`.


`tests/test_lite_parity.py` checks the predictor against the backtested numpy model (ratings to
1e-6, markets to 0.1 pp), including the draw-inflation variant. Each league uses its own tuned
settings from `fm/lite/params.py`.

### Getting the apps

The apps are built by GitHub Actions (`.github/workflows/build-apps.yml`), no local Flutter/Android SDK needed.

**Download:** GitHub → **Releases** → latest version. The files download as they are, no zip:

* `football-model-<version>.apk`: open it on the phone and allow "install unknown apps" for your browser or files app.
* `football-model-<version>-setup.exe`: Windows installer. It installs for your user only (no admin prompt),
  adds a Start-menu entry and replaces an older version. SmartScreen will warn the first time, because the
  installer is not code-signed: *More info* → *Run anyway*.
* `football-model-<version>-windows-portable.zip`: the same Windows app without installing. Unzip and run the `.exe`.

**New release:** push a version tag, e.g. `git tag v0.3.0 && git push origin v0.3.0`. About 20 minutes later
the release appears with all three files. Builds from pull requests or **Run workflow** only produce
expiring, zipped build artifacts on the run page. Install a new release over the old one: the APK is
always signed with the same key (repo secrets `ANDROID_KEYSTORE_*`), so the pick log survives updates.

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
* **One exception since 0.10.0:** the decay of the Premier League, Eredivisie and Bundesliga was made one
  grid step faster, decided on the test seasons 2020/21–2021/22 and checked on 2022/23–2026/27 (+0.0003 RPS,
  z 4.5, better in all five seasons). For those three leagues the first two test seasons are therefore no
  longer untouched; 2022/23 onward still is. Details and the tests that failed: [`reports/decay.md`](reports/decay.md).
* Bets are placed at **Bet365 pre-match** prices and compared with the sharpest available
  **closing** price (Pinnacle until Oct 2025, then Betfair exchange, then market average).
* Calibrators for season S are trained only on out-of-sample predictions from seasons < S.

## Results across seven leagues (test 2020/21 – 2026/27)

| League | RPS model | RPS close | O/U 2.5 log-loss model | O/U close | Value-bet ROI (90% CI) | CLV |
|---|---|---|---|---|---|---|
| Eredivisie | 0.1952 | **0.1860** | 0.6686 | **0.6554** | −10% (−16%, −5%) | −4.9% |
| Premier League | 0.2046 | **0.1971** | 0.6818 | **0.6756** | −4% (−9%, +1%) | −5.3% |
| La Liga | 0.1973 | **0.1914** | 0.6761 | **0.6650** | −12% (−18%, −7%) | −5.2% |
| Bundesliga | 0.2033 | **0.1970** | 0.6565 | **0.6442** | −12% (−18%, −6%) | −4.4% |
| Serie A | 0.1939 | **0.1890** | 0.6881 | **0.6808** | −4% (−11%, +2%) | −4.2% |
| Ligue 1 | 0.2078 | **0.2019** | 0.6849 | **0.6719** | −11% (−16%, −4%) | −4.7% |
| Primeira Liga | 0.1842 | **0.1788** | 0.6810 | **0.6703** | −12% (−18%, −6%) | −6.6% |

* **Same picture in every league.** The model is behind the closing price by 0.005–0.009 RPS everywhere.
  No league has a market the model can beat. Value bets lose in all seven, with negative CLV in all seven.
  The Premier League and Serie A (−4%) are the least bad, but their CLV is −4 to −5% like the rest, so that
  is luck, not edge.
* **The probabilities are trustworthy as probabilities.** Median calibration error is 1–3% across 22 markets.
  The "most likely pick" claims 80–83% and hits 80–84% in every league.
* **Blending:** in six leagues the validation-optimal model weight on top of the pre-match odds is 0.
  In the Eredivisie it was 0.3, which then made test RPS worse (0.1879 → 0.1890).
* **Rating stretch (0.4.0).** The ridge prior shrank team ratings too far: "60–70%" home/draw/away
  calls happened 70.5% of the time. Every league now widens the strength gap between the two teams by 1.2
  at prediction time, leaving the expected total goals unchanged (`stretch_mode: supremacy`). Both the mode
  and the 1.2 were chosen on the validation seasons by a rule fixed beforehand (`python -m fm stretch`,
  [reports/stretch.md](reports/stretch.md)). On test: RPS 0.1991 → 0.1982 over all leagues (better in five,
  equal in the Premier League, Eredivisie 0.1945 → 0.1952); O/U 2.5 log-loss 0.6771 → 0.6773; "60–70%" now
  happens 66.9%, "70%+" 77.8% against 78.0% claimed. Value bets still lose in every league.
* **Draws are under-predicted, and boosting them does not help (0.6.0).** On test the model gives 23.3% to
  draws, Bet365 24.5%, and 25.1% happened (Eredivisie 21.4% vs 24.6%, Primeira 21.9% vs 24.7%). A
  prediction-time draw boost (`draw_boost`) was tested with a rule fixed beforehand (`python -m fm draw`,
  [reports/draw.md](reports/draw.md)): on the validation seasons no boost beat none, so it stays at 0.
  The 2016/17–2019/20 seasons had fewer draws (23.5–24.4%) than most seasons since, and the model was
  only ~1 point short there. Even with hindsight on test, the boost that matches the average draw rate
  (about 0.1) leaves RPS at 0.1982 and improves 1X2 log-loss by 0.0008: the average looks right but
  the model cannot tell *which* matches will be draws any better.
* **Model vs bookmaker, match by match (0.6.0).** When the model and Bet365 (margin removed) differ by
  10 points or more on the home win, draw or away win (14% of test matches), Bet365 was closer in about
  60% of them, and more often the bigger the gap. A big gap usually means the model is missing something,
  such as team news, rather than the bookmaker being wrong. The app shows Bet365's numbers on every card and marks these
  matches.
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
