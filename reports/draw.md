# Draw boost

Every draw scoreline is multiplied by (1 + boost) at prediction time and the matrix renormalised, on top of each league's fitted draw settings and the 1.2 stretch. Rules, fixed before running, validation seasons 2016/17-2019/20 only: (1) one pooled boost, the grid value with the lowest pooled validation RPS; (2) a league gets its own optimum only if it beats the pooled value on its validation RPS by more than 0.0005. Test seasons (2020/21 on) are reported, never used to choose.

Pooled validation, by boost:

| boost | RPS | O/U 2.5 log-loss |
|---|---|---|
| 0.00 | 0.1951 | 0.6740 |
| 0.04 | 0.1952 | 0.6740 |
| 0.08 | 0.1952 | 0.6739 |
| 0.12 | 0.1953 | 0.6739 |
| 0.16 | 0.1953 | 0.6739 |
| 0.20 | 0.1955 | 0.6739 |
| 0.25 | 0.1956 | 0.6739 |
| 0.30 | 0.1958 | 0.6740 |

Pooled boost: **0.00**

| league | own optimum | chosen | val RPS b=0 | val RPS chosen | test RPS b=0 | test RPS chosen | test 1X2 log-loss b=0 | chosen | test O/U2.5 ll b=0 | chosen | test draw % b=0 | chosen | Bet365 | actual |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| eredivisie | 0.08 | 0.00 | 0.1922 | 0.1922 | 0.1952 | 0.1952 | 0.9662 | 0.9662 | 0.6686 | 0.6686 | 21.4% | 21.4% | 22.5% | 24.6% |
| premier_league | 0.00 | 0.00 | 0.1912 | 0.1912 | 0.2046 | 0.2046 | 0.9891 | 0.9891 | 0.6818 | 0.6818 | 22.2% | 22.2% | 23.8% | 23.8% |
| la_liga | 0.08 | 0.00 | 0.1969 | 0.1969 | 0.1973 | 0.1973 | 0.9843 | 0.9843 | 0.6761 | 0.6761 | 25.8% | 25.8% | 26.1% | 26.5% |
| bundesliga | 0.00 | 0.00 | 0.2048 | 0.2048 | 0.2033 | 0.2033 | 0.9954 | 0.9954 | 0.6565 | 0.6565 | 23.5% | 23.5% | 23.2% | 25.1% |
| serie_a | 0.00 | 0.00 | 0.1905 | 0.1905 | 0.1939 | 0.1939 | 0.9755 | 0.9755 | 0.6881 | 0.6881 | 24.3% | 24.3% | 25.2% | 26.4% |
| ligue_1 | 0.00 | 0.00 | 0.2015 | 0.2015 | 0.2078 | 0.2078 | 1.0035 | 1.0035 | 0.6849 | 0.6849 | 23.6% | 23.6% | 25.0% | 24.5% |
| primeira_liga | 0.04 | 0.00 | 0.1896 | 0.1896 | 0.1842 | 0.1842 | 0.9337 | 0.9337 | 0.6810 | 0.6810 | 21.9% | 21.9% | 24.9% | 24.7% |

All leagues, test (n=15247): RPS 0.1982 -> 0.1982; 1X2 log-loss 0.9790 -> 0.9790; O/U 2.5 log-loss 0.6773 -> 0.6773; draw % 23.3% -> 23.3% (Bet365 24.5%, actual 25.1%).

Draw calibration on test (every match's draw probability):

| band | n (b=0 / chosen) | said (b=0) | happened | said (chosen) | happened |
|---|---|---|---|---|---|
| 0%-20% | 3044 / 3044 | 15.7% | 16.5% | 15.7% | 16.5% |
| 20%-25% | 5894 / 5894 | 23.0% | 25.3% | 23.0% | 25.3% |
| 25%-30% | 5694 / 5694 | 26.8% | 28.9% | 26.8% | 28.9% |
| 30%-100% | 615 / 615 | 31.5% | 30.9% | 31.5% | 30.9% |
