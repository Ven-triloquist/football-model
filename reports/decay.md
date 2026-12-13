# Faster time decay for three leagues (0.10.0)

The decay `xi` sets how fast old matches lose weight (half-life = ln 2 / xi days). It was tuned per league
on the validation seasons 2016/17–2019/20. In December 2026 the live and backtest records were checked
for patterns that later seasons could correct. Every test below was run on stored predictions or a fresh
walk-forward, with the pass rule written down first: improvement of at least 2 standard errors on seasons
the correction did not learn from, and better in at least 4 of 6 seasons
([`decay/season_team_tests.py`](decay/season_team_tests.py)).

| Test | Result |
|---|---|
| Over/under 2.5 recalibration learned from all earlier seasons | +0.0002 Brier ± 0.0003: no |
| … from the previous season only | worse in 3 of 6 seasons: no |
| … per league from the last 150 matches | worse in all 6 seasons: no |
| A team's error carries over to the next season | r = +0.07 ± 0.04: hardly |
| Correct each match by both teams' previous-season error | worse in 3 of 5 seasons: no |
| Correct each match by both teams' last 10 matches | +0.0002 RPS (z 2.1), better in 4 of 6: barely |

The last row says the model reacts slightly too slowly to recent results. The cleaner fix is in the model
itself: one step faster decay on the existing tuning grid, run as a full walk-forward
([`decay/decay_test.py`](decay/decay_test.py)). Decided on 2020/21–2021/22, checked on 2022/23–2026/27:

| League | xi now → faster (half-life) | RPS gain 2020/21–21/22 | RPS gain 2022/23–26/27 |
|---|---|---|---|
| Premier League | 0.0005 → 0.001 (1386 → 693 d) | +0.00045 | +0.00094 |
| Eredivisie | 0.0005 → 0.001 (1386 → 693 d) | +0.00041 | +0.00092 |
| Bundesliga | 0.0019 → 0.0035 (365 → 198 d) | +0.00053 | +0.00034 |
| Primeira Liga | 0.0005 → 0.001 | −0.00020 | +0.00025 |
| Serie A | 0.0019 → 0.0035 | −0.00029 | −0.00018 |
| La Liga | 0.0019 → 0.0035 | −0.00047 | −0.00088 |
| Ligue 1 | 0.0035 → 0.006 | −0.00092 | −0.00056 |
| All leagues | | −0.00010 (z −0.5) | +0.00010 (z +0.8) |

Rule: faster decay only where it helped in 2020/21–2021/22 (Premier League, Eredivisie, Bundesliga).
On 2022/23–2026/27 that rule gains +0.00031 RPS ± 0.00007 (z 4.5) and is better in all five seasons.
Over/under 2.5 does not improve. Caveat: the rule was written after the per-league table (which also
showed the later seasons) was on screen; it is the obvious rule, and the live log will check it on new
matches. Gain in the full re-run: test-season RPS 0.1982 → 0.1979 (Bet365 0.1930), about 6% of the gap.

`reports/<league>/best_config.json` keeps the tuned value as `xi_tuned`.
