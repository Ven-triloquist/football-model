"""Football model app (Windows + Android, built with Flet).

Everything is computed on the device by the same stdlib-only predictor the
CLI uses (fm/lite), so a phone and a PC given the same data show the same
numbers. Data comes from football-data.co.uk and is cached on the device.

Two screens:
- Matches: all leagues, Today / Tomorrow / 7 days, kick-off in your own time zone,
  the model next to Bet365 (margin removed), big disagreements marked.
- Track record: model vs bookmaker first, then the picks, then whether the
  percentages come true, then every match. Backtest and live are kept apart.
"""
from __future__ import annotations

import functools
import sys
import threading
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

import flet as ft

try:  # inside the built app the predictor is bundled as `fm_lite`
    from fm_lite import data, predict, record
except ImportError:  # running from a repo checkout: `flet run app/src/main.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from fm.lite import data, predict, record

HOME_C, DRAW_C, AWAY_C = "#257de0", "#9a9a9a", "#f47230"
GOOD_C, BAD_C, WARN_C = "#2e9d5b", "#d0453b", "#c98a00"
MUTED = ft.Colors.GREY_600
LEAGUE_NAMES = {k: v[1] for k, v in data.LEAGUES.items()}
PAGE_SIZE = 100


def pct(p: float | None, digits: int = 0) -> str:
    return "–" if p is None else f"{p * 100:.{digits}f}%"


def kickoff(c: "predict.Card") -> datetime:
    """Local kick-off; matches without a time sort to the start of their (UK) day."""
    k = data.kickoff_local(date.fromisoformat(c.date), c.time)
    return k or datetime.fromisoformat(c.date)


# ------------------------------------------------------------------------------- matches
def card_book(c: "predict.Card") -> list[float] | None:
    """Bet365's home/draw/away probabilities for this match, margin removed."""
    return record.book_probs(c.odds.get("oH"), c.odds.get("oD"), c.odds.get("oA"))


def card_gap(c: "predict.Card") -> tuple[float, str] | None:
    book = card_book(c)
    return record.biggest_gap([c.p_home, c.p_draw, c.p_away], book) if book else None


@functools.lru_cache(maxsize=1)
def backtest_book_closer() -> float | None:
    """Share of big model-vs-bookmaker disagreements in the backtest where the bookmaker was closer."""
    try:
        d = record.summarize(record.load_backtest())["disagree"]
        return 1 - d["model_closer"] if d["model_closer"] is not None else None
    except Exception:
        return None


def book_rows(c: "predict.Card") -> list[ft.Control]:
    book = card_book(c)
    if not book:
        return []
    out: list[ft.Control] = [ft.Row([
        ft.Text(f"Bet365 {pct(book[0])}", size=11, color=MUTED, expand=True),
        ft.Text(pct(book[1]), size=11, color=MUTED, text_align=ft.TextAlign.CENTER, expand=True),
        ft.Text(pct(book[2]), size=11, color=MUTED, text_align=ft.TextAlign.END, expand=True),
    ])]
    gap, k = record.biggest_gap([c.p_home, c.p_draw, c.p_away], book)
    if abs(gap) >= record.GAP_FLAG:
        who = {"H": c.home, "D": "the draw", "A": c.away}[k]
        closer = backtest_book_closer()
        hist = (f" In the backtest Bet365 was closer in {pct(closer)} of matches like this."
                if closer is not None else "")
        out.append(ft.Container(
            content=ft.Text(f"Model {'higher' if gap > 0 else 'lower'} than Bet365 on {who} by "
                            f"{abs(gap) * 100:.0f} points – check team news (injuries, suspensions, "
                            f"rotation).{hist}", size=12),
            padding=ft.Padding.symmetric(horizontal=10, vertical=6), border_radius=8,
            bgcolor=ft.Colors.with_opacity(0.15, WARN_C)))
    return out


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


def card_view(c: "predict.Card", now: datetime | None = None, show_day: bool = False) -> ft.Control:
    band = c.band
    k = kickoff(c)
    when = k.strftime("%a %d %b %H:%M" if show_day else "%H:%M") if c.time else k.strftime("%a %d %b")
    started = now is not None and c.time and k <= now
    head = f"{LEAGUE_NAMES.get(c.league, c.league)} · {when}" + (" · kicked off" if started else "")
    pick_odds = f" @ {c.pick_odds:.2f}" if c.pick_odds else ""
    rows: list[ft.Control] = [
        ft.Text(head, size=12, color=MUTED),
        ft.Text(f"{c.home}  v  {c.away}", size=16, weight=ft.FontWeight.BOLD),
        prob_bar(c),
        *book_rows(c),
        ft.Text(f"Expected goals {c.xg_home:.2f} – {c.xg_away:.2f} · likeliest score {c.top_score} · "
                f"home-win 80% band {pct(band['H_lo'])}–{pct(band['H_hi'])}", size=12, color=MUTED),
        ft.Container(
            content=ft.Text(f"PICK  {c.pick_label}  {pct(c.pick_p)}{pick_odds}", weight=ft.FontWeight.BOLD),
            padding=ft.Padding.symmetric(horizontal=10, vertical=6),
            border_radius=8, bgcolor=ft.Colors.with_opacity(0.12, HOME_C)),
    ]
    if c.promoted:
        rows.append(ft.Text(f"Promoted: {', '.join(c.promoted)} – ratings less certain", size=12, color=MUTED))
    return ft.Card(content=ft.Container(content=ft.Column(rows, spacing=8), padding=14))


def select_cards(cards_by_league: dict, day: str, league: str, sort: str,
                 now: datetime) -> list["predict.Card"]:
    today = now.date()
    out = []
    for lg, (cards, _) in cards_by_league.items():
        if league not in ("all", lg):
            continue
        for c in cards:
            d = kickoff(c).date()
            if (day == "today" and d == today) or (day == "tomorrow" and d == today + timedelta(days=1)) \
                    or (day == "week" and today <= d <= today + timedelta(days=7)):
                out.append(c)
    if sort == "favourite":
        return sorted(out, key=lambda c: -max(c.p_home, c.p_draw, c.p_away))
    if sort == "gap":   # biggest disagreement with the bookmaker first; matches without odds last
        return sorted(out, key=lambda c: -abs(g[0]) if (g := card_gap(c)) else 1.0)
    return sorted(out, key=lambda c: (kickoff(c), c.league, c.home))


def matches_list(cards: list["predict.Card"], sort: str, now: datetime) -> list[ft.Control]:
    out: list[ft.Control] = []
    last_day = None
    for c in cards:
        if sort == "time":
            d = kickoff(c).date()
            if d != last_day:
                out.append(ft.Text(d.strftime("%A %d %B"), size=13, weight=ft.FontWeight.BOLD))
                last_day = d
        out.append(card_view(c, now, show_day=(sort != "time")))
    return out


# ------------------------------------------------------------------------------ track record
def _section(title: str, rows: list[ft.Control]) -> ft.Control:
    return ft.Card(content=ft.Container(padding=14, content=ft.Column(
        [ft.Text(title, size=15, weight=ft.FontWeight.BOLD), *rows], spacing=6)))


def _two_bars(said: float, happened: float) -> ft.Control:
    """Two thin bars on the same 0–100% scale: what the model said, what happened."""
    def bar(p, col):
        p = max(0.0, min(1.0, p))
        return ft.Row([ft.Container(expand=max(int(p * 1000), 1), height=6, bgcolor=col, border_radius=3),
                       ft.Container(expand=max(int((1 - p) * 1000), 1), height=6)], spacing=0)
    return ft.Column([bar(said, HOME_C), bar(happened, GOOD_C)], spacing=2, expand=True)


def band_rows(bands: list[dict]) -> list[ft.Control]:
    out = []
    for b in bands:
        name = (f"below {b['hi'] * 100:.0f}%" if b["lo"] == 0 and b["hi"] >= 0.6
                else f"{b['lo'] * 100:.0f}–{min(b['hi'], 1) * 100:.0f}%")
        out.append(ft.Column([
            ft.Row([
                ft.Text(name, size=12, width=76, weight=ft.FontWeight.W_500),
                ft.Text(f"said {pct(b['said'])}", size=12, width=74, color=HOME_C),
                ft.Text(f"happened {pct(b['happened'])}", size=12, color=GOOD_C, expand=True),
                ft.Text(f"{b['n']:,}×", size=11, color=MUTED),
            ], spacing=6),
            ft.Row([_two_bars(b["said"], b["happened"])]),
        ], spacing=3))
    return out


def summary_sections(s: dict, source: str) -> list[ft.Control]:
    vb, picks = s["vs_book"], s["picks"]
    out: list[ft.Control] = []
    # 1. bookmaker comparison first
    if vb["n"]:
        better = vb["rps_model"] < vb["rps_book"]
        gap = abs(vb["rps_model"] - vb["rps_book"]) / vb["rps_book"]
        verdict = (f"Model more accurate than the bookmaker by {gap:.1%}" if better
                   else f"Bookmaker more accurate than the model by {gap:.1%}")
        rows = [
            ft.Text(verdict, size=14, weight=ft.FontWeight.BOLD, color=GOOD_C if better else BAD_C),
            ft.Text(f"Average error on home/draw/away (RPS, lower is better) over {vb['n']:,} matches: "
                    f"model {vb['rps_model']:.4f} · bookmaker {vb['rps_book']:.4f} (Bet365, margin removed). "
                    f"The model was closer in {pct(vb['model_closer'])} of matches.", size=12),
        ]
        out.append(_section("Model vs bookmaker", rows))
        dg = s.get("disagree") or {}
        if dg.get("n"):
            book_better = dg["rps_book"] < dg["rps_model"]
            out.append(_section("When they disagree", [
                ft.Text(f"In {dg['n']:,} matches ({pct(dg['share'])}) the model and Bet365 differed by "
                        f"{record.GAP_FLAG * 100:.0f} points or more on the home win, draw or away win. "
                        f"Bet365 was closer in {pct(1 - dg['model_closer'])} of them "
                        f"(error: model {dg['rps_model']:.4f} · Bet365 {dg['rps_book']:.4f}).",
                        size=12, color=BAD_C if book_better else GOOD_C),
                ft.Text("So a big gap usually means the model is missing something – often team news – "
                        "rather than the bookmaker being wrong. The match cards mark these matches.", size=11, color=MUTED),
            ]))
    else:
        out.append(_section("Model vs bookmaker", [ft.Text(
            "No settled matches with odds yet." if source == "live" else "No matches for this filter.",
            size=12, color=MUTED)]))
    # 2. the picks
    if picks["n"]:
        out.append(_section("Picks", [
            ft.Text(f"{picks['hits']:,} of {picks['n']:,} hit ({pct(picks['hit_rate'], 1)}); "
                    f"the model claimed {pct(picks['claimed'], 1)} on average.", size=12),
            ft.Text("Picks are chosen to be likely (up to 80%), so a high hit rate is expected. "
                    "What matters is that 'said' and 'happened' match.", size=11, color=MUTED),
            *band_rows(picks["bands"]),
        ]))
    # 3. calibration of every home/draw/away probability
    if s["calibration"]:
        out.append(_section("Do the percentages come true?", [
            ft.Text("Every home, draw and away probability, grouped. Blue: what the model said. "
                    "Green: how often it happened.", size=11, color=MUTED),
            *band_rows(s["calibration"]),
        ]))
    return out


def record_row(r: dict) -> ft.Control:
    icon, col = ((ft.Icons.SCHEDULE, MUTED) if r["hit"] is None else
                 ((ft.Icons.CHECK_CIRCLE, GOOD_C) if r["hit"] else (ft.Icons.CANCEL, BAD_C)))
    score = (f"{int(r['fthg'])}-{int(r['ftag'])}" if r["fthg"] is not None else "not played yet")
    probs = (f"H/D/A {pct(r['pH'])}/{pct(r['pD'])}/{pct(r['pA'])}" if r["pH"] is not None else "")
    return ft.Row([
        ft.Icon(icon, color=col, size=18),
        ft.Column([
            ft.Text(f"{r['home']} v {r['away']}  {score}", size=13, weight=ft.FontWeight.W_500),
            ft.Text(f"{r['date']} · {LEAGUE_NAMES.get(r['league'], r['league'])} · "
                    f"pick {record.pick_label(r)} {pct(r['pick_p'])}" + (f" · {probs}" if probs else "")
                    + (f" · saved by v{r['v']}" if r.get("v") else
                       " · saved before 0.5.0" if r.get("source") == "live" else ""),
                    size=11, color=MUTED),
        ], spacing=1, expand=True),
    ], vertical_alignment=ft.CrossAxisAlignment.START)


# ------------------------------------------------------------------------------------- app
def main(page: ft.Page) -> None:
    page.title = "Football model"
    page.theme_mode = ft.ThemeMode.SYSTEM
    page.padding = 12
    st = {"tab": 0, "day": "today", "league": "all", "sort": "time",
          "src": "backtest", "rleague": "all", "period": "all", "version": "all", "show": "all",
          "limit": PAGE_SIZE}
    cards_by_league: dict = {}
    rec_cache: dict = {}
    lock = threading.Lock()

    status = ft.Text("", size=12, color=MUTED)
    busy = ft.ProgressRing(width=16, height=16, visible=False)
    body = ft.ListView(expand=True, spacing=8)

    def league_options(all_label: str) -> list:
        return [ft.DropdownOption(key="all", text=all_label)] + [
            ft.DropdownOption(key=k, text=v) for k, v in LEAGUE_NAMES.items()]

    # ---------------------------------------------------------------- matches screen
    def on_day(e) -> None:
        st["day"] = e.control.selected[0]
        render()

    def on_league(e) -> None:
        st["league"] = e.control.value
        render()

    def on_sort(e) -> None:
        st["sort"] = e.control.value
        render()

    day_seg = ft.SegmentedButton(
        selected=[st["day"]], show_selected_icon=False, on_change=on_day,
        segments=[ft.Segment(value="today", label="Today"), ft.Segment(value="tomorrow", label="Tomorrow"),
                  ft.Segment(value="week", label="7 days")])
    league_dd = ft.Dropdown(value="all", dense=True, width=170, on_select=on_league,
                            options=league_options("All leagues"))
    sort_dd = ft.Dropdown(value="time", dense=True, width=170, on_select=on_sort, options=[
        ft.DropdownOption(key="time", text="By kick-off"),
        ft.DropdownOption(key="favourite", text="Favourite first"),
        ft.DropdownOption(key="gap", text="Biggest gap vs Bet365")])
    matches_bar = ft.Column([day_seg, ft.Row([league_dd, sort_dd], spacing=8, wrap=True, run_spacing=8)],
                            spacing=8)

    def render_matches() -> None:
        now = datetime.now()
        cards = select_cards(cards_by_league, st["day"], st["league"], st["sort"], now)
        if cards:
            body.controls = matches_list(cards, st["sort"], now)
        elif not cards_by_league:
            body.controls = [ft.Text("Loading matches…", color=MUTED)]
        else:
            nxt = select_cards(cards_by_league, "week", st["league"], "time", now)
            hint = (f" Next: {nxt[0].home} v {nxt[0].away}, {kickoff(nxt[0]).strftime('%a %d %b %H:%M')}."
                    if nxt else "")
            body.controls = [ft.Text("No matches for this filter." + hint, color=MUTED)]

    # ----------------------------------------------------------- track record screen
    def rec_rows() -> list[dict]:
        if st["src"] not in rec_cache or st["src"] == "live":
            rec_cache[st["src"]] = record.load_backtest() if st["src"] == "backtest" else record.load_live()
        return rec_cache[st["src"]]

    def period_options() -> list:
        if st["src"] == "backtest":
            seasons = record.seasons(rec_rows())
            return [ft.DropdownOption(key="all", text="All seasons")] + [
                ft.DropdownOption(key=s, text=s) for s in seasons]
        return [ft.DropdownOption(key=k, text=t) for k, t in
                (("all", "All time"), ("7d", "Last 7 days"), ("30d", "Last 30 days"), ("90d", "Last 90 days"))]

    def version_options() -> list:
        return [ft.DropdownOption(key="all", text="All versions")] + [
            ft.DropdownOption(key=v, text=f"v{v}" if v != "old" else "Before 0.5.0")
            for v in record.versions(rec_rows())]

    def on_src(e) -> None:
        st["src"], st["period"], st["version"], st["limit"] = e.control.selected[0], "all", "all", PAGE_SIZE
        period_dd.options, period_dd.value = period_options(), "all"
        version_dd.visible = st["src"] == "live"
        version_dd.options, version_dd.value = (version_options() if version_dd.visible else []), "all"
        render()

    def on_version(e) -> None:
        st["version"], st["limit"] = e.control.value, PAGE_SIZE
        render()

    def on_rleague(e) -> None:
        st["rleague"], st["limit"] = e.control.value, PAGE_SIZE
        render()

    def on_period(e) -> None:
        st["period"], st["limit"] = e.control.value, PAGE_SIZE
        render()

    def on_show(e) -> None:
        st["show"], st["limit"] = e.control.selected[0], PAGE_SIZE
        render()

    def more(e) -> None:
        st["limit"] += PAGE_SIZE
        render()

    src_seg = ft.SegmentedButton(
        selected=["backtest"], show_selected_icon=False, on_change=on_src,
        segments=[ft.Segment(value="backtest", label="Backtest"),
                  ft.Segment(value="live", label="Live (this device)")])
    rleague_dd = ft.Dropdown(value="all", dense=True, width=170, on_select=on_rleague,
                             options=league_options("All leagues"))
    period_dd = ft.Dropdown(value="all", dense=True, width=170, on_select=on_period, options=[])
    show_seg = ft.SegmentedButton(
        selected=["all"], show_selected_icon=False, on_change=on_show,
        segments=[ft.Segment(value="all", label="All"), ft.Segment(value="hit", label="Hits"),
                  ft.Segment(value="miss", label="Misses")])
    version_dd = ft.Dropdown(value="all", dense=True, width=170, on_select=on_version, options=[],
                             visible=False)
    record_bar = ft.Column([src_seg, ft.Row([rleague_dd, period_dd, version_dd], spacing=8, wrap=True,
                                            run_spacing=8)],
                           spacing=8)

    def render_record() -> None:
        rows = record.select(rec_rows(), st["rleague"], st["period"], version=st.get("version", "all"))
        s = record.summarize(rows)
        if st["src"] == "backtest":
            intro = ("Backtest: each prediction was made by the full model using only data from before that "
                     "match, with the same settings and pick rule as this app. Seasons 2020/21 onward, "
                     "never used for tuning.")
        else:
            intro = ("Live: predictions this device saved before kick-off, checked against the results. "
                     "The app saves every upcoming match each time it updates, so open it at least once "
                     "between the fixtures appearing (for weekend matches, Friday around midday UK time) "
                     "and kick-off. Results arrive a day or two after the matches.")
        listed = sorted((r for r in rows if st["show"] == "all" or
                         (r["hit"] is not None and r["hit"] == (st["show"] == "hit"))),
                        key=lambda r: (r["date"], r["home"]), reverse=True)
        controls: list[ft.Control] = [ft.Text(intro, size=11, color=MUTED), *summary_sections(s, st["src"]),
                                      ft.Row([ft.Text(f"Matches ({len(listed):,})", size=15,
                                                      weight=ft.FontWeight.BOLD), show_seg],
                                             alignment=ft.MainAxisAlignment.SPACE_BETWEEN, wrap=True)]
        controls += [record_row(r) for r in listed[:st["limit"]]]
        if len(listed) > st["limit"]:
            controls.append(ft.TextButton(content=f"Show {min(PAGE_SIZE, len(listed) - st['limit'])} more",
                                          on_click=more))
        if not rows and st["src"] == "live":
            controls.append(ft.Text("Nothing logged yet. The app saves its predictions whenever it shows "
                                    "matches before kick-off.", color=MUTED))
        body.controls = controls

    # ---------------------------------------------------------------- shared
    def render() -> None:
        try:
            if st["tab"] == 0:
                bar.controls = [matches_bar]
                render_matches()
            else:
                bar.controls = [record_bar]
                render_record()
        except Exception:  # show the error instead of a blank screen
            body.controls = [ft.Text(traceback.format_exc(), size=10, selectable=True)]
        page.update()

    def refresh(force: bool = False) -> None:
        if not lock.acquire(blocking=False):
            return   # an update is already running
        try:
            busy.visible = True
            status.value = "Downloading the latest results and fixtures…"
            page.update()
            today = date.today()
            errors = data.prefetch(data.LEAGUES, today, force_current=force)
            failed = {}
            for i, lg in enumerate(data.LEAGUES, 1):
                status.value = f"Updating predictions {i}/{len(data.LEAGUES)}: {LEAGUE_NAMES[lg]}…"
                page.update()
                try:
                    cards_by_league[lg] = predict.build_cards(lg, today)
                except Exception as e:
                    failed[lg] = errors.get(lg, e)
                if st["tab"] == 0:
                    render()
            rec_cache.pop("live", None)
            msg = f"Updated {datetime.now().strftime('%H:%M')}"
            if failed:
                first = next(iter(failed.values()))
                msg += (f" · could not update {', '.join(LEAGUE_NAMES[k] for k in failed)}"
                        f"{' (showing saved data)' if any(k in cards_by_league for k in failed) else ''}: "
                        f"{str(first)[:160]}")
            status.value = msg
        except Exception as e:
            status.value = f"Could not update: {e}"
        finally:
            busy.visible = False
            lock.release()
            render()

    def on_tab(e) -> None:
        st["tab"] = int(e.control.selected_index)
        if st["tab"] == 1 and not period_dd.options:
            period_dd.options = period_options()
        render()

    bar = ft.Column([matches_bar], spacing=0)
    page.appbar = ft.AppBar(title=ft.Text("Football model"), actions=[
        busy, ft.IconButton(icon=ft.Icons.REFRESH, tooltip="Download the latest data",
                            on_click=lambda e: page.run_thread(refresh, True))])
    page.navigation_bar = ft.NavigationBar(selected_index=0, on_change=on_tab, destinations=[
        ft.NavigationBarDestination(icon=ft.Icons.SPORTS_SOCCER, label="Matches"),
        ft.NavigationBarDestination(icon=ft.Icons.INSIGHTS, label="Track record")])
    page.add(bar, status, body)

    # instant start: the last saved cards, then update in the background
    for lg in data.LEAGUES:
        c = predict.cached_cards(lg)
        if c:
            cards_by_league[lg] = c
    if cards_by_league:
        status.value = "Showing saved predictions while updating…"
    render()
    page.run_thread(refresh)


if __name__ == "__main__":
    ft.run(main)
