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
    assert any(x.startswith("Bet365") for x in t) and not any("check team news" in x for x in t)
    c.odds = {"oH": 1 / (book[0] + 0.12), "oD": 1 / book[1], "oA": 1 / (book[2] - 0.12)}
    note = [x for x in _texts(app.card_view(c)) if "check team news" in x]
    assert len(note) == 1 and note[0].startswith(f"Model lower than Bet365 on {c.home}")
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
    monkeypatch.setattr(app.predict, "build_cards",
                        lambda league, *a, **k: (cards if league == "eredivisie" else [], meta))
    page = FakePage()
    app.main(page)
    body = page.controls[-1]
    assert [type(c) for c in body.controls] == [ft.Text, ft.Card, ft.Card]   # day header + 2 cards
    assert page.controls[1].value.startswith("Updated")
    page.navigation_bar.on_change(SimpleNamespace(control=SimpleNamespace(selected_index=1)))
    texts = [c.content.content.controls[0].value for c in body.controls if isinstance(c, ft.Card)]
    assert texts[:4] == ["Model vs bookmaker", "When they disagree", "Picks", "Do the percentages come true?"]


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
