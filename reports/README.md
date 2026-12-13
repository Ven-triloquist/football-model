# All leagues, sealed test seasons

One row per league, from `reports/<league>/summary.json`. Each league's settings were tuned on its own 2016/17–2019/20 seasons; test = 2020/21 onwards. RPS and O/U log-loss: lower is better. `gap` > 0 means the model is worse than the de-vigged closing price. `blend w (val)` is the model weight in a model+pre-match-odds pool that minimised validation RPS (0 = the model adds nothing). Betting row: Platt-calibrated, edge ≥ 5%, 0.5-goal line rule, ¼-Kelly.

| league         |   n test |   RPS model |   RPS close |    gap |   O/U ll model |   O/U ll close |   blend w (val) |   ECE med |   ECE max |   draw pred |   draw act |   bets |     ROI |     CLV |     xi |   xG w | draw    | promoted att/def   |
|:---------------|---------:|------------:|------------:|-------:|---------------:|---------------:|----------------:|----------:|----------:|------------:|-----------:|-------:|--------:|--------:|-------:|-------:|:--------|:-------------------|
| Eredivisie     |     1962 |      0.1945 |      0.1860 | 0.0085 |         0.6680 |         0.6554 |          0.2000 |    0.0278 |    0.0479 |      0.2141 |     0.2457 |   1474 | -0.0961 | -0.0491 | 0.0010 | 0.0000 | rho     | -0.20/+0.15        |
| Premier League |     2410 |      0.2038 |      0.1971 | 0.0067 |         0.6813 |         0.6756 |          0.1000 |    0.0187 |    0.0300 |      0.2217 |     0.2382 |   1699 | -0.0471 | -0.0521 | 0.0010 | 0.4000 | rho     | -0.26/+0.13        |
| La Liga        |     2421 |      0.1973 |      0.1914 | 0.0059 |         0.6761 |         0.6650 |          0.0000 |    0.0201 |    0.0483 |      0.2577 |     0.2648 |   1691 | -0.1234 | -0.0523 | 0.0019 | 0.0000 | both    | -0.16/+0.10        |
| Bundesliga     |     1935 |      0.2029 |      0.1970 | 0.0058 |         0.6576 |         0.6442 |          0.0000 |    0.0314 |    0.0565 |      0.2332 |     0.2506 |   1434 | -0.0788 | -0.0435 | 0.0035 | 0.7000 | both    | -0.19/+0.07        |
| Serie A        |     2410 |      0.1939 |      0.1890 | 0.0049 |         0.6881 |         0.6808 |          0.0000 |    0.0214 |    0.0339 |      0.2433 |     0.2643 |   1436 | -0.0431 | -0.0422 | 0.0019 | 0.4000 | rho     | -0.17/+0.24        |
| Ligue 1        |     2166 |      0.2078 |      0.2019 | 0.0059 |         0.6849 |         0.6719 |          0.0000 |    0.0174 |    0.0358 |      0.2360 |     0.2447 |   1398 | -0.1056 | -0.0475 | 0.0035 | 0.4000 | inflate | -0.14/+0.08        |
| Primeira Liga  |     1943 |      0.1842 |      0.1788 | 0.0053 |         0.6810 |         0.6703 |          0.1000 |    0.0243 |    0.0506 |      0.2190 |     0.2465 |   1208 | -0.1245 | -0.0663 | 0.0005 | 0.4000 | rho     | -0.13/+0.15        |

