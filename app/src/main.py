"""Football model app (Windows + Android, built with Flet).

Everything is computed on the device by the same stdlib-only predictor the
CLI uses (fm/lite), so a phone and a PC given the same data show the same
numbers. Data comes from football-data.co.uk and is cached on the device.

Two screens:
- Matches: all leagues, Today / Tomorrow / 7 days, kick-off in your own time zone,
  the model next to Bet365 (margin removed), big disagreements marked. Tap a match
  for every market and the correct-score grid.
- Track record: headline numbers, model vs bookmaker, the picks, whether the
  percentages come true, then every match. Backtest and live are kept apart.

Layout: a bottom navigation bar and one column of cards on a phone; a side rail and
two or three columns of cards on a wide window.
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
    from fm_lite.version import VERSION
except ImportError:  # running from a repo checkout: `flet run app/src/main.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from fm.lite import data, predict, record
    from fm.lite.version import VERSION

# Data colours: home / draw / away (series slots 1 and 2 of the validated palette, grey midpoint).
HOME_C, DRAW_C, AWAY_C = "#257de0", "#9a9a9a", "#f47230"
# Status colours, always paired with an icon and a label.
GOOD_C, BAD_C, WARN_C = "#0aac23", "#dc3c3d", "#fbb315"
SEED = "#1f6f50"                                   # app chrome (Material 3 tonal palette)
MUTED = ft.Colors.ON_SURFACE_VARIANT
TILE_BG = ft.Colors.SURFACE_CONTAINER
# Sequential blue ramp (light -> dark) for the correct-score grid; white text from index 7 on.
RAMP = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced", "#257de0",
        "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"]
LEAGUE_NAMES = {k: v[1] for k, v in data.LEAGUES.items()}
PAGE_SIZE = 100
WIDE = 840                                          # window width (px) from which the side rail is used
CARD_COL = {"xs": 12, "md": 6, "xl": 4}


def pct(p: float | None, digits: int = 0) -> str:
    return "–" if p is None else f"{p * 100:.{digits}f}%"


def kickoff(c: "predict.Card") -> datetime:
    """Local kick-off; matches without a time sort to the start of their (UK) day."""
    k = data.kickoff_local(date.fromisoformat(c.date), c.time)
    return k or datetime.fromisoformat(c.date)


def initials(name: str) -> str:
    words = [w for w in name.replace("-", " ").split() if w[:1].isalpha()] or name.split()
    return (words[0][:2] if len(words) == 1 else words[0][0] + words[1][0]).upper()


def small(text: str, **kw) -> ft.Text:
    return ft.Text(text, size=kw.pop("size", 12), color=kw.pop("color", MUTED), **kw)


def dot(color: str, size: int = 8) -> ft.Control:
    return ft.Container(width=size, height=size, border_radius=size / 2, bgcolor=color)


def chip(icon, text: str, bg, icon_color=None) -> ft.Control:
    return ft.Container(
        content=ft.Row([ft.Icon(icon, size=16, color=icon_color), ft.Text(text, size=12, weight=ft.FontWeight.W_500)],
                       spacing=6, tight=True),
        padding=ft.Padding.symmetric(horizontal=10, vertical=6), border_radius=16, bgcolor=bg)


# ------------------------------------------------------------------------------- bookmaker
def card_book(c: "predict.Card") -> list[float] | None:
    """Bet365's home/draw/away probabilities for this match, margin removed."""
    return record.book_probs(c.odds.get("oH"), c.odds.get("oD"), c.odds.get("oA"))


def card_gap(c: "predict.Card") -> tuple[float, str] | None:
    book = card_book(c)
    return record.biggest_gap([c.p_home, c.p_draw, c.p_away], book) if book else None


def flagged(c: "predict.Card") -> bool:
    g = card_gap(c)
    return g is not None and abs(g[0]) >= record.GAP_FLAG


@functools.lru_cache(maxsize=1)
def backtest_book_closer() -> float | None:
    """Share of big model-vs-bookmaker disagreements in the backtest where the bookmaker was closer."""
    try:
        d = record.summarize(record.load_backtest())["disagree"]
        return 1 - d["model_closer"] if d["model_closer"] is not None else None
    except Exception:
        return None


def gap_sentence(c: "predict.Card") -> str | None:
    g = card_gap(c)
    if g is None or abs(g[0]) < record.GAP_FLAG:
        return None
    gap, k = g
    who = {"H": c.home, "D": "the draw", "A": c.away}[k]
    closer = backtest_book_closer()
    hist = f" In the backtest Bet365 was closer in {pct(closer)} of matches like this." if closer is not None else ""
    return (f"Model {'higher' if gap > 0 else 'lower'} than Bet365 on {who} by {abs(gap) * 100:.0f} points – "
            f"check team news (injuries, suspensions, rotation).{hist}")


# ------------------------------------------------------------------------------- match card
def stacked_bar(ps: list[float], height: int, opacity: float = 1.0) -> ft.Control:
    """Home/draw/away as one bar: 2px gaps between segments, rounded ends."""
    segs = [ft.Container(expand=max(int(round(p * 1000)), 1), height=height, border_radius=4,
                         bgcolor=ft.Colors.with_opacity(opacity, col))
            for p, col in zip(ps, (HOME_C, DRAW_C, AWAY_C))]
    return ft.Row(segs, spacing=2, expand=True)


def compare_bars(c: "predict.Card", book: list[float] | None) -> ft.Control:
    rows = [ft.Row([small("Model", size=11, width=48), stacked_bar([c.p_home, c.p_draw, c.p_away], 10)],
                   spacing=6)]
    if book:
        rows.append(ft.Row([small("Bet365", size=11, width=48), stacked_bar(book, 6, 0.45)], spacing=6))
    return ft.Column(rows, spacing=4)


def outcome_cols(c: "predict.Card", book: list[float] | None) -> ft.Control:
    cols = []
    for i, (label, p, col) in enumerate(((c.home, c.p_home, HOME_C), ("Draw", c.p_draw, DRAW_C),
                                         (c.away, c.p_away, AWAY_C))):
        align = (ft.CrossAxisAlignment.START, ft.CrossAxisAlignment.CENTER, ft.CrossAxisAlignment.END)[i]
        cols.append(ft.Column([
            ft.Row([dot(col), small(label, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)], spacing=5, tight=True),
            ft.Text(pct(p), size=20, weight=ft.FontWeight.W_600),
            small(f"Bet365 {pct(book[i])}" if book else " ", size=11),
        ], spacing=1, horizontal_alignment=align, expand=True))
    return ft.Row(cols, spacing=8)


def team_line(name: str, xg: float) -> ft.Control:
    return ft.Row([
        ft.CircleAvatar(content=ft.Text(initials(name), size=11, weight=ft.FontWeight.BOLD), radius=14,
                        bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST, color=MUTED),
        ft.Text(name, size=15, weight=ft.FontWeight.W_600, expand=True, max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS),
        small(f"xG {xg:.2f}", tooltip="Expected goals"),
    ], spacing=10)


def card_view(c: "predict.Card", now: datetime | None = None, show_day: bool = False,
              on_open=None) -> ft.Control:
    k = kickoff(c)
    when = k.strftime("%a %d %b · %H:%M" if show_day else "%H:%M") if c.time else k.strftime("%a %d %b")
    started = now is not None and bool(c.time) and k <= now
    book = card_book(c)
    head = ft.Row([
        small(LEAGUE_NAMES.get(c.league, c.league).upper(), size=11, weight=ft.FontWeight.W_600, expand=True),
        *([small("Kicked off", size=11)] if started else []),
        ft.Text(when, size=13, weight=ft.FontWeight.BOLD),
    ], spacing=8)
    chips = [chip(ft.Icons.CHECK_CIRCLE_OUTLINE, f"Pick · {c.pick_label} · {pct(c.pick_p)}",
                  ft.Colors.SECONDARY_CONTAINER)]
    g = card_gap(c)
    if g and abs(g[0]) >= record.GAP_FLAG:
        chips.append(chip(ft.Icons.WARNING_AMBER_ROUNDED, "Check team news",
                          ft.Colors.with_opacity(0.18, WARN_C), icon_color=WARN_C))
    if c.promoted:
        chips.append(chip(ft.Icons.INFO_OUTLINE, f"Promoted: {', '.join(c.promoted)}", TILE_BG))
    body = ft.Column([
        head,
        team_line(c.home, c.xg_home),
        team_line(c.away, c.xg_away),
        compare_bars(c, book),
        outcome_cols(c, book),
        ft.Row(chips, spacing=6, run_spacing=6, wrap=True),
    ], spacing=10)
    return ft.Card(col=CARD_COL, content=ft.Container(
        content=body, padding=16, border_radius=12, ink=on_open is not None,
        on_click=(lambda e: on_open(c)) if on_open else None,
        tooltip="Details" if on_open else None))


# ------------------------------------------------------------------------------- match detail
def _table(header: list[str], rows: list[list], widths: list[int]) -> ft.Control:
    def row(cells, bold=False):
        out = []
        for i, (v, w) in enumerate(zip(cells, widths)):
            ctrl = v if isinstance(v, ft.Control) else ft.Text(
                str(v), size=12 if not bold else 11, color=MUTED if bold else None,
                weight=ft.FontWeight.W_600 if bold else None,
                text_align=ft.TextAlign.START if i == 0 else ft.TextAlign.END)
            out.append(ft.Container(ctrl, width=w if w else None, expand=not w,
                                    alignment=ft.Alignment.CENTER_LEFT if i == 0 else ft.Alignment.CENTER_RIGHT))
        return ft.Row(out, spacing=8)
    return ft.Column([row(header, bold=True), ft.Divider(height=1), *[row(r) for r in rows]], spacing=6)


def _section_title(t: str) -> ft.Control:
    return ft.Text(t, size=14, weight=ft.FontWeight.BOLD)


def score_grid(c: "predict.Card") -> ft.Control:
    if not c.scores:
        return small("Correct scores appear after the next update.")
    pmax = max(max(r) for r in c.scores) or 1
    cell_w, cell_h = 44, 30
    head = ft.Row([ft.Container(width=cell_w)] + [
        ft.Container(ft.Text(str(y), size=11, color=MUTED), width=cell_w, alignment=ft.Alignment.CENTER)
        for y in range(6)], spacing=2)
    rows = [head]
    for x in range(6):
        cells = [ft.Container(ft.Text(str(x), size=11, color=MUTED), width=cell_w, alignment=ft.Alignment.CENTER)]
        for y in range(6):
            p = c.scores[x][y]
            i = int(round(p / pmax * (len(RAMP) - 1)))
            cells.append(ft.Container(
                ft.Text(f"{p * 100:.0f}" if p >= 0.005 else "", size=11,
                        color="#ffffff" if i >= 7 else "#191919"),
                width=cell_w, height=cell_h, bgcolor=RAMP[i], border_radius=4, alignment=ft.Alignment.CENTER,
                tooltip=f"{c.home} {x}–{y} {c.away}: {pct(p, 1)}"))
        rows.append(ft.Row(cells, spacing=2))
    return ft.Column([
        small(f"Rows: {c.home} goals · columns: {c.away} goals · numbers in %"),
        ft.Column(rows, spacing=2)], spacing=6)


def detail_view(c: "predict.Card") -> ft.Control:
    m, book = c.markets, card_book(c)
    out: list[ft.Control] = [
        small(f"{LEAGUE_NAMES.get(c.league, c.league)} · "
              f"{kickoff(c).strftime('%A %d %B · %H:%M' if c.time else '%A %d %B')}"),
    ]
    # who wins
    rows = []
    for i, (label, key) in enumerate(((c.home, "H"), ("Draw", "D"), (c.away, "A"))):
        p = m.get(key, (c.p_home, c.p_draw, c.p_away)[i])
        b = book[i] if book else None
        rows.append([ft.Row([dot((HOME_C, DRAW_C, AWAY_C)[i]), ft.Text(label, size=12)], spacing=6, tight=True),
                     pct(p), pct(b), f"{(p - b) * 100:+.0f}" if b is not None else "–"])
    out += [_section_title("Who wins"), _table(["", "Model", "Bet365", "Gap (pts)"], rows, [0, 64, 64, 72])]
    s = gap_sentence(c)
    if s:
        out.append(ft.Container(ft.Row([ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, color=WARN_C, size=18),
                                        ft.Text(s, size=12, expand=True)], spacing=8,
                                       vertical_alignment=ft.CrossAxisAlignment.START),
                                padding=10, border_radius=8, bgcolor=ft.Colors.with_opacity(0.15, WARN_C)))
    band = c.band
    out.append(small(f"80% range for the home-win chance, from the uncertainty in the ratings: "
                     f"{pct(band.get('H_lo'))}–{pct(band.get('H_hi'))}.", size=11))
    # goals
    ob = record.devig(c.odds["oO"], c.odds["oU"]) if c.odds.get("oO") and c.odds.get("oU") else None
    grows = []
    for L in (0.5, 1.5, 2.5, 3.5, 4.5):
        o = m.get(f"O{L}")
        if o is not None:
            grows.append([f"Over {L}", pct(o), pct(ob[0]) if (L == 2.5 and ob) else "–", pct(1 - o)])
    out += [_section_title("Goals"),
            small(f"Expected goals {c.xg_home:.2f} – {c.xg_away:.2f} · likeliest score {c.top_score}"),
            _table(["Total goals", "Over", "Bet365", "Under"], grows, [0, 64, 64, 64])]
    other = [(f"{c.home} to score", "H_O0.5"), (f"{c.away} to score", "A_O0.5"), ("Both teams to score", "BTTS"),
             ("Goal in the 1st half", "1H_O0.5"), ("Goal in the 2nd half", "2H_O0.5"),
             (f"{c.home} 2+ goals", "H_O1.5"), (f"{c.away} 2+ goals", "A_O1.5")]
    orows = [[label, pct(m[k])] for label, k in other if k in m]
    if orows:
        out += [_section_title("More"), _table(["", "Model"], orows, [0, 64])]
    out += [_section_title("Correct score"), score_grid(c)]
    out.append(ft.Container(ft.Row([ft.Icon(ft.Icons.CHECK_CIRCLE_OUTLINE, size=16),
                                    ft.Text(f"Pick: {c.pick_label} · {pct(c.pick_p)}", size=12,
                                            weight=ft.FontWeight.W_500)], spacing=6, tight=True),
                            padding=ft.Padding.symmetric(horizontal=10, vertical=6), border_radius=16,
                            bgcolor=ft.Colors.SECONDARY_CONTAINER))
    if c.promoted:
        out.append(small(f"Promoted this season: {', '.join(c.promoted)}. The model has little on them yet, "
                         "so their ratings start below average and are less certain.", size=11))
    return ft.Column(out, spacing=10, tight=True)


# ------------------------------------------------------------------------------- match list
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


def summary_strip(cards: list["predict.Card"], now: datetime) -> ft.Control:
    n_flag = sum(flagged(c) for c in cards)
    upcoming = [c for c in cards if c.time and kickoff(c) > now]
    items = [chip(ft.Icons.SPORTS_SOCCER, f"{len(cards)} match{'es' if len(cards) != 1 else ''}", TILE_BG)]
    if n_flag:
        items.append(chip(ft.Icons.WARNING_AMBER_ROUNDED, f"{n_flag} to check",
                          ft.Colors.with_opacity(0.18, WARN_C), icon_color=WARN_C))
    if upcoming:
        nxt = min(upcoming, key=kickoff)
        items.append(chip(ft.Icons.SCHEDULE, f"Next kick-off {kickoff(nxt).strftime('%a %H:%M')}", TILE_BG))
    return ft.Row(items, spacing=6, run_spacing=6, wrap=True)


def matches_list(cards: list["predict.Card"], sort: str, now: datetime, on_open=None) -> list[ft.Control]:
    out: list[ft.Control] = [summary_strip(cards, now)]
    if sort != "time":
        return out + [ft.ResponsiveRow([card_view(c, now, True, on_open) for c in cards], spacing=8, run_spacing=8)]
    days: dict = {}
    for c in cards:
        days.setdefault(kickoff(c).date(), []).append(c)
    for d, group in days.items():
        out.append(ft.Text(d.strftime("%A %d %B"), size=14, weight=ft.FontWeight.BOLD))
        out.append(ft.ResponsiveRow([card_view(c, now, False, on_open) for c in group], spacing=8, run_spacing=8))
    return out


# ------------------------------------------------------------------------------ track record
def _section(title: str, rows: list[ft.Control]) -> ft.Control:
    return ft.Card(content=ft.Container(padding=16, content=ft.Column(
        [ft.Text(title, size=15, weight=ft.FontWeight.BOLD), *rows], spacing=8)))


def stat_tile(label: str, value: str, sub: str, icon=None) -> ft.Control:
    head = [small(label)] if icon is None else [ft.Row([ft.Icon(icon, size=16, color=MUTED), small(label)],
                                                       spacing=6, tight=True)]
    return ft.Container(col={"xs": 6, "md": 3}, padding=14, border_radius=12, bgcolor=TILE_BG, content=ft.Column(
        [*head, ft.Text(value, size=24, weight=ft.FontWeight.W_600), small(sub, size=11)], spacing=2))


def stat_tiles(s: dict, source: str) -> ft.Control | None:
    vb, picks, dg = s["vs_book"], s["picks"], s.get("disagree") or {}
    if not s["settled"]:
        return None
    tiles = [stat_tile("Matches", f"{s['settled']:,}",
                       "test seasons 2020/21 on" if source == "backtest" else "settled so far",
                       ft.Icons.SPORTS_SOCCER)]
    if picks["n"]:
        tiles.append(stat_tile("Picks that came true", pct(picks["hit_rate"], 1),
                               f"the model claimed {pct(picks['claimed'], 1)}", ft.Icons.CHECK_CIRCLE_OUTLINE))
    if vb["n"]:
        tiles.append(stat_tile("Model error (RPS)", f"{vb['rps_model']:.4f}",
                               f"Bet365 {vb['rps_book']:.4f} · lower is better", ft.Icons.INSIGHTS))
    if dg.get("n"):
        tiles.append(stat_tile("Bet365 closer on big gaps", pct(1 - dg["model_closer"]),
                               f"{dg['n']:,} matches {record.GAP_FLAG * 100:.0f}+ points apart",
                               ft.Icons.WARNING_AMBER_ROUNDED))
    return ft.ResponsiveRow(tiles, spacing=8, run_spacing=8)


def legend() -> ft.Control:
    return ft.Row([dot(HOME_C, 10), small("Model said"), ft.Container(width=8), dot(ft.Colors.ON_SURFACE, 10),
                   small("Happened")], spacing=6, tight=True)


def _two_bars(said: float, happened: float) -> ft.Control:
    """Two thin bars on the same 0–100% scale: what the model said, what happened."""
    def bar(p, col):
        p = max(0.0, min(1.0, p))
        return ft.Stack([
            ft.Container(height=6, border_radius=3, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST),
            ft.Row([ft.Container(expand=max(int(p * 1000), 1), height=6, bgcolor=col, border_radius=3),
                    ft.Container(expand=max(int((1 - p) * 1000), 1), height=6)], spacing=0)])
    return ft.Column([bar(said, HOME_C), bar(happened, ft.Colors.ON_SURFACE)], spacing=3, expand=True)


def band_rows(bands: list[dict]) -> list[ft.Control]:
    out = []
    for b in bands:
        name = (f"below {b['hi'] * 100:.0f}%" if b["lo"] == 0 and b["hi"] >= 0.6
                else f"{b['lo'] * 100:.0f}–{min(b['hi'], 1) * 100:.0f}%")
        out.append(ft.Column([
            ft.Row([
                ft.Text(name, size=12, width=80, weight=ft.FontWeight.W_500),
                ft.Text(f"said {pct(b['said'])}", size=12, width=76),
                ft.Text(f"happened {pct(b['happened'])}", size=12, expand=True),
                small(f"{b['n']:,}×", size=11),
            ], spacing=6),
            ft.Row([_two_bars(b["said"], b["happened"])]),
        ], spacing=4))
    return out


def summary_sections(s: dict, source: str) -> list[ft.Control]:
    vb, picks = s["vs_book"], s["picks"]
    out: list[ft.Control] = []
    tiles = stat_tiles(s, source)
    if tiles:
        out.append(tiles)
    # 1. bookmaker comparison first
    if vb["n"]:
        better = vb["rps_model"] < vb["rps_book"]
        gap = abs(vb["rps_model"] - vb["rps_book"]) / vb["rps_book"]
        verdict = (f"Model more accurate than Bet365 by {gap:.1%}" if better
                   else f"Bet365 more accurate than the model by {gap:.1%}")
        out.append(_section("Model vs bookmaker", [
            ft.Row([ft.Icon(ft.Icons.CHECK_CIRCLE if better else ft.Icons.INFO_OUTLINE,
                            color=GOOD_C if better else BAD_C, size=18),
                    ft.Text(verdict, size=14, weight=ft.FontWeight.BOLD, expand=True)], spacing=8),
            ft.Text(f"Average error on home/draw/away (RPS, lower is better) over {vb['n']:,} matches: "
                    f"model {vb['rps_model']:.4f} · Bet365 {vb['rps_book']:.4f} (margin removed). "
                    f"The model was closer in {pct(vb['model_closer'])} of matches.", size=12),
        ]))
        dg = s.get("disagree") or {}
        if dg.get("n"):
            out.append(_section("When they disagree", [
                ft.Text(f"In {dg['n']:,} matches ({pct(dg['share'])}) the model and Bet365 differed by "
                        f"{record.GAP_FLAG * 100:.0f} points or more on the home win, draw or away win. "
                        f"Bet365 was closer in {pct(1 - dg['model_closer'])} of them "
                        f"(error: model {dg['rps_model']:.4f} · Bet365 {dg['rps_book']:.4f}).", size=12),
                small("So a big gap usually means the model is missing something – often team news – "
                      "rather than the bookmaker being wrong. The match cards mark these matches.", size=11),
            ]))
    else:
        out.append(_section("Model vs bookmaker", [small(
            "No settled matches with odds yet." if source == "live" else "No matches for this filter.")]))
    # 2. the picks
    if picks["n"]:
        out.append(_section("Picks", [
            ft.Text(f"{picks['hits']:,} of {picks['n']:,} came true ({pct(picks['hit_rate'], 1)}); "
                    f"the model claimed {pct(picks['claimed'], 1)} on average.", size=12),
            small("Picks are chosen to be likely (up to 80%), so a high hit rate is expected. "
                  "What matters is that 'said' and 'happened' match.", size=11),
            legend(), *band_rows(picks["bands"]),
        ]))
    # 3. calibration of every home/draw/away probability
    if s["calibration"]:
        out.append(_section("Do the percentages come true?", [
            small("Every home, draw and away probability, grouped by what the model said.", size=11),
            legend(), *band_rows(s["calibration"]),
        ]))
    return out


def record_row(r: dict) -> ft.Control:
    icon, col = ((ft.Icons.SCHEDULE, MUTED) if r["hit"] is None else
                 ((ft.Icons.CHECK_CIRCLE, GOOD_C) if r["hit"] else (ft.Icons.CANCEL, BAD_C)))
    score = f"{int(r['fthg'])}–{int(r['ftag'])}" if r["fthg"] is not None else "–"
    probs = (f"H/D/A {pct(r['pH'])}/{pct(r['pD'])}/{pct(r['pA'])}" if r["pH"] is not None else "")
    ver = (f" · saved by v{r['v']}" if r.get("v") else " · saved by an older version" if r.get("source") == "live" else "")
    ver += " · early result" if r.get("provisional") else ""
    return ft.Container(padding=ft.Padding.symmetric(horizontal=4, vertical=6), content=ft.Row([
        ft.Icon(icon, color=col, size=20, tooltip="came true" if r["hit"] else "did not" if r["hit"] is False
                else "not played yet"),
        ft.Column([
            ft.Text(f"{r['home']} v {r['away']}", size=13, weight=ft.FontWeight.W_500),
            small(f"{r['date']} · {LEAGUE_NAMES.get(r['league'], r['league'])} · "
                  f"pick {record.pick_label(r)} {pct(r['pick_p'])}" + (f" · {probs}" if probs else "") + ver,
                  size=11),
        ], spacing=1, expand=True),
        ft.Container(ft.Text(score, size=13, weight=ft.FontWeight.W_600), border_radius=8, bgcolor=TILE_BG,
                     padding=ft.Padding.symmetric(horizontal=10, vertical=4)),
    ], vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=10))


# ------------------------------------------------------------------------------------- app
def main(page: ft.Page) -> None:
    page.title = "Football model"
    page.theme_mode = ft.ThemeMode.SYSTEM
    page.theme = ft.Theme(color_scheme_seed=SEED)
    page.dark_theme = ft.Theme(color_scheme_seed=SEED)
    page.padding = 0
    st = {"tab": 0, "day": "today", "league": "all", "sort": "time",
          "src": "backtest", "rleague": "all", "period": "all", "version": "all", "show": "all",
          "limit": PAGE_SIZE, "wide": None}
    cards_by_league: dict = {}
    rec_cache: dict = {}
    lock = threading.Lock()

    status = small("")
    busy = ft.ProgressRing(width=16, height=16, visible=False)
    body = ft.ListView(expand=True, spacing=10, padding=ft.Padding.only(bottom=16))

    def league_options(all_label: str) -> list:
        return [ft.DropdownOption(key="all", text=all_label)] + [
            ft.DropdownOption(key=k, text=v) for k, v in LEAGUE_NAMES.items()]

    def open_detail(c: "predict.Card") -> None:
        dlg = ft.AlertDialog(
            title=ft.Text(f"{c.home} v {c.away}", size=18, weight=ft.FontWeight.BOLD),
            content=ft.Container(detail_view(c), width=520),
            actions=[ft.TextButton("Close", on_click=lambda e: page.pop_dialog())], scrollable=True)
        page.show_dialog(dlg)

    # ---------------------------------------------------------------- matches screen
    def on_day(e) -> None:
        st["day"] = e.control.selected[0]
        render(top=True)

    def on_league(e) -> None:
        st["league"] = e.control.value
        render(top=True)

    def on_sort(e) -> None:
        st["sort"] = e.control.value
        render(top=True)

    day_seg = ft.SegmentedButton(
        selected=[st["day"]], show_selected_icon=False, on_change=on_day,
        segments=[ft.Segment(value="today", label="Today"), ft.Segment(value="tomorrow", label="Tomorrow"),
                  ft.Segment(value="week", label="7 days")])
    league_dd = ft.Dropdown(value="all", dense=True, width=170, on_select=on_league,
                            options=league_options("All leagues"))
    sort_dd = ft.Dropdown(value="time", dense=True, width=190, on_select=on_sort, options=[
        ft.DropdownOption(key="time", text="By kick-off"),
        ft.DropdownOption(key="favourite", text="Favourite first"),
        ft.DropdownOption(key="gap", text="Biggest gap vs Bet365")])
    matches_bar = ft.Row([day_seg, league_dd, sort_dd], spacing=8, run_spacing=8, wrap=True)

    def render_matches() -> None:
        now = datetime.now()
        cards = select_cards(cards_by_league, st["day"], st["league"], st["sort"], now)
        if cards:
            body.controls = matches_list(cards, st["sort"], now, open_detail)
        elif not cards_by_league:
            body.controls = [small("Loading matches…", size=14)]
        else:
            nxt = select_cards(cards_by_league, "week", st["league"], "time", now)
            hint = (f" Next: {nxt[0].home} v {nxt[0].away}, {kickoff(nxt[0]).strftime('%a %d %b %H:%M')}."
                    if nxt else "")
            body.controls = [small("No matches for this filter." + hint, size=14)]

    # ----------------------------------------------------------- track record screen
    def rec_rows() -> list[dict]:
        if st["src"] not in rec_cache or st["src"] == "live":
            rec_cache[st["src"]] = record.load_backtest() if st["src"] == "backtest" else record.load_shared_live()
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
            ft.DropdownOption(key=v, text=f"v{v}" if v != "old" else "Older versions")
            for v in record.versions(rec_rows())]

    def on_src(e) -> None:
        st["src"], st["period"], st["version"], st["limit"] = e.control.selected[0], "all", "all", PAGE_SIZE
        period_dd.options, period_dd.value = period_options(), "all"
        version_dd.visible = st["src"] == "live"
        version_dd.options, version_dd.value = (version_options() if version_dd.visible else []), "all"
        render(top=True)

    def on_version(e) -> None:
        st["version"], st["limit"] = e.control.value, PAGE_SIZE
        render(top=True)

    def on_rleague(e) -> None:
        st["rleague"], st["limit"] = e.control.value, PAGE_SIZE
        render(top=True)

    def on_period(e) -> None:
        st["period"], st["limit"] = e.control.value, PAGE_SIZE
        render(top=True)

    def on_show(e) -> None:
        st["show"], st["limit"] = e.control.selected[0], PAGE_SIZE
        render()

    def more(e) -> None:
        st["limit"] += PAGE_SIZE
        render()

    src_seg = ft.SegmentedButton(
        selected=["backtest"], show_selected_icon=False, on_change=on_src,
        segments=[ft.Segment(value="backtest", label="Backtest"),
                  ft.Segment(value="live", label="Live")])
    rleague_dd = ft.Dropdown(value="all", dense=True, width=170, on_select=on_rleague,
                             options=league_options("All leagues"))
    period_dd = ft.Dropdown(value="all", dense=True, width=170, on_select=on_period, options=[])
    version_dd = ft.Dropdown(value="all", dense=True, width=170, on_select=on_version, options=[],
                             visible=False)
    show_seg = ft.SegmentedButton(
        selected=["all"], show_selected_icon=False, on_change=on_show,
        segments=[ft.Segment(value="all", label="All"), ft.Segment(value="hit", label="Came true"),
                  ft.Segment(value="miss", label="Did not")])
    record_bar = ft.Row([src_seg, rleague_dd, period_dd, version_dd], spacing=8, run_spacing=8, wrap=True)

    def render_record() -> None:
        rows = record.select(rec_rows(), st["rleague"], st["period"], version=st["version"])
        s = record.summarize(rows)
        if st["src"] == "backtest":
            intro = ("Backtest: each prediction was made by the full model using only data from before that "
                     "match, with the same settings and pick rule as this app. Seasons 2020/21 onward, "
                     "never used for tuning.")
        else:
            intro = ("Live: every match saved before kick-off by the scheduled job on GitHub, a few times a "
                     "day, whether or not the app is open, then checked against the results. The same "
                     "record on every device. Results marked 'early' come from football-data.org minutes "
                     "after the match and are confirmed by football-data.co.uk a few days later.")
        listed = sorted((r for r in rows if st["show"] == "all" or
                         (r["hit"] is not None and r["hit"] == (st["show"] == "hit"))),
                        key=lambda r: (r["date"], r["home"]), reverse=True)
        controls: list[ft.Control] = [small(intro, size=11), *summary_sections(s, st["src"]),
                                      ft.Row([ft.Text(f"Matches ({len(listed):,})", size=15,
                                                      weight=ft.FontWeight.BOLD), show_seg],
                                             alignment=ft.MainAxisAlignment.SPACE_BETWEEN, wrap=True)]
        controls += [record_row(r) for r in listed[:st["limit"]]]
        if len(listed) > st["limit"]:
            controls.append(ft.TextButton(content=f"Show {min(PAGE_SIZE, len(listed) - st['limit'])} more",
                                          on_click=more))
        if not rows and st["src"] == "live":
            controls.append(small("Nothing saved yet. The app saves its predictions every time it updates "
                                  "before kick-off.", size=13))
        body.controls = controls

    # ---------------------------------------------------------------- shell
    def on_tab(e) -> None:
        st["tab"] = int(e.control.selected_index)
        rail.selected_index = navbar.selected_index = st["tab"]
        if st["tab"] == 1 and not period_dd.options:
            period_dd.options = period_options()
        render(top=True)

    title = ft.Text("Matches", size=22, weight=ft.FontWeight.BOLD)
    top = ft.Row([title, ft.Container(expand=True), busy,
                  ft.IconButton(icon=ft.Icons.REFRESH, tooltip="Download the latest data",
                                on_click=lambda e: page.run_thread(refresh, True))],
                 vertical_alignment=ft.CrossAxisAlignment.CENTER)
    bar = ft.Column([matches_bar], spacing=0)
    content = ft.Container(expand=True, padding=ft.Padding.only(left=16, right=16, top=12),
                           content=ft.Column([top, bar, status, body], spacing=10, expand=True))
    rail = ft.NavigationRail(
        selected_index=0, label_type=ft.NavigationRailLabelType.ALL, on_change=on_tab, visible=False,
        leading=ft.Container(ft.Icon(ft.Icons.SPORTS_SOCCER, size=28), padding=ft.Padding.only(top=12, bottom=12)),
        destinations=[ft.NavigationRailDestination(icon=ft.Icons.SPORTS_SOCCER_OUTLINED,
                                                   selected_icon=ft.Icons.SPORTS_SOCCER, label="Matches"),
                      ft.NavigationRailDestination(icon=ft.Icons.INSIGHTS_OUTLINED,
                                                   selected_icon=ft.Icons.INSIGHTS, label="Track record")])
    divider = ft.VerticalDivider(width=1, visible=False)
    navbar = ft.NavigationBar(selected_index=0, on_change=on_tab, destinations=[
        ft.NavigationBarDestination(icon=ft.Icons.SPORTS_SOCCER_OUTLINED, selected_icon=ft.Icons.SPORTS_SOCCER,
                                    label="Matches"),
        ft.NavigationBarDestination(icon=ft.Icons.INSIGHTS_OUTLINED, selected_icon=ft.Icons.INSIGHTS,
                                    label="Track record")])

    def layout() -> None:
        """Side rail on a wide window, bottom bar on a phone; only acts when the breakpoint changes."""
        wide = (getattr(page, "width", None) or 0) >= WIDE
        if wide == st["wide"]:
            return
        st["wide"] = wide
        rail.visible = divider.visible = wide
        page.navigation_bar = None if wide else navbar

    def render(top: bool = False) -> None:
        """Redraw the current screen; top=True after a view or filter change, so it starts at the top."""
        try:
            layout()
            if st["tab"] == 0:
                title.value, bar.controls = "Matches", [matches_bar]
                render_matches()
            else:
                title.value, bar.controls = "Track record", [record_bar]
                render_record()
        except Exception:  # show the error instead of a blank screen
            body.controls = [ft.Text(traceback.format_exc(), size=10, selectable=True)]
        page.update()
        if top and hasattr(page, "run_task"):
            page.run_task(body.scroll_to, offset=0)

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
                    cards_by_league[lg] = predict.build_cards(lg, today, log=False)
                except Exception as e:
                    failed[lg] = errors.get(lg, e)
                if st["tab"] == 0:
                    render()
            try:   # the one live record, kept on GitHub by the scheduled job
                record.fetch_shared_live()
            except Exception as e:
                failed["live"] = e
            rec_cache.pop("live", None)
            msg = f"Updated {datetime.now().strftime('%H:%M')} · v{VERSION}"
            if failed:
                first = next(iter(failed.values()))
                msg += (f" · could not update {', '.join(LEAGUE_NAMES.get(k, 'the live record') for k in failed)}"
                        f"{' (showing saved data)' if any(k in cards_by_league for k in failed) else ''}: "
                        f"{str(first)[:160]}")
            status.value = msg
        except Exception as e:
            status.value = f"Could not update: {e}"
        finally:
            busy.visible = False
            lock.release()
            render()

    page.on_resize = lambda e: render() if ((getattr(page, "width", None) or 0) >= WIDE) != st["wide"] else None
    page.data = {"body": body, "status": status, "navbar": navbar, "rail": rail, "src": src_seg}
    page.add(ft.Row([rail, divider, content], expand=True, spacing=0))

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
