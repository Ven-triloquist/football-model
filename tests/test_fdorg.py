"""football-data.org results: pairing names across the two sites, provisional settling, the scheduled run."""
import json
from datetime import date, datetime, timezone

from fm.lite import fdorg, predict, scheduled


def _entry(home, away, d="2026-12-12", time="15:00", league="premier_league", pick="O1.5"):
    return {"league": league, "date": d, "time": time, "home": home, "away": away, "pick_key": pick,
            "p": 0.78, "hit": None, "score": None, "pH": 0.5, "pD": 0.25, "pA": 0.25}


def _api(home, away, utc="2026-12-12T15:00:00Z", ft=(2, 1), ht=(1, 0)):
    return {"utc": utc, "home": home, "away": away, "fthg": ft[0], "ftag": ft[1], "hthg": ht[0], "htag": ht[1]}


SATURDAY = [   # same kick-off time for all, as on a Premier League Saturday
    _api(["Nottingham", "Nottingham Forest FC", "NOT"], ["Wolverhampton", "Wolverhampton Wanderers FC", "WOL"]),
    _api(["Man United", "Manchester United FC", "MUN"], ["Man City", "Manchester City FC", "MCI"], ft=(0, 0), ht=(0, 0)),
    _api(["Brighton Hove", "Brighton & Hove Albion FC", "BHA"], ["Sunderland", "Sunderland AFC", "SUN"]),
]


def test_names_pair_across_the_two_sites():
    assert fdorg.pair(_entry("Nott'm Forest", "Wolves"), SATURDAY) is SATURDAY[0]
    assert fdorg.pair(_entry("Man United", "Man City"), SATURDAY) is SATURDAY[1]
    assert fdorg.pair(_entry("Brighton", "Sunderland"), SATURDAY) is SATURDAY[2]
    assert fdorg.pair(_entry("Arsenal", "Chelsea"), SATURDAY) is None          # not in the list: no guess
    serie_a = [_api(["Inter", "FC Internazionale Milano", "INT"], ["Lecce", "US Lecce", "LEC"])]
    assert fdorg.pair(_entry("Milan", "Como", league="serie_a"), serie_a) is None   # Milan's match missing
    bl = [_api(["Frankfurt", "Eintracht Frankfurt", "SGE"], ["M'gladbach", "Borussia Mönchengladbach", "BMG"],
               utc="2026-12-12T14:30:00Z"),
          _api(["Leverkusen", "Bayer 04 Leverkusen", "B04"], ["Bayern", "FC Bayern München", "FCB"],
               utc="2026-12-12T14:30:00Z")]
    assert fdorg.pair(_entry("Ein Frankfurt", "M'gladbach", time="14:30", league="bundesliga"), bl) is bl[0]
    assert fdorg.pair(_entry("Leverkusen", "Bayern Munich", time="14:30", league="bundesliga"), bl) is bl[1]


def test_without_a_key_nothing_is_fetched(monkeypatch):
    monkeypatch.delenv("FOOTBALL_DATA_ORG_KEY", raising=False)
    assert fdorg.settle({"a": _entry("Man United", "Man City")}, date(2026, 12, 13), fetch=None) == {}


def test_early_results_settle_then_football_data_co_uk_has_the_final_word(tmp_path):
    log = {"a": _entry("Man United", "Man City", pick="U2.5"), "b": _entry("Arsenal", "Chelsea")}
    calls = []

    def fetch(league, since, until, key):
        calls.append((league, since, until))
        return SATURDAY
    counts = fdorg.settle(log, date(2026, 12, 13), key="k", fetch=fetch)
    assert counts == {"premier_league": 1} and calls == [("premier_league", date(2026, 12, 12), date(2026, 12, 13))]
    assert log["a"]["hit"] is True and log["a"]["score"] == "0-0 (HT 0-0)" and log["a"]["src"] == "football-data.org"
    assert log["b"]["hit"] is None

    # football-data.co.uk later says 1-0: it overrides the provisional result
    from fm.lite import engine
    hist = [engine.Match(date=date(2026, 12, 12), home="Man United", away="Man City", fthg=1, ftag=0, hthg=1, htag=0)]
    (tmp_path / "pick_log.json").write_text(json.dumps(log))
    out = predict.log_and_settle([], hist, tmp_path, date(2026, 12, 14))
    assert out["a"]["score"] == "1-0 (HT 1-0)" and out["a"]["src"] == "football-data.co.uk" and out["a"]["hit"] is True


def test_one_failing_league_does_not_stop_the_others():
    log = {"a": _entry("Man United", "Man City"), "b": _entry("Ajax", "PSV", league="eredivisie")}

    def fetch(league, *a):
        if league == "eredivisie":
            raise OSError("429 too many requests")
        return SATURDAY
    counts = fdorg.settle(log, date(2026, 12, 13), key="k", fetch=fetch)
    assert counts["premier_league"] == 1 and counts["eredivisie"].startswith("error")


def test_scheduled_run_writes_the_log_and_a_summary(monkeypatch, tmp_path):
    from tests.test_record import _synthetic_league
    from fm.lite import data
    hist, fx = _synthetic_league(date(2026, 12, 12))      # fixture 2026-12-13 15:00 UTC
    monkeypatch.setattr(data, "prefetch", lambda *a, **k: {})
    monkeypatch.setattr(data, "LEAGUES", {"eredivisie": ("N1", "Eredivisie")})
    monkeypatch.setattr(data, "load_history", lambda *a, **k: list(hist))
    monkeypatch.setattr(data, "load_fixtures", lambda *a, **k: list(fx))
    monkeypatch.delenv("FOOTBALL_DATA_ORG_KEY", raising=False)
    cache, live = tmp_path / "cache", tmp_path / "live"
    cache.mkdir()
    out = scheduled.run(live / "pick_log.json", live / "LIVE.md", cache,
                        now=datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc))
    assert out == {"cards": {"eredivisie": 1}, "football-data.org": "no key", "scores": 0, "scores by league": {},
                   "entries": 1, "open": 1}
    assert len(json.loads((live / "pick_log.json").read_text())) == 1
    page = (live / "LIVE.md").read_text()
    assert "06:00 Suriname" in page and "T0 v T1" in page


def test_scores_for_the_cards_with_one_request_per_league(monkeypatch, tmp_path):
    from tests.test_record import _synthetic_league
    from fm.lite import data
    hist, fx = _synthetic_league(date(2026, 12, 12))      # fixture 2026-12-13 15:00 UTC
    monkeypatch.setattr(data, "prefetch", lambda *a, **k: {})
    monkeypatch.setattr(data, "LEAGUES", {"eredivisie": ("N1", "Eredivisie")})
    monkeypatch.setattr(data, "load_history", lambda *a, **k: list(hist))
    monkeypatch.setattr(data, "load_fixtures", lambda *a, **k: list(fx))
    cache, live = tmp_path / "cache", tmp_path / "live"
    cache.mkdir()
    monkeypatch.delenv("FOOTBALL_DATA_ORG_KEY", raising=False)
    scheduled.run(live / "pick_log.json", None, cache, now=datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc))
    monkeypatch.setenv("FOOTBALL_DATA_ORG_KEY", "k")
    calls = []

    def fetch(league, since, until, key):
        calls.append(league)
        return [_api(["T0"], ["T1"], utc="2026-12-13T15:00:00Z", ft=(3, 1), ht=(2, 0))]
    out = scheduled.run(live / "pick_log.json", None, cache, now=datetime(2026, 12, 13, 17, 30, tzinfo=timezone.utc),
                        scores_file=live / "scores.json", fetch=fetch)
    assert calls == ["eredivisie"]                       # settling and scores share one request
    assert out["football-data.org"] == {"eredivisie": 1} and out["scores"] == 1
    assert out["scores by league"] == {"eredivisie": "1 kicked off, 1 finished there, 1 paired"}
    sc = json.loads((live / "scores.json").read_text())["scores"]
    assert sc == [{"league": "eredivisie", "date": "2026-12-13", "home": "T0", "away": "T1", "fthg": 3, "ftag": 1,
                   "hthg": 2, "htag": 0, "src": "football-data.org"}]


def test_no_scores_without_a_key(monkeypatch):
    monkeypatch.delenv("FOOTBALL_DATA_ORG_KEY", raising=False)
    assert fdorg.scores([object()], datetime(2026, 12, 13, tzinfo=timezone.utc), fetch=None) == []


def test_the_saved_schedule_matches_the_workflow(monkeypatch):
    import re
    from pathlib import Path
    wf = (Path(__file__).resolve().parents[1] / ".github/workflows/live-log.yml").read_text()
    assert "schedule:" not in wf and "workflow_dispatch:" in wf   # started from outside (cron-job.org)
    listed = re.findall(r"#\s+\d\. (\d\d:\d\d) UTC \((\d\d:\d\d) Suriname\)", wf)
    assert [utc for utc, _ in listed] == scheduled.SLOTS
    for utc, sr in listed:   # Suriname is UTC-3
        h, m = map(int, utc.split(":"))
        assert sr == f"{(h - 3) % 24:02d}:{m:02d}"
    monkeypatch.setenv("LIVE_LOG_RUNS_PER_DAY", "3")
    assert scheduled.schedule(scheduled.runs_per_day()) == {"runs_per_day": 3, "slots_utc": ["10:37", "13:37", "17:37"]}
    monkeypatch.setenv("LIVE_LOG_RUNS_PER_DAY", "nonsense")
    assert scheduled.runs_per_day() == 5


def test_a_late_match_gets_its_score_after_the_utc_date_turns(monkeypatch, tmp_path):
    """Friday 19:30 UK ends after the UTC date has turned on the next run; its score must still be saved."""
    from tests.test_record import _synthetic_league
    from fm.lite import data
    hist, fx = _synthetic_league(date(2026, 12, 12))      # fixture 2026-12-13 15:00 UTC
    monkeypatch.setattr(data, "prefetch", lambda *a, **k: {})
    monkeypatch.setattr(data, "LEAGUES", {"eredivisie": ("N1", "Eredivisie")})
    monkeypatch.setattr(data, "load_history", lambda *a, **k: list(hist))
    monkeypatch.setattr(data, "load_fixtures", lambda league, today, **k: [f for f in fx if f.date >= today])
    monkeypatch.setenv("FOOTBALL_DATA_ORG_KEY", "k")
    cache, live = tmp_path / "cache", tmp_path / "live"
    cache.mkdir()

    def fetch(league, since, until, key):
        return [_api(["T0"], ["T1"], utc="2026-12-13T15:00:00Z", ft=(1, 2), ht=(0, 1))]
    out = scheduled.run(live / "pick_log.json", None, cache, now=datetime(2026, 12, 14, 2, 41, tzinfo=timezone.utc),
                        scores_file=live / "scores.json", fetch=fetch)
    assert out["scores"] == 1
    assert json.loads((live / "scores.json").read_text())["scores"][0]["date"] == "2026-12-13"


def test_a_match_without_a_half_time_score_shows_its_score_but_is_not_settled():
    log = {"a": _entry("Man United", "Man City")}
    m = _api(["Man United"], ["Man City"], ft=(2, 2))
    m["hthg"] = m["htag"] = None
    assert fdorg.settle(log, date(2026, 12, 13), key="k", fetch=lambda *a: [m]) == {"premier_league": 0}
    assert log["a"]["hit"] is None


def test_a_match_not_finished_there_says_its_status():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from fm.lite import fdorg
    card = SimpleNamespace(league="bundesliga", date="2026-12-11", time="19:30", home="Hamburg", away="Schalke 04")
    rows = [{"utc": "2026-12-11T19:30:00Z", "status": "IN_PLAY", "home": ["HSV", "Hamburger SV"],
             "away": ["Schalke", "FC Schalke 04"], "fthg": 1, "ftag": 0, "hthg": 1, "htag": 0}]
    stats = {}
    out = fdorg.scores([card], datetime(2026, 12, 12, 3, 51, tzinfo=timezone.utc), key="k",
                       fetch=lambda *a: rows, stats=stats)
    assert out == []   # a score in play is not a final score
    assert stats == {"bundesliga": "1 kicked off, 0 finished there, 0 paired; Hamburg v Schalke 04: IN_PLAY"}


def test_pick_types_compare_each_type_with_its_own_claim():
    from fm.lite import record
    def rows(key, n, hits, p):
        return [{"pick_key": key, "pick_p": p, "hit": i < hits, "home": "X", "away": "Y"} for i in range(n)]
    types = {t["key"]: t for t in record.pick_types(rows("1H_O0.5", 400, 300, 0.77) + rows("O2.5", 400, 280, 0.77)
                                                     + rows("U3.5", 400, 340, 0.77) + rows("BTTS", 5, 5, 0.73))}
    assert types["1H_O0.5"]["verdict"] == "in line"      # 75% vs 77% claimed: within luck at n=400 (±4.1)
    assert types["O2.5"]["verdict"] == "below"           # 70% vs 77%
    assert types["U3.5"]["verdict"] == "above"           # 85% vs 77%
    assert types["BTTS"]["verdict"] == "few"
    assert types["1H_O0.5"]["label"] == "Goal in the 1st half" and types["O2.5"]["hits"] == 280
    assert [t["key"] for t in record.pick_types(rows("BTTS", 5, 5, .73) + rows("O2.5", 9, 1, .7))] == ["O2.5", "BTTS"]


def test_live_summary_lists_pick_types_and_whole_goals():
    from fm.lite import scheduled
    r = {"date": "2026-12-12", "home": "Levante", "away": "Alaves", "pH": .39, "pD": .26, "pA": .35, "pick_key": "2H_O0.5",
         "pick_p": .78, "hit": True, "fthg": 3.0, "ftag": 3.0, "hthg": 1.0, "htag": 1.0, "oH": None, "oD": None, "oA": None,
         "league": "la_liga", "season": None, "source": "live", "v": "0.8.0", "pO25": None}
    page = scheduled.summary([r], datetime(2026, 12, 13, tzinfo=timezone.utc))
    assert "| 3-3 |" in page and "## By pick type" in page
    assert "| Goal in the 2nd half | 1 | 1 (100%) | 78% | too few to tell (under 30) |" in page
