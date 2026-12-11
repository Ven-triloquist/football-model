# Rating stretch

Rules, fixed before running, validation seasons 2016/17-2019/20 only: (1) mode with the lowest pooled validation RPS; within 0.0005, the lower validation O/U 2.5 log-loss. (2) within that mode one pooled stretch, unless a league's own optimum beats it on validation by more than 0.0005 RPS. Test seasons (2020/21 on) are reported, never used to choose.

Pooled validation optimum per mode:

* all: stretch 1.2, RPS 0.1952, O/U 2.5 log-loss 0.6753 (no stretch: 0.1959, 0.6743)
* supremacy: stretch 1.2, RPS 0.1951, O/U 2.5 log-loss 0.6740 (no stretch: 0.1959, 0.6743)

Chosen mode: **supremacy**, pooled stretch **1.2**

| league | own optimum | chosen | val RPS s=1 | val RPS chosen | test RPS s=1 | test RPS chosen | test O/U2.5 ll s=1 | chosen | test draw % s=1 | chosen | actual |
|---|---|---|---|---|---|---|---|---|---|---|---|
| eredivisie | 1.05 | 1.2 | 0.1918 | 0.1922 | 0.1945 | 0.1952 | 0.6677 | 0.6686 | 22.6% | 21.4% | 24.6% |
| premier_league | 1.3 | 1.2 | 0.1926 | 0.1912 | 0.2046 | 0.2046 | 0.6808 | 0.6818 | 23.1% | 22.2% | 23.8% |
| la_liga | 1.1 | 1.2 | 0.1969 | 0.1969 | 0.1982 | 0.1973 | 0.6767 | 0.6761 | 26.7% | 25.8% | 26.5% |
| bundesliga | 1.3 | 1.2 | 0.2057 | 0.2048 | 0.2039 | 0.2033 | 0.6559 | 0.6565 | 24.3% | 23.5% | 25.1% |
| serie_a | 1.4 | 1.2 | 0.1923 | 0.1905 | 0.1957 | 0.1939 | 0.6873 | 0.6881 | 25.3% | 24.3% | 26.4% |
| ligue_1 | 1.25 | 1.2 | 0.2021 | 0.2015 | 0.2090 | 0.2078 | 0.6849 | 0.6849 | 24.4% | 23.6% | 24.5% |
| primeira_liga | 1.2 | 1.2 | 0.1903 | 0.1896 | 0.1864 | 0.1842 | 0.6819 | 0.6810 | 22.9% | 21.9% | 24.7% |

All leagues, test: RPS 0.1991 at s=1 -> 0.1982 chosen (n=15247); O/U 2.5 log-loss 0.6771 -> 0.6773.

Calibration on test, every home/draw/away probability:

| band | n (s=1 / chosen) | said (s=1) | happened | said (chosen) | happened |
|---|---|---|---|---|---|
| 0%-10% | 827 / 1597 | 7.6% | 6.5% | 6.9% | 7.0% |
| 10%-20% | 5464 / 6669 | 16.1% | 13.2% | 15.8% | 15.1% |
| 20%-30% | 18680 / 17345 | 25.2% | 25.1% | 25.0% | 26.0% |
| 30%-40% | 8084 / 7067 | 34.7% | 33.4% | 34.7% | 33.8% |
| 40%-50% | 5930 / 5294 | 44.8% | 45.3% | 44.8% | 43.8% |
| 50%-60% | 3598 / 3580 | 54.5% | 57.4% | 54.6% | 53.0% |
| 60%-70% | 1976 / 2277 | 64.3% | 70.5% | 64.6% | 66.9% |
| 70%-100% | 1182 / 1912 | 76.3% | 80.4% | 78.0% | 77.8% |
