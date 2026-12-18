"""Smoke test of the app UI without Flutter: run main() against a stand-in page."""
import importlib.util
from pathlib import Path

import pytest

ft = pytest.importorskip("flet")

from fm.lite import engine  # noqa: E402
from fm.lite.predict import Card  # noqa: E402

APP = Path(__file__).resolve().parents[1] / "app" / "src" / "main.py"


def _load_app():
    spec = importlib.util.spec_from_file_location("app_main", APP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakePage:
    def __init__(self):
        self.controls, self.updates = [], 0
        self.navigation_bar, self.width = None, 400

    def add(self, *c):
        self.controls += c

    def update(self):
        self.updates += 1

    def run_thread(self, fn, *a):
        fn(*a)


def _card():
    M = engine.dc_matrix(1.7, 1.1, -0.05, 10)
    mk = engine.all_markets(M, 0.44, 0.45)
    return Card(league="eredivisie", date="2026-12-06", time="13:30", home="Ajax", away="Utrecht",
                p_home=mk["H"], p_draw=mk["D"], p_away=mk["A"],
                band={"H_lo": .4, "H_hi": .6, "D_lo": .2, "D_hi": .25, "A_lo": .2, "A_hi": .3},
                xg_home=mk["xg_h"], xg_away=mk["xg_a"], top_score=mk["top_score"], pick_key="O1.5",
                pick_label="Over 1.5 goals", pick_p=mk["O1.5"], pick_odds=None,
                values=[{"market": "Draw", "odds": 5.5, "p": mk["D"], "edge": 0.2}], promoted=["Ajax"])


def test_card_view_builds():
    app = _load_app()
    assert isinstance(app.card_view(_card()), ft.Card)


def _texts(ctrl) -> list[str]:
    out, stack = [], [ctrl]
    while stack:
        c = stack.pop()
        if isinstance(c, ft.Text) and isinstance(c.value, str):
            out.append(c.value)
        for attr in ("content", "controls"):
            v = getattr(c, attr, None)
            stack.extend(v if isinstance(v, list) else [v] if isinstance(v, ft.Control) else [])
    return out


def test_card_shows_bookmaker_and_flags_big_gaps():
    app = _load_app()
    c = _card()
    assert not any("Bet365" in t for t in _texts(app.card_view(c)))           # no odds, no row
    book = [c.p_home, c.p_draw, c.p_away]
    c.odds = {"oH": 1 / book[0], "oD": 1 / book[1], "oA": 1 / book[2]}          # same as the model
    t = _texts(app.card_view(c))
    assert any(x.startswith("Bet365") for x in t) and "Check team news" not in t and app.gap_sentence(c) is None
    c.odds = {"oH": 1 / (book[0] + 0.12), "oD": 1 / book[1], "oA": 1 / (book[2] - 0.12)}
    assert "Check team news" in _texts(app.card_view(c))
    assert app.gap_sentence(c).startswith(f"Model lower than Bet365 on {c.home} by 12 points")
    assert any("check team news" in x for x in _texts(app.detail_view(c)))
    cards = {"eredivisie": ([c, _card()], {})}
    now = app.kickoff(c)
    assert app.select_cards(cards, "week", "all", "gap", now)[0] is c


def test_main_renders_both_screens(monkeypatch, tmp_path):
    from datetime import date
    from types import SimpleNamespace
    app = _load_app()
    monkeypatch.setenv("FM_CACHE_DIR", str(tmp_path))
    meta = {"asof": "2026-12-06", "n_train": 900, "backtested": True, "league": "eredivisie", "rho": -0.05}
    today = date.today().isoformat()
    cards = [_card(), _card()]
    for c in cards:
        c.date, c.time = today, ""     # no kick-off time: counts as today in any time zone
    monkeypatch.setattr(app.data, "prefetch", lambda *a, **k: {})
    logged = []
    monkeypatch.setattr(app.predict, "build_cards",
                        lambda league, *a, **k: logged.append(k.get("log", True)) or
                        (cards if league == "eredivisie" else [], meta))
    fetched = []
    monkeypatch.setattr(app.record, "fetch_shared_live", lambda *a, **k: fetched.append(1))
    monkeypatch.setattr(app.record, "fetch_scores", lambda *a, **k: None)
    shared = [{**app.record._row({"league": "eredivisie", "date": "2026-12-13", "home": "Ajax", "away": "PSV",
                                  "pick_key": "O1.5", "p": 0.78, "pH": 0.5, "pD": 0.25, "pA": 0.25,
                                  "fthg": 2, "ftag": 1, "hthg": 1, "htag": 0, "v": "0.6.1"}, "live"),
               "provisional": True}]
    monkeypatch.setattr(app.record, "load_shared_live", lambda *a, **k: shared)
    page = FakePage()
    app.main(page)
    body, status = page.data["body"], page.data["status"]
    assert logged and not any(logged)            # the app never writes its own log
    assert fetched == [1]                        # it downloads the one shared record instead
    # summary strip, day header, then the day's cards side by side when there is room
    assert [type(c) for c in body.controls] == [ft.Row, ft.Row, ft.ResponsiveRow]
    assert [type(c) for c in body.controls[2].controls] == [ft.Card, ft.Card]
    assert "2 matches" in _texts(body.controls[0])
    assert status.value.startswith("Updated")
    assert page.navigation_bar is page.data["navbar"]                    # narrow window: bottom bar
    page.data["navbar"].on_change(SimpleNamespace(control=SimpleNamespace(selected_index=1)))
    assert isinstance(body.controls[1], ft.ResponsiveRow)                 # headline tiles
    texts = [c.content.content.controls[0].value for c in body.controls if isinstance(c, ft.Card)]
    assert texts[:5] == ["Model vs bookmaker", "When they disagree", "Picks", "By pick type", "Do the percentages come true?"]
    page.data["src"].on_change(SimpleNamespace(control=SimpleNamespace(selected=["live"])))
    page_text = " ".join(t for c in body.controls for t in _texts(c))
    assert "Ajax v PSV" in page_text and "saved by v0.6.1" in page_text and "early result" in page_text


def test_wide_window_uses_the_side_rail(monkeypatch, tmp_path):
    app = _load_app()
    monkeypatch.setenv("FM_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(app.data, "prefetch", lambda *a, **k: {})
    monkeypatch.setattr(app.predict, "build_cards", lambda league, *a, **k: ([], {}))
    page = FakePage()
    page.width = 1280
    app.main(page)
    assert page.navigation_bar is None and page.data["rail"].visible


def test_detail_view_builds_with_scores():
    app = _load_app()
    c = _card()
    M = engine.dc_matrix(1.7, 1.1, -0.05, 10)
    c.scores = [[M[x][y] for y in range(6)] for x in range(6)]
    t = _texts(app.detail_view(c))
    assert "Who wins" in t and "Correct score" in t
    assert f"{c.scores[1][1] * 100:.0f}" in t                       # the 1-1 cell shows its percentage
    assert app.initials("Schalke 04") == "SC" and app.initials("Man City") == "MC"


def test_download_tries_next_verifier_on_certificate_error(monkeypatch):
    import ssl
    import urllib.error
    from fm.lite import data

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"ok" * 200

    calls = []

    def fake_urlopen(req, timeout, context):
        calls.append(context)
        if len(calls) == 1:
            raise urllib.error.URLError(ssl.SSLCertVerificationError("unable to get local issuer certificate"))
        return Resp()

    monkeypatch.setattr(data, "_ssl_contexts", lambda: ["first", "second"])
    monkeypatch.setattr(data.urllib.request, "urlopen", fake_urlopen)
    assert data._download("https://example.invalid/x.csv") == b"ok" * 200
    assert calls == ["first", "second"]


def test_download_does_not_retry_other_errors(monkeypatch):
    import urllib.error
    from fm.lite import data
    calls = []

    def fake_urlopen(req, timeout, context):
        calls.append(context)
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(data, "_ssl_contexts", lambda: ["first", "second"])
    monkeypatch.setattr(data.urllib.request, "urlopen", fake_urlopen)
    import pytest
    with pytest.raises(urllib.error.URLError):
        data._download("https://example.invalid/x.csv")
    assert calls == ["first"]


def test_history_raises_when_nothing_downloads(monkeypatch, tmp_path):
    from datetime import date
    from fm.lite import data

    def boom(*a, **k):
        raise OSError("no network")

    monkeypatch.setattr(data, "fetch", boom)
    import pytest
    with pytest.raises(OSError):
        data.load_history("eredivisie", date(2026, 12, 11), cache=tmp_path)


def test_card_shows_the_final_score_and_the_pick_result():
    from datetime import timedelta
    app = _load_app()
    c = _card()                                                    # pick: Over 1.5 goals
    k = app.kickoff(c)
    t = _texts(app.card_view(c, now=k - timedelta(hours=1)))
    assert "13:30" in t and not any(x.startswith("Pick came") for x in t)
    assert "Live" in _texts(app.card_view(c, now=k + timedelta(minutes=30)))
    assert "Result soon" in _texts(app.card_view(c, now=k + timedelta(hours=3)))
    win = {"fthg": 2, "ftag": 1, "hthg": 1, "htag": 0, "provisional": True}
    t = _texts(app.card_view(c, now=k + timedelta(hours=3), score=win))
    assert "Full time" in t and "2" in t and "1" in t
    assert any(x.startswith("Pick came true") for x in t) and any("football-data.org" in x for x in t)
    t = _texts(app.card_view(c, now=k + timedelta(hours=3), score={"fthg": 1, "ftag": 0, "hthg": 0, "htag": 0}))
    assert any(x.startswith("Pick missed") for x in t) and not any("football-data.org" in x for x in t)
    strip = _texts(app.summary_strip([c], k + timedelta(hours=3), {app.score_key(c): win}))
    assert "Picks 1/1 came true" in strip


def test_scores_merge_the_job_file_and_the_live_log(monkeypatch, tmp_path):
    import json
    from fm.lite import record
    (tmp_path / "scores.json").write_text(json.dumps({"scores": [
        {"league": "eredivisie", "date": "2026-12-13", "home": "Ajax", "away": "PSV", "fthg": 1, "ftag": 1,
         "hthg": 0, "htag": 0, "src": "football-data.org"},
        {"league": "eredivisie", "date": "2026-12-13", "home": "Twente", "away": "AZ", "fthg": 0, "ftag": 2,
         "hthg": 0, "htag": 1, "src": "football-data.org"}]}))
    final = record._row({"league": "eredivisie", "date": "2026-12-13", "home": "Ajax", "away": "PSV",
                         "pick_key": "O1.5", "p": 0.78, "fthg": 2, "ftag": 1, "hthg": 1, "htag": 0}, "live")
    monkeypatch.setattr(record, "load_shared_live", lambda *a, **k: [final])
    s = record.load_scores(tmp_path)
    assert s[("eredivisie", "2026-12-13", "Ajax", "PSV")]["fthg"] == 2          # the live log wins
    assert s[("eredivisie", "2026-12-13", "Twente", "AZ")]["provisional"] is True
    monkeypatch.setattr(record, "load_shared_live", lambda *a, **k: [])
    assert record.load_scores(tmp_path / "nothing") == {}


def test_countdown_to_the_next_github_run():
    from datetime import datetime, timezone
    app = _load_app()
    sch = {"runs_per_day": 4, "slots_utc": ["05:41", "10:13", "13:37", "17:23"]}
    now = datetime(2026, 12, 12, 11, 0, tzinfo=timezone.utc)
    assert app.next_run(sch, now) == datetime(2026, 12, 12, 13, 37, tzinfo=timezone.utc)
    late = datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc)                  # after the last run: tomorrow's first
    assert app.next_run(sch, late) == datetime(2026, 12, 13, 5, 41, tzinfo=timezone.utc)
    assert app.next_run(None, now) is None and app.next_run({"slots_utc": []}, now) is None
    t = app.countdown(app.next_run(sch, now), now)
    assert t.startswith("Next update ~") and t.endswith("in 2h 37m")
    assert app.countdown(datetime(2026, 12, 12, 11, 9, tzinfo=timezone.utc), now).endswith("in 9 min")


def test_prefetch_reports_a_failed_download_even_when_a_saved_copy_is_used(monkeypatch, tmp_path):
    from datetime import date
    from fm.lite import data
    old = b"Div,Date\n" + b"N1,13/12/2026\n" * 30
    (tmp_path / "fixtures.csv").write_bytes(old)
    for lg in data.LEAGUES:
        for _, _, path, _ in data._season_files(lg, date(2026, 12, 18), 4, tmp_path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(old)

    def offline(url):
        raise OSError("network unreachable")
    monkeypatch.setattr(data, "_download", offline)
    errors = data.prefetch(data.LEAGUES, date(2026, 12, 18), cache=tmp_path, force_current=True)
    # before 0.10.1 this was {}: the old copies were used and the app said "Updated"
    assert set(errors) == {"fixtures", *data.LEAGUES}
    assert "network unreachable" in str(errors["fixtures"])
    assert (tmp_path / "fixtures.csv").read_bytes() == old        # the saved copy is still there to show


def test_update_and_empty_messages():
    from datetime import date, datetime
    app = _load_app()
    now = datetime(2026, 12, 18, 11, 3)
    assert app.update_message(now, {}, None, False) == f"Updated 11:03 · v{app.VERSION}"
    msg = app.update_message(now, {"fixtures": OSError("certificate verify failed")}, date(2026, 12, 13), True)
    assert "could not download the fixtures list (using what was saved 13 Dec): certificate verify failed" in msg
    everything = {k: OSError("timed out") for k in ["fixtures", *app.data.LEAGUES]}
    assert "could not download any new data (using what was saved 13 Dec): timed out" in \
        app.update_message(now, everything, date(2026, 12, 13), True)
    assert "Eredivisie" in app.update_message(now, {"eredivisie": OSError("x")}, None, True)
    c = _card()
    assert app.empty_message([c], False, True).startswith("No matches for this filter. Next:")
    assert app.empty_message([], True, True) == "Updating predictions…"
    assert "could not be downloaded" in app.empty_message([], False, True)
    assert app.empty_message([], False, False) == "No matches in the next 7 days."


def test_an_offline_update_over_old_fixtures_says_so(monkeypatch, tmp_path):
    app = _load_app()
    monkeypatch.setenv("FM_CACHE_DIR", str(tmp_path))
    (tmp_path / "fixtures.csv").write_text("Div,Date\n")
    monkeypatch.setattr(app.data, "prefetch", lambda *a, **k: {"fixtures": OSError("timed out")})
    monkeypatch.setattr(app.predict, "build_cards", lambda league, *a, **k: ([], {}))   # every saved match is past
    monkeypatch.setattr(app.record, "fetch_shared_live", lambda *a, **k: None)
    monkeypatch.setattr(app.record, "fetch_scores", lambda *a, **k: None)
    page = FakePage()
    app.main(page)
    body, status = page.data["body"], page.data["status"]
    assert "could not download the fixtures list" in status.value and "timed out" in status.value
    assert "could not be downloaded" in " ".join(t for c in body.controls for t in _texts(c))
