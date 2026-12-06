"""Football model app (Windows + Android, built with Flet).

Everything is computed on the device by the same stdlib-only predictor the
CLI uses (fm/lite), so a phone and a PC given the same data show the same
numbers. Data comes from football-data.co.uk and is cached on the device.
"""
from __future__ import annotations

import sys
import traceback
from datetime import date, datetime
from pathlib import Path

import flet as ft

try:  # inside the built app the predictor is bundled as `fm_lite`
    from fm_lite import data, predict
except ImportError:  # running from a repo checkout: `flet run app/src/main.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from fm.lite import data, predict

HOME_C, DRAW_C, AWAY_C = "#257de0", "#9a9a9a", "#f47230"
MUTED = ft.Colors.GREY_600


def pct(p: float) -> str:
    return f"{p * 100:.0f}%"


def nice_date(iso: str, time: str) -> str:
    d = datetime.strptime(iso, "%Y-%m-%d")
    return f"{d.strftime('%a %d %b')} {time}".strip()


def prob_bar(c: "predict.Card") -> ft.Control:
    """Stacked 1X2 bar with a 2px gap between segments; numbers are printed underneath."""
    segs = []
    for p, col in ((c.p_home, HOME_C), (c.p_draw, DRAW_C), (c.p_away, AWAY_C)):
        segs.append(ft.Container(expand=max(int(round(p * 1000)), 1), height=10, bgcolor=col, border_radius=4))
    labels = ft.Row([
        ft.Text(f"{c.home} {pct(c.p_home)}", size=12, expand=True),
        ft.Text(f"Draw {pct(c.p_draw)}", size=12, text_align=ft.TextAlign.CENTER, expand=True),
        ft.Text(f"{pct(c.p_away)} {c.away}", size=12, text_align=ft.TextAlign.END, expand=True),
    ])
    return ft.Column([ft.Row(segs, spacing=2), labels], spacing=4)


def card_view(c: "predict.Card") -> ft.Control:
    band = c.band
    pick_odds = f" @ {c.pick_odds:.2f}" if c.pick_odds else ""
    rows: list[ft.Control] = [
        ft.Text(nice_date(c.date, c.time), size=12, color=MUTED),
        ft.Text(f"{c.home}  v  {c.away}", size=16, weight=ft.FontWeight.BOLD),
        prob_bar(c),
        ft.Text(f"Expected goals {c.xg_home:.2f} – {c.xg_away:.2f} · likeliest score {c.top_score} · "
                f"home-win 80% band {pct(band['H_lo'])}–{pct(band['H_hi'])}", size=12, color=MUTED),
        ft.Container(
            content=ft.Text(f"PICK  {c.pick_label}  {pct(c.pick_p)}{pick_odds}", weight=ft.FontWeight.BOLD),
            padding=ft.Padding.symmetric(horizontal=10, vertical=6),
            border_radius=8, bgcolor=ft.Colors.with_opacity(0.12, HOME_C)),
    ]
    if c.promoted:
        rows.append(ft.Text(f"Promoted: {', '.join(c.promoted)} – ratings less certain", size=12, color=MUTED))
    if c.values:
        flags = " · ".join(f"{v['market']} @ {v['odds']:.2f} ({v['edge'] * 100:+.0f}%)" for v in c.values)
        rows.append(ft.Text(f"Model vs odds: {flags}. Not a betting signal – edges like these lost money "
                            "in the backtest.", size=11, color=MUTED))
    return ft.Card(content=ft.Container(content=ft.Column(rows, spacing=8), padding=14))


def log_view(league: str) -> list[ft.Control]:
    entries = sorted((e for e in predict.load_log().values() if e["league"] == league),
                     key=lambda e: e["date"], reverse=True)
    out: list[ft.Control] = []
    for e in entries[:100]:
        mark = "…" if e["hit"] is None else ("✓" if e["hit"] else "✗")
        score = f" · {e['score']}" if e.get("score") else ""
        out.append(ft.Text(f"{mark}  {e['date']}  {e['home']} v {e['away']}: {e['pick']} {pct(e['p'])}{score}",
                           size=13))
    return out or [ft.Text("No picks logged yet. Picks are logged when you open the app before kick-off.",
                           color=MUTED)]


def summary_text(meta: dict, league: str) -> str:
    tr = predict.track_record(league)
    parts = [f"Model as of {meta['asof']} · {meta['n_train']} matches"]
    if not meta["backtested"]:
        parts.append("NOT BACKTESTED for this league yet")
    if tr["n"]:
        parts.append(f"last 30 days: {tr['hits']}/{tr['n']} picks hit "
                     f"({pct(tr['hit_rate'])}, claimed {pct(tr['avg_claimed'])})")
    return " · ".join(parts)


def main(page: ft.Page) -> None:
    page.title = "Football model"
    page.theme_mode = ft.ThemeMode.SYSTEM
    page.padding = 12
    state = {"league": "eredivisie", "view": "cards"}

    status = ft.Text("", size=12, color=MUTED)
    busy = ft.ProgressRing(width=18, height=18, visible=False)
    body = ft.ListView(expand=True, spacing=8)

    def load(force: bool = False) -> None:
        busy.visible = True
        status.value = "Loading data and fitting the model…"
        page.update()
        try:
            if force:  # drop the cached current-season/fixtures files
                cache = data.default_cache_dir()
                (cache / "fixtures.csv").unlink(missing_ok=True)
                code = data.LEAGUES[state["league"]][0]
                cur = data.season_code(data.current_season_start(date.today()))
                (cache / state["league"] / f"{code}_{cur}.csv").unlink(missing_ok=True)
            cards, meta = predict.build_cards(state["league"])
            if state["view"] == "cards":
                body.controls = [card_view(c) for c in cards] or [
                    ft.Text("No fixtures in the next 7 days.", color=MUTED)]
            else:
                body.controls = log_view(state["league"])
            status.value = summary_text(meta, state["league"])
        except Exception as e:  # show the error instead of a blank screen
            status.value = f"Could not update: {e}"
            body.controls = [ft.Text(traceback.format_exc(), size=10, selectable=True)]
        busy.visible = False
        page.update()

    def on_league(e) -> None:
        state["league"] = e.control.value
        page.run_thread(load)

    def on_view(e) -> None:
        state["view"] = "log" if state["view"] == "cards" else "cards"
        view_btn.icon = ft.Icons.VIEW_AGENDA if state["view"] == "log" else ft.Icons.HISTORY
        view_btn.tooltip = "Back to fixtures" if state["view"] == "log" else "Pick log"
        page.run_thread(load)

    league_dd = ft.Dropdown(
        value=state["league"], dense=True, width=280, on_select=on_league,
        options=[ft.DropdownOption(key=k, text=v[1] + ("" if k in data.BACKTESTED else " (untested)"))
                 for k, v in data.LEAGUES.items()])
    view_btn = ft.IconButton(icon=ft.Icons.HISTORY, tooltip="Pick log", on_click=on_view)
    page.appbar = ft.AppBar(title=ft.Text("Football model"), actions=[
        view_btn, ft.IconButton(icon=ft.Icons.REFRESH, tooltip="Refresh data",
                                on_click=lambda e: page.run_thread(load, True))])
    page.add(ft.Row([league_dd, busy]), status, body)
    page.run_thread(load)


if __name__ == "__main__":
    ft.run(main)
