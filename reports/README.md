# All leagues, sealed test seasons

One row per league, from `reports/<league>/summary.json`. Each league's settings were tuned on its own 2016/17–2019/20 seasons; test = 2020/21 onwards. RPS and O/U log-loss: lower is better. `gap` > 0 means the model is worse than the de-vigged closing price. `blend w (val)` is the model weight in a model+pre-match-odds pool that minimised validation RPS (0 = the model adds nothing). Betting row: Platt-calibrated, edge ≥ 5%, 0.5-goal line rule, ¼-Kelly.

| league         |   n test |   RPS model |   RPS close |    gap |   O/U ll model |   O/U ll close |   blend w (val) |   ECE med |   ECE max |   draw pred |   draw act |   bets |     ROI |     CLV |     xi |   xG w | draw    | promoted att/def   |
|:---------------|---------:|------------:|------------:|-------:|---------------:|---------------:|----------------:|----------:|----------:|------------:|-----------:|-------:|--------:|--------:|-------:|-------:|:--------|:-------------------|
| Eredivisie     |     1962 |      0.1945 |      0.1860 | 0.0085 |         0.6677 |         0.6554 |          0.3000 |    0.0232 |    0.0358 |      0.2262 |     0.2457 |   1409 | -0.0819 | -0.0504 | 0.0005 | 0.0000 | rho     | -0.20/+0.15        |
| Premier League |     2410 |      0.2046 |      0.1971 | 0.0075 |         0.6808 |         0.6756 |          0.0000 |    0.0136 |    0.0225 |      0.2309 |     0.2382 |   1850 | -0.0219 | -0.0524 | 0.0005 | 0.4000 | rho     | -0.26/+0.13        |
| La Liga        |     2421 |      0.1982 |      0.1914 | 0.0068 |         0.6767 |         0.6650 |          0.0000 |    0.0190 |    0.0422 |      0.2671 |     0.2648 |   1617 | -0.1197 | -0.0517 | 0.0019 | 0.0000 | both    | -0.16/+0.10        |
| Bundesliga     |     1935 |      0.2039 |      0.1970 | 0.0069 |         0.6559 |         0.6442 |          0.0000 |    0.0268 |    0.0460 |      0.2434 |     0.2506 |   1455 | -0.1151 | -0.0445 | 0.0019 | 0.7000 | both    | -0.19/+0.07        |
| Serie A        |     2410 |      0.1957 |      0.1890 | 0.0067 |         0.6873 |         0.6808 |          0.0000 |    0.0187 |    0.0551 |      0.2530 |     0.2643 |   1719 | -0.0519 | -0.0429 | 0.0019 | 0.4000 | rho     | -0.17/+0.24        |
| Ligue 1        |     2166 |      0.2090 |      0.2019 | 0.0071 |         0.6849 |         0.6719 |          0.0000 |    0.0151 |    0.0328 |      0.2439 |     0.2447 |   1534 | -0.0617 | -0.0442 | 0.0035 | 0.4000 | inflate | -0.14/+0.08        |
| Primeira Liga  |     1943 |      0.1864 |      0.1788 | 0.0076 |         0.6819 |         0.6703 |          0.0000 |    0.0204 |    0.0612 |      0.2290 |     0.2465 |   1322 | -0.0835 | -0.0632 | 0.0005 | 0.4000 | rho     | -0.13/+0.15        |

