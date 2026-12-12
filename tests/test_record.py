"""Track record maths, the bundled backtest, the card cache and kick-off times."""
import json
import random
from datetime import date, timedelta

import pytest

from fm.lite import data, engine, predict, record
from fm.lite.predict import PICK_MARKETS, choose_pick


def _row(**kw):
    base = {"league": "eredivisie", "season": "2025/26", "date": "2026-01-10", "home": "Ajax", "away": "PSV",
            "pH": 0.5, "pD": 0.28, "pA": 0.22, "pO25": 0.55, "pick_key": "O1.5", "pick_p": 0.78,
            "oH": 2.0, "oD": 3.5, "oA": 4.0, "oO": 1.8, "oU": 2.0,
            "fthg": 2, "ftag": 0, "hthg": 1, "htag": 0}
    base.update(kw)
    return record._row(base, "test")


def test_rps_and_devig():
    assert record.rps(1, 0, 0, "H") == 0
    assert record.rps(0.5, 0.3, 0.2, "A") == pytest.approx(0.5 * (0.5 ** 2 + 0.8 ** 2))
    assert record.devig(2, 4, 4) == pytest.approx([0.5, 0.25, 0.25])


def test_value_bets_use_the_app_rule():
    r = _row(pH=0.6, oH=2.0, pD=0.2, pA=0.2, pO25=0.5, oO=1.9, oU=1.9)   # only the home price has >= 5% edge
    bets = record.value_bets(r)
    assert [(k, won) for k, _, _, won in bets] == [("H", True)]
    assert bets[0][2] == pytest.approx(0.2)


def test_summary_counts_and_profit():
    rows = [_row(), _row(fthg=0, ftag=1, hthg=0, htag=0, date="2026-01-11")]
    s = record.summarize(rows)
    assert s["vs_book"]["n"] == 2
    # edges: H 0.5 @ 2.0 = 0%, D 0.28 @ 3.5 = -2%, A 0.22 @ 4.0 = -12%, O2.5 0.55 @ 1.8 = -1%, U2.5 -10%
    assert s["bets"]["n"] == 0
    assert s["picks"]["n"] == 2 and s["picks"]["hits"] == 1        # over 1.5: 2-0 yes, 0-1 no
    rows = [_row(pH=0.6, pA=0.12), _row(pH=0.6, pA=0.12, fthg=0, ftag=0, hthg=0, htag=0)]   # H edge +20%
    s = record.summarize(rows)
    assert s["bets"]["n"] == 2 and s["bets"]["profit"] == pytest.approx(1.0 - 1.0)


def test_select_by_league_season_and_days():
    rows = [_row(), _row(league="serie_a", season="2024/25", date="2025-01-01")]
    assert len(record.select(rows, "serie_a")) == 1
    assert len(record.select(rows, "all", "2024/25")) == 1
    assert len(record.select(rows, None, "30d", today=date(2026, 1, 20))) == 1


def test_bundled_backtest_is_complete_and_uses_the_app_pick_rule():
    rows = record.load_backtest()
    assert len(rows) > 10000
    assert {r["league"] for r in rows} == set(data.LEAGUES)
    assert min(r["season"] for r in rows) == "2020/21"          # test seasons only: never tuned on
    for r in rows[::97]:
        assert r["pick_key"] in PICK_MARKETS and 0 < r["pick_p"] <= predict.PICK_CAP
        assert abs(r["pH"] + r["pD"] + r["pA"] - 1) < 2e-3
        assert r["hit"] is not None


def test_live_log_round_trip(tmp_path):
    log = {"a": {"league": "eredivisie", "date": "2026-01-10", "home": "Ajax", "away": "PSV", "pick_key": "O1.5",
                 "pick": "Over 1.5 goals", "p": 0.78, "odds": None, "hit": True, "score": "2-0 (HT 1-0)"}}
    (tmp_path / "pick_log.json").write_text(json.dumps(log))
    rows = record.load_live(tmp_path)
    assert rows[0]["hit"] is True and rows[0]["pick_p"] == 0.78   # entries from before 0.3.0 still count
    assert record.summarize(rows)["picks"]["n"] == 1


def test_uk_kickoff_times_follow_summer_time():
    assert data.uk_to_utc(date(2026, 12, 13), "13:30").hour == 13          # GMT = UTC
    assert data.uk_to_utc(date(2026, 8, 15), "15:00").hour == 14           # BST = UTC+1
    assert data.uk_to_utc(date(2026, 8, 15), "") is None


def _synthetic_league(today):
    rng = random.Random(1)
    teams = [f"T{i}" for i in range(8)]
    hist, d = [], today - timedelta(days=300)
    while d < today - timedelta(days=1):
        rng.shuffle(teams)
        for h, a in zip(teams[::2], teams[1::2]):
            g1, g2, h1, h2 = rng.randint(0, 3), rng.randint(0, 2), 0, 0
            hist.append(engine.Match(date=d, home=h, away=a, fthg=g1, ftag=g2, hthg=min(g1, 1), htag=min(g2, 1),
                                     season="2026/27"))
        d += timedelta(days=7)
    fx = [engine.Match(date=today + timedelta(days=1), home="T0", away="T1")]
    fx[0].odds = {"o_h": 2.1, "o_d": 3.4, "o_a": 3.6, "time": "15:00"}
    return hist, fx


def test_cards_are_cached_until_the_data_changes(monkeypatch, tmp_path):
    today = date(2026, 12, 11)
    hist, fx = _synthetic_league(today)
    monkeypatch.setattr(data, "load_history", lambda *a, **k: list(hist))
    monkeypatch.setattr(data, "load_fixtures", lambda *a, **k: list(fx))
    fits = []
    real_fit = engine.fit
    monkeypatch.setattr(engine, "fit", lambda *a, **k: fits.append(1) or real_fit(*a, **k))
    from datetime import datetime, timezone
    noon = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)   # fixed clock: the fixture is tomorrow 15:00
    c1, _ = predict.build_cards("eredivisie", today, cache=tmp_path, now=noon)
    c2, _ = predict.build_cards("eredivisie", today, cache=tmp_path, now=noon)
    assert len(fits) == 1 and c1 == c2
    assert predict.cached_cards("eredivisie", tmp_path)[0] == c1
    hist.append(engine.Match(date=today - timedelta(days=1), home="T2", away="T3", fthg=1, ftag=1, hthg=0, htag=0))
    c3, _ = predict.build_cards("eredivisie", today, cache=tmp_path, now=noon)
    assert len(fits) == 2                                    # a new result means a new fit
    entry = next(iter(predict.load_log(tmp_path).values()))   # the log keeps the latest pre-match view
    assert entry["pH"] == pytest.approx(c3[0].p_home, abs=1e-4) and entry["oH"] == 2.1


def test_disagreements_are_counted_and_scored():
    # model 0.5/0.28/0.22 vs Bet365 2.0/3.5/4.0 -> gap small; push the model 15 points to the away side
    rows = [_row(), _row(pH=0.35, pA=0.37)]
    d = record.summarize(rows)["disagree"]
    assert d["n"] == 1 and d["share"] == 0.5
    assert d["model_closer"] == 0.0            # 2-0 home win: the bookmaker's 50%+ home is closer
    assert record.book_probs(2.0, None, 4.0) is None
    gap, k = record.biggest_gap([0.35, 0.28, 0.37], record.devig(2.0, 3.5, 4.0))
    assert k == "H" and gap < -record.GAP_FLAG     # home: 35% vs 48.3% is the larger of the two gaps


def test_version_matches_the_app_build():
    import tomllib
    from pathlib import Path
    from fm.lite.version import VERSION
    toml = tomllib.loads((Path(__file__).parents[1] / "app" / "pyproject.toml").read_text())
    assert toml["project"]["version"] == VERSION


def test_log_saves_version_and_stops_at_kick_off(monkeypatch, tmp_path):
    from datetime import datetime, timezone
    from fm.lite.version import VERSION
    today = date(2026, 12, 12)                       # fixture: 2026-12-13 15:00 UK = 15:00 UTC
    hist, fx = _synthetic_league(today)
    monkeypatch.setattr(data, "load_history", lambda *a, **k: list(hist))
    monkeypatch.setattr(data, "load_fixtures", lambda *a, **k: list(fx))
    before = datetime(2026, 12, 13, 14, 59, tzinfo=timezone.utc)
    predict.build_cards("eredivisie", today, cache=tmp_path, now=before)
    e = next(iter(predict.load_log(tmp_path).values()))
    assert e["v"] == VERSION and e["saved"] == "2026-12-13T14:59Z"
    fx[0].odds = {**fx[0].odds, "o_h": 1.5}          # new prices after kick-off must not overwrite it
    predict.build_cards("eredivisie", today, cache=tmp_path,
                        now=datetime(2026, 12, 13, 15, 1, tzinfo=timezone.utc))
    assert next(iter(predict.load_log(tmp_path).values()))["oH"] == 2.1
    rows = record.load_live(tmp_path)
    assert rows[0]["v"] == VERSION and record.versions(rows) == [VERSION]
    assert record.select(rows, version="old") == [] and len(record.select(rows, version=VERSION)) == 1


def test_app_call_uses_the_real_clock_not_midnight(monkeypatch, tmp_path):
    """The app calls build_cards(league, today) without `now`. Kick-off must be judged by the real time:
    in 0.5.0/0.6.0 it was midnight of `today`, so matches already under way were still saved."""
    from datetime import datetime, timezone
    hist, fx = _synthetic_league(date(2026, 12, 12))            # fixture: 2026-12-13 15:00 UK = 15:00 UTC
    monkeypatch.setattr(data, "load_history", lambda *a, **k: list(hist))
    monkeypatch.setattr(data, "load_fixtures", lambda *a, **k: list(fx))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 13, 16, 0, tzinfo=timezone.utc)   # an hour after kick-off
    monkeypatch.setattr(predict, "datetime", Clock)
    predict.build_cards("eredivisie", date(2026, 12, 13), cache=tmp_path)
    assert predict.load_log(tmp_path) == {}


def test_shared_live_log_is_read_and_kept_offline(monkeypatch, tmp_path):
    log = {"k": {"league": "eredivisie", "date": "2026-12-13", "time": "15:00", "home": "Ajax", "away": "PSV",
                 "v": "0.6.1", "pick_key": "O1.5", "p": 0.78, "hit": True, "pH": 0.5, "pD": 0.25, "pA": 0.25,
                 "fthg": 2, "ftag": 1, "hthg": 1, "htag": 0, "src": "football-data.org"}}
    calls = []

    def fake_download(url):
        calls.append(url)
        return json.dumps(log).encode()
    monkeypatch.setattr(data, "_download", fake_download)
    assert record.load_shared_live(tmp_path) == []                 # nothing downloaded yet
    record.fetch_shared_live(tmp_path)
    assert calls == [record.LIVE_URL]
    rows = record.load_shared_live(tmp_path)
    assert len(rows) == 1 and rows[0]["hit"] is True and rows[0]["provisional"] and rows[0]["v"] == "0.6.1"

    def offline(url):
        raise OSError("no network")
    monkeypatch.setattr(data, "_download", offline)
    record.fetch_shared_live(tmp_path)                             # offline: the last copy stays
    assert len(record.load_shared_live(tmp_path)) == 1


def test_the_app_does_not_keep_its_own_log(monkeypatch, tmp_path):
    from datetime import datetime, timezone
    hist, fx = _synthetic_league(date(2026, 12, 12))
    monkeypatch.setattr(data, "load_history", lambda *a, **k: list(hist))
    monkeypatch.setattr(data, "load_fixtures", lambda *a, **k: list(fx))
    predict.build_cards("eredivisie", date(2026, 12, 12), cache=tmp_path, log=False,
                        now=datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc))
    assert predict.load_log(tmp_path) == {}
