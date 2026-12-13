"""Pre-registered tests (written before running). Pass: held-out improvement >= 2 SE and better in >= 4 of 6 seasons."""
import math, sys
from collections import defaultdict, deque
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
from fm.lite import record

rows = [r for r in record.load_backtest() if r["fthg"] is not None and r["pH"] is not None]
rows.sort(key=lambda r: (r["date"], r["league"], r["home"]))
for r in rows:
    r["y"] = (r["fthg"] + r["ftag"]) > 2.5
    r["res"] = "H" if r["fthg"] > r["ftag"] else "D" if r["fthg"] == r["ftag"] else "A"
SEASONS = sorted({r["season"] for r in rows}); TEST = SEASONS[1:]
lg = lambda p: math.log(p / (1 - p)); sg = lambda z: 1 / (1 + math.exp(-z))
clip = lambda p: min(max(p, 1e-4), 1 - 1e-4)

def verdict(name, base, new, seasons_of):
    """base/new: per-match losses (lower better), aligned; seasons_of: season per match."""
    n = len(base); d = [b - c for b, c in zip(base, new)]; md = sum(d) / n
    se = math.sqrt(sum((x - md) ** 2 for x in d) / (n - 1) / n)
    per = {}
    for s, x in zip(seasons_of, d): per.setdefault(s, []).append(x)
    wins = sum(sum(v) > 0 for v in per.values())
    ok = md >= 2 * se and wins >= 4
    print(f"{name}: improvement {md:+.5f} ± {se:.5f} (z {md / se:+.1f}), better in {wins}/{len(per)} seasons -> {'PASS' if ok else 'FAIL'}")
    print("    per season: " + ", ".join(f"{s} {sum(v) / len(v):+.5f}" for s, v in sorted(per.items())))

brier = lambda p, y: (p - y) ** 2
def rps(p, res):
    c1, c2 = (res == "H"), (res in "HD")
    return ((p[0] - c1) ** 2 + (p[0] + p[1] - c2) ** 2) / 2

# ---------- A. goals ----------
ou = [r for r in rows if r["pO25"] is not None]
def fit_ab(train):
    a, b = 0.0, 1.0
    for _ in range(25):
        ga = gb = haa = hab = hbb = 0.0
        for r in train:
            x = lg(clip(r["pO25"])); q = sg(a + b * x); e = r["y"] - q; w = q * (1 - q)
            ga += e; gb += e * x; haa += w; hab += w * x; hbb += w * x * x
        det = haa * hbb - hab * hab
        a += (hbb * ga - hab * gb) / det; b += (haa * gb - hab * ga) / det
    return a, b
# A1: previous season only
base, new, ss = [], [], []
for s in TEST:
    prev = SEASONS[SEASONS.index(s) - 1]
    a, b = fit_ab([r for r in ou if r["season"] == prev])
    for r in ou:
        if r["season"] == s:
            base.append(brier(r["pO25"], r["y"])); new.append(brier(sg(a + b * lg(clip(r["pO25"]))), r["y"])); ss.append(s)
verdict("A1 goals, previous season only", base, new, ss)
# A2: per league rolling intercept shift from the league's last 150 matches (strictly earlier dates)
WIN = 150
hist = defaultdict(deque); base, new, ss = [], [], []
by_date = defaultdict(list)
for r in ou: by_date[(r["date"], r["league"])].append(r)
for key in sorted(by_date):
    league = key[1]; h = hist[league]
    shift = 0.0
    if len(h) >= 50:   # logit shift that makes the window's mean prediction equal its over rate (one Newton-free solve)
        lo, hi = -2.0, 2.0
        rate = sum(y for _, y in h) / len(h)
        for _ in range(40):
            mid = (lo + hi) / 2
            m = sum(sg(lg(clip(p)) + mid) for p, _ in h) / len(h)
            lo, hi = (mid, hi) if m < rate else (lo, mid)
        shift = (lo + hi) / 2
    for r in by_date[key]:
        if r["season"] in TEST:
            base.append(brier(r["pO25"], r["y"])); new.append(brier(sg(lg(clip(r["pO25"])) + shift), r["y"])); ss.append(r["season"])
    for r in by_date[key]:
        h.append((r["pO25"], r["y"]))
        if len(h) > WIN: h.popleft()
verdict(f"A2 goals, per league last {WIN} matches", base, new, ss)

# ---------- B. teams ----------
def xpts(r, side):   # expected and actual points for one side
    e = 3 * r["pH"] + r["pD"] if side == "home" else 3 * r["pA"] + r["pD"]
    a = {"H": 3, "D": 1, "A": 0}[r["res"]] if side == "home" else {"H": 0, "D": 1, "A": 3}[r["res"]]
    return a - e
team_season = defaultdict(list)
for r in rows:
    team_season[(r["league"], r["season"], r["home"])].append(xpts(r, "home"))
    team_season[(r["league"], r["season"], r["away"])].append(xpts(r, "away"))
resid = {k: sum(v) / len(v) for k, v in team_season.items() if len(v) >= 15}
pairs = []
for (lgue, s, t), v in resid.items():
    i = SEASONS.index(s)
    if i + 1 < len(SEASONS):
        nxt = resid.get((lgue, SEASONS[i + 1], t))
        if nxt is not None: pairs.append((v, nxt))
n = len(pairs); mx = sum(a for a, _ in pairs) / n; my = sum(b for _, b in pairs) / n
cov = sum((a - mx) * (b - my) for a, b in pairs); vx = sum((a - mx) ** 2 for a, _ in pairs); vy = sum((b - my) ** 2 for _, b in pairs)
rho = cov / math.sqrt(vx * vy); se_r = (1 - rho * rho) / math.sqrt(n - 2)
print(f"B1 team error carries over to next season: r = {rho:+.3f} ± {se_r:.3f} over {n} team-seasons "
      f"(spread of team errors: {math.sqrt(vx / n):.2f} points per match)")
# Same for Bet365 as a sanity check of what is learnable
def book(r):
    i = [1 / r["oH"], 1 / r["oD"], 1 / r["oA"]]; t = sum(i); return [x / t for x in i]

def adjust(p, theta):
    w = [p[0] * math.exp(theta), p[1], p[2] * math.exp(-theta)]; t = sum(w); return [x / t for x in w]
def fit_c(samples):   # samples: (p, diff, res); find c minimising RPS by golden search on [-1, 1]
    f = lambda c: sum(rps(adjust(p, c * d), res) for p, d, res in samples)
    lo, hi = -1.0, 1.0
    for _ in range(40):
        m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        lo, hi = (lo, m2) if f(m1) < f(m2) else (m1, hi)
    return (lo + hi) / 2
# B2: previous season residuals
samples = defaultdict(list)
for r in rows:
    i = SEASONS.index(r["season"])
    if i == 0: continue
    prev = SEASONS[i - 1]
    rh = resid.get((r["league"], prev, r["home"]), 0.0); ra = resid.get((r["league"], prev, r["away"]), 0.0)
    samples[r["season"]].append(([r["pH"], r["pD"], r["pA"]], rh - ra, r["res"]))
base, new, ss = [], [], []
for s in TEST:
    if SEASONS.index(s) < 2: continue   # need one earlier season with residual samples to fit c
    c = fit_c([x for t in SEASONS[1:SEASONS.index(s)] for x in samples[t]])
    for p, d, res in samples[s]:
        base.append(rps(p, res)); new.append(rps(adjust(p, c * d), res)); ss.append(s)
print(f"    (B2 uses c fitted on earlier seasons; last c = {c:+.3f})")
verdict("B2 teams, previous-season error", base, new, ss)
# B3: rolling last 10 matches per team (strictly earlier dates)
form = defaultdict(lambda: deque(maxlen=10)); samples = defaultdict(list)
by_date = defaultdict(list)
for r in rows: by_date[r["date"]].append(r)
for dte in sorted(by_date):
    for r in by_date[dte]:
        fh, fa = form[(r["league"], r["home"])], form[(r["league"], r["away"])]
        d = (sum(fh) / len(fh) if len(fh) >= 5 else 0.0) - (sum(fa) / len(fa) if len(fa) >= 5 else 0.0)
        samples[r["season"]].append(([r["pH"], r["pD"], r["pA"]], d, r["res"]))
    for r in by_date[dte]:
        form[(r["league"], r["home"])].append(xpts(r, "home")); form[(r["league"], r["away"])].append(xpts(r, "away"))
base, new, ss = [], [], []
for s in TEST:
    c = fit_c([x for t in SEASONS[:SEASONS.index(s)] for x in samples[t]])
    for p, d, res in samples[s]:
        base.append(rps(p, res)); new.append(rps(adjust(p, c * d), res)); ss.append(s)
print(f"    (B3 last c = {c:+.3f})")
verdict("B3 teams, last 10 matches", base, new, ss)
# reference: how far is Bet365 ahead on the same tested matches
tb = [rps([r["pH"], r["pD"], r["pA"]], r["res"]) for r in rows if r["season"] in TEST and r["oH"]]
tk = [rps(book(r), r["res"]) for r in rows if r["season"] in TEST and r["oH"]]
print(f"reference: RPS model {sum(tb) / len(tb):.4f} vs Bet365 {sum(tk) / len(tk):.4f} on the tested seasons (gap {sum(tb) / len(tb) - sum(tk) / len(tk):.4f})")
