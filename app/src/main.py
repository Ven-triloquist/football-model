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
two or three columns of cards on a wide window. Look: a dark "matchday" theme with one colour per
league and per team, the Barlow typeface (bundled in assets/fonts, SIL Open Font License) and the
app icon from app/icon_svg.py. Played matches show their final score and whether the pick came true,
from the scores the scheduled job saves (record.load_scores).
"""
from __future__ import annotations

import asyncio
import functools
import sys
import threading
import traceback
import zlib
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import flet as ft

try:  # inside the built app the predictor is bundled as `fm_lite`
    from fm_lite import data, predict, record
    from fm_lite.version import VERSION
except ImportError:  # running from a repo checkout: `flet run app/src/main.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from fm.lite import data, predict, record
    from fm.lite.version import VERSION

# ---------------------------------------------------------------------------------- look
# Matchday night: deep navy, a bright pitch-green accent, one colour per league and per team.
BG, SURF, SURF2, LINE = "#0B1220", "#131C2E", "#1B2740", "#2A3654"
TEXT, MUTED = "#EEF2FA", "#93A0BA"
ACCENT, CYAN, VIOLET = "#2EE59D", "#22D3EE", "#A855F7"
# Data colours: home / draw / away (checked for colour-blind separation on the navy cards; grey midpoint).
HOME_C, DRAW_C, AWAY_C = "#3B9BFF", "#8A97AD", "#EE7429"
# Status colours, always paired with an icon and a label.
GOOD_C, BAD_C, WARN_C, LIVE_C = "#2EE59D", "#FF5470", "#FFC53D", "#FF3B5C"
TILE_BG = SURF2
LEAGUE_C = {"premier_league": "#A855F7", "la_liga": "#FF7A1A", "bundesliga": "#FF4D6D", "serie_a": "#3B82F6",
            "ligue_1": "#22D3EE", "primeira_liga": "#22C55E", "eredivisie": "#F5B70A"}
TEAM_C = ["#3B82F6", "#EF4444", "#10B981", "#F59E0B", "#8B5CF6", "#EC4899", "#06B6D4", "#F97316", "#84CC16",
          "#6366F1", "#14B8A6", "#E11D48"]
FONTS = {"Barlow": "fonts/Barlow-Regular.ttf", "Barlow Medium": "fonts/Barlow-Medium.ttf",
         "Barlow SemiBold": "fonts/Barlow-SemiBold.ttf", "Barlow Bold": "fonts/Barlow-Bold.ttf",
         "Display": "fonts/BarlowCondensed-Bold.ttf", "Display SemiBold": "fonts/BarlowCondensed-SemiBold.ttf"}
# Sequential blue ramp for the correct-score grid on a dark card: dark (unlikely) -> bright (likely);
# dark text from index 10 on.
RAMP = ["#16233d", "#1a2c4f", "#1d3563", "#213f78", "#24498c", "#2753a1", "#2a5eb6", "#2e69c9", "#3b78dc",
        "#5589e6", "#709cee", "#8cb1f4", "#a9c6f9"]
LEAGUE_NAMES = {k: v[1] for k, v in data.LEAGUES.items()}
PAGE_SIZE = 100
WIDE = 840                                          # window width (px) from which the side rail is used
CARD_COL = {"xs": 12, "md": 6, "xl": 4}
IN_PLAY = timedelta(minutes=125)                    # after kick-off, "live" until this long; then "result soon"
AUTO_FETCH = timedelta(minutes=12)                  # the open app fetches the job's new data this long after a run


def pct(p: float | None, digits: int = 0) -> str:
    return "–" if p is None else f"{p * 100:.{digits}f}%"


def kickoff(c: "predict.Card") -> datetime:
    """Local kick-off; matches without a time sort to the start of their (UK) day."""
    k = data.kickoff_local(date.fromisoformat(c.date), c.time)
    return k or datetime.fromisoformat(c.date)


def update_message(now: datetime, failed: dict, fixtures_saved: date | None, saved_shown: bool) -> str:
    """The status line after an update; it names every download that failed."""
    msg = f"Updated {now.strftime('%H:%M')} · v{VERSION}"
    if not failed:
        return msg
    names = [("the fixtures list" if k == "fixtures" else LEAGUE_NAMES.get(k, "the live record")) for k in failed]
    if {"fixtures", *data.LEAGUES} <= set(failed):   # nothing came through: one short line, not nine names
        names = ["any new data"]
    if "fixtures" in failed and fixtures_saved:
        shown = f" (using what was saved {fixtures_saved.strftime('%d %b')})"
    else:
        shown = " (showing saved data)" if saved_shown else ""
    first = next(iter(failed.values()))
    return f"{msg} · could not download {', '.join(names)}{shown}: {str(first)[:160]}"


def empty_message(upcoming: list, updating: bool, fixtures_failed: bool) -> str:
    """What the match list says when the chosen day has no matches."""
    if upcoming:
        c = upcoming[0]
        return f"No matches for this filter. Next: {c.home} v {c.away}, {kickoff(c).strftime('%a %d %b %H:%M')}."
    if updating:   # the saved cards may all be in the past: the download is still running
        return "Updating predictions…"
    if fixtures_failed:
        return ("No upcoming matches in the saved fixtures list, and a new one could not be downloaded "
                "(see the line above). Tap refresh to try again.")
    return "No matches in the next 7 days."


def initials(name: str) -> str:
    words = [w for w in name.replace("-", " ").split() if w[:1].isalpha()] or name.split()
    return (words[0][:2] if len(words) == 1 else words[0][0] + words[1][0]).upper()


def mix(a: str, b: str, t: float) -> str:
    """Solid colour: t of colour a over colour b."""
    pa, pb = ([int(x[i:i + 2], 16) for i in (1, 3, 5)] for x in (a, b))
    return "#%02x%02x%02x" % tuple(round(x * t + y * (1 - t)) for x, y in zip(pa, pb))


def league_color(lg: str) -> str:
    return LEAGUE_C.get(lg, ACCENT)


def team_color(name: str) -> str:
    return TEAM_C[zlib.crc32(name.encode("utf-8")) % len(TEAM_C)]


def txt(value: str, size: float = 14, fam: str = "Barlow", color=TEXT, **kw) -> ft.Text:
    return ft.Text(value, size=size, font_family=fam, color=color, **kw)


def display(value: str, size: float = 22, color=TEXT, fam: str = "Display", **kw) -> ft.Text:
    return ft.Text(value, size=size, font_family=fam, color=color, **kw)


def small(text: str, **kw) -> ft.Text:
    return ft.Text(text, size=kw.pop("size", 12), color=kw.pop("color", MUTED),
                   font_family=kw.pop("fam", "Barlow"), **kw)


def caps(text: str, color=MUTED, size: float = 11) -> ft.Text:
    return ft.Text(text.upper(), size=size, color=color, font_family="Barlow Bold",
                   style=ft.TextStyle(letter_spacing=1.1))


def dot(color: str, size: int = 8) -> ft.Control:
    return ft.Container(width=size, height=size, border_radius=size / 2, bgcolor=color)


def grad(*colors: str, begin=ft.Alignment.TOP_LEFT, end=ft.Alignment.BOTTOM_RIGHT, stops=None) -> ft.LinearGradient:
    return ft.LinearGradient(begin=begin, end=end, colors=list(colors), stops=stops)


def chip(icon, text: str, bg=None, icon_color=None, color=TEXT, gradient=None) -> ft.Control:
    return ft.Container(
        content=ft.Row([ft.Icon(icon, size=16, color=icon_color or color),
                        ft.Text(text, size=13, color=color, font_family="Barlow SemiBold")], spacing=6, tight=True),
        padding=ft.Padding.symmetric(horizontal=12, vertical=7), border_radius=20, bgcolor=bg, gradient=gradient)


def tint_chip(icon, text: str, col: str) -> ft.Control:
    return chip(icon, text, ft.Colors.with_opacity(0.16, col), icon_color=col)


# ------------------------------------------------------------------------- next data update
def next_run(schedule: dict | None, now: datetime) -> datetime | None:
    """The scheduled job's next run (UTC) after `now` (aware), from the times it saved; None if unknown."""
    times = sorted((schedule or {}).get("slots_utc") or [])
    for day in (0, 1):
        for t in times:
            try:
                h, m = (int(x) for x in t.split(":"))
            except ValueError:
                continue
            at = datetime.combine(now.date() + timedelta(days=day), time(h, m), tzinfo=timezone.utc)
            if at > now:
                return at
    return None


def countdown(nxt: datetime, now: datetime) -> str:
    mins = max(1, -int(-(nxt - now).total_seconds() // 60))   # whole minutes, rounded up
    h, m = divmod(mins, 60)
    left = f"{h}h {m:02d}m" if h else f"{m} min"
    return f"Next update ~{nxt.astimezone().strftime('%H:%M')} · in {left}"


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
    segs = [ft.Container(expand=max(int(round(p * 1000)), 1), height=height, border_radius=height / 2,
                         bgcolor=ft.Colors.with_opacity(opacity, col))
            for p, col in zip(ps, (HOME_C, DRAW_C, AWAY_C))]
    return ft.Row(segs, spacing=2, expand=True)


def compare_bars(c: "predict.Card", book: list[float] | None) -> ft.Control:
    rows = [ft.Row([ft.Container(caps("Model", size=10), width=50),
                    stacked_bar([c.p_home, c.p_draw, c.p_away], 12)], spacing=6)]
    if book:
        rows.append(ft.Row([ft.Container(caps("Bet365", size=10), width=50), stacked_bar(book, 6, 0.45)],
                           spacing=6))
    return ft.Column(rows, spacing=5)


def outcome_cols(c: "predict.Card", book: list[float] | None) -> ft.Control:
    ps = (c.p_home, c.p_draw, c.p_away)
    fav = ps.index(max(ps))
    cols = []
    for i, (label, p, col) in enumerate(((c.home, c.p_home, HOME_C), ("Draw", c.p_draw, DRAW_C),
                                         (c.away, c.p_away, AWAY_C))):
        align = (ft.CrossAxisAlignment.START, ft.CrossAxisAlignment.CENTER, ft.CrossAxisAlignment.END)[i]
        cols.append(ft.Column([
            ft.Row([dot(col), small(label, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)], spacing=5, tight=True),
            ft.Container(display(pct(p), 30 if i == fav else 24, color=TEXT if i == fav else "#C3CCDD"), height=38,
                         alignment=(ft.Alignment.BOTTOM_LEFT, ft.Alignment.BOTTOM_CENTER, ft.Alignment.BOTTOM_RIGHT)[i]),
            small(f"Bet365 {pct(book[i])}" if book else " ", size=11),
        ], spacing=0, horizontal_alignment=align, expand=True))
    return ft.Row(cols, spacing=8, vertical_alignment=ft.CrossAxisAlignment.START)


def badge(name: str, size: int = 36) -> ft.Control:
    col = team_color(name)
    return ft.Container(display(initials(name), size * 0.38, color="#ffffff"), width=size, height=size,
                        border_radius=size / 2, alignment=ft.Alignment.CENTER,
                        gradient=grad(mix(col, "#ffffff", 0.85), mix(col, BG, 0.7)),
                        border=ft.Border.all(2, ft.Colors.with_opacity(0.35, "#ffffff")))


def team_line(name: str, xg: float, goals: int | None = None, dim: bool = False) -> ft.Control:
    right = [display(str(goals), 34, color=MUTED if dim else TEXT)] if goals is not None else []
    return ft.Row([
        badge(name),
        ft.Column([display(name, 22, color=MUTED if dim else TEXT, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                   small(f"xG {xg:.2f}", size=11, tooltip="Expected goals")], spacing=0, expand=True),
        *right,
    ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER)


def pick_result(c: "predict.Card", score: dict | None) -> bool | None:
    """Did the pick come true? None without a (full and half-time) score."""
    if not score:
        return None
    try:
        return bool(predict.PICK_MARKETS[c.pick_key][1](int(score["fthg"]), int(score["ftag"]),
                                                       int(score["hthg"]), int(score["htag"])))
    except (KeyError, TypeError, ValueError):
        return None


def _status(c: "predict.Card", k: datetime, now: datetime | None, show_day: bool, score: dict | None) -> ft.Control:
    end = ft.CrossAxisAlignment.END
    if score:
        return ft.Column([chip(ft.Icons.SPORTS_SCORE, "Full time", ft.Colors.with_opacity(0.14, TEXT)),
                          small(k.strftime("%a %H:%M") if c.time else "", size=11)], spacing=2,
                         horizontal_alignment=end)
    started = now is not None and bool(c.time) and k <= now
    if started and now - k < IN_PLAY:
        return ft.Column([chip(ft.Icons.FIBER_MANUAL_RECORD, "Live", ft.Colors.with_opacity(0.18, LIVE_C),
                               icon_color=LIVE_C),
                          small(f"Kicked off {k:%H:%M}", size=11)], spacing=2, horizontal_alignment=end)
    if started:
        return ft.Column([chip(ft.Icons.HOURGLASS_BOTTOM, "Result soon", ft.Colors.with_opacity(0.10, TEXT),
                               icon_color=MUTED, color=MUTED),
                          small(f"Kicked off {k:%H:%M}", size=11)], spacing=2, horizontal_alignment=end)
    if not c.time:
        return display(k.strftime("%a %d %b"), 18)
    return ft.Column([display(k.strftime("%H:%M"), 26),
                      small(k.strftime("%a %d %b") if show_day else "Kick-off", size=11)], spacing=0,
                     horizontal_alignment=end)


def card_view(c: "predict.Card", now: datetime | None = None, show_day: bool = False,
              on_open=None, score: dict | None = None) -> ft.Control:
    k = kickoff(c)
    lc = league_color(c.league)
    book = card_book(c)
    head = ft.Row([
        ft.Container(ft.Row([dot(lc, 8), caps(LEAGUE_NAMES.get(c.league, c.league), color=lc)], spacing=6, tight=True),
                     bgcolor=ft.Colors.with_opacity(0.16, lc), border_radius=20,
                     padding=ft.Padding.symmetric(horizontal=10, vertical=5)),
        ft.Container(expand=True),
        _status(c, k, now, show_day, score),
    ], vertical_alignment=ft.CrossAxisAlignment.START)
    gh = ga = None
    if score:
        gh, ga = int(score["fthg"]), int(score["ftag"])
    res = pick_result(c, score)
    pick = f"{c.pick_label} · {pct(c.pick_p)}"
    if res is None:
        chips = [chip(ft.Icons.TRACK_CHANGES, f"Pick · {pick}", color=BG, gradient=grad(
            ACCENT, CYAN, begin=ft.Alignment.CENTER_LEFT, end=ft.Alignment.CENTER_RIGHT))]
    elif res:
        chips = [tint_chip(ft.Icons.CHECK_CIRCLE, f"Pick came true · {pick}", GOOD_C)]
    else:
        chips = [tint_chip(ft.Icons.CANCEL, f"Pick missed · {pick}", BAD_C)]
    g = card_gap(c)
    if g and abs(g[0]) >= record.GAP_FLAG:
        chips.append(tint_chip(ft.Icons.WARNING_AMBER_ROUNDED, "Check team news", WARN_C))
    if c.promoted:
        chips.append(tint_chip(ft.Icons.ROCKET_LAUNCH_OUTLINED, f"Promoted: {', '.join(c.promoted)}", VIOLET))
    rows = [
        head,
        team_line(c.home, c.xg_home, gh, dim=gh is not None and gh < ga),
        team_line(c.away, c.xg_away, ga, dim=ga is not None and ga < gh),
        compare_bars(c, book),
        outcome_cols(c, book),
        ft.Row(chips, spacing=6, run_spacing=6, wrap=True),
    ]
    if score and score.get("provisional"):
        rows.append(small("Early score from football-data.org; football-data.co.uk confirms it in a few days.",
                          size=11))
    return ft.Card(col=CARD_COL, elevation=0, bgcolor=ft.Colors.TRANSPARENT, margin=0,
                   shape=ft.RoundedRectangleBorder(radius=20), content=ft.Container(
        content=ft.Column(rows, spacing=12), padding=16, border_radius=20, ink=on_open is not None,
        gradient=grad(mix(lc, SURF, 0.30), SURF, SURF, stops=[0.0, 0.45, 1.0]),
        border=ft.Border.all(1, ft.Colors.with_opacity(0.30, lc)),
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
    return display(t, 19)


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
                ft.Text(f"{p * 100:.0f}" if p >= 0.005 else "", size=11, font_family="Barlow SemiBold",
                        color=BG if i >= 10 else "#ffffff"),
                width=cell_w, height=cell_h, bgcolor=RAMP[i], border_radius=4, alignment=ft.Alignment.CENTER,
                tooltip=f"{c.home} {x}–{y} {c.away}: {pct(p, 1)}"))
        rows.append(ft.Row(cells, spacing=2))
    return ft.Column([
        small(f"Rows: {c.home} goals · columns: {c.away} goals · numbers in %"),
        ft.Column(rows, spacing=2)], spacing=6)


def detail_view(c: "predict.Card") -> ft.Control:
    m, book = c.markets, card_book(c)
    lc = league_color(c.league)
    out: list[ft.Control] = [
        ft.Row([dot(lc, 8), caps(LEAGUE_NAMES.get(c.league, c.league), color=lc),
                small(kickoff(c).strftime('%A %d %B · %H:%M' if c.time else '%A %d %B'))], spacing=8, wrap=True),
        ft.Row([badge(c.home, 30), display(c.home, 18), small("v"), display(c.away, 18), badge(c.away, 30)],
               spacing=8, wrap=True),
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
    out.append(ft.Row([chip(ft.Icons.TRACK_CHANGES, f"Pick: {c.pick_label} · {pct(c.pick_p)}", color=BG,
                            gradient=grad(ACCENT, CYAN, begin=ft.Alignment.CENTER_LEFT,
                                          end=ft.Alignment.CENTER_RIGHT))]))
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


def summary_strip(cards: list["predict.Card"], now: datetime, scores: dict | None = None) -> ft.Control:
    n_flag = sum(flagged(c) for c in cards)
    upcoming = [c for c in cards if c.time and kickoff(c) > now]
    items = [tint_chip(ft.Icons.SPORTS_SOCCER, f"{len(cards)} match{'es' if len(cards) != 1 else ''}", ACCENT)]
    done = [r for c in cards if (r := pick_result(c, (scores or {}).get(score_key(c)))) is not None]
    if done:
        items.append(tint_chip(ft.Icons.CHECK_CIRCLE, f"Picks {sum(done)}/{len(done)} came true", GOOD_C))
    if n_flag:
        items.append(tint_chip(ft.Icons.WARNING_AMBER_ROUNDED, f"{n_flag} to check", WARN_C))
    if upcoming:
        nxt = min(upcoming, key=kickoff)
        items.append(tint_chip(ft.Icons.SCHEDULE, f"Next kick-off {kickoff(nxt).strftime('%a %H:%M')}", CYAN))
    return ft.Row(items, spacing=6, run_spacing=6, wrap=True)


def score_key(c: "predict.Card") -> tuple:
    return (c.league, c.date, c.home, c.away)


def day_header(d: date) -> ft.Control:
    return ft.Row([ft.Container(width=5, height=24, border_radius=3, gradient=grad(
        ACCENT, CYAN, begin=ft.Alignment.TOP_CENTER, end=ft.Alignment.BOTTOM_CENTER)),
                   display(d.strftime("%A %d %B"), 22)], spacing=10)


def matches_list(cards: list["predict.Card"], sort: str, now: datetime, on_open=None,
                 scores: dict | None = None) -> list[ft.Control]:
    scores = scores or {}
    out: list[ft.Control] = [summary_strip(cards, now, scores)]

    def view(c, show_day):
        return card_view(c, now, show_day, on_open, scores.get(score_key(c)))
    if sort != "time":
        return out + [ft.ResponsiveRow([view(c, True) for c in cards], spacing=10, run_spacing=10)]
    days: dict = {}
    for c in cards:
        days.setdefault(kickoff(c).date(), []).append(c)
    for d, group in days.items():
        out.append(day_header(d))
        out.append(ft.ResponsiveRow([view(c, False) for c in group], spacing=10, run_spacing=10))
    return out


# ------------------------------------------------------------------------------ track record
def _section(title: str, rows: list[ft.Control]) -> ft.Control:
    return ft.Card(elevation=0, bgcolor=SURF, margin=0, shape=ft.RoundedRectangleBorder(radius=18),
                   content=ft.Container(padding=18, border_radius=18, border=ft.Border.all(1, LINE),
                                        content=ft.Column([display(title, 21), *rows], spacing=10)))


def stat_tile(label: str, value: str, sub: str, icon=None, color: str = ACCENT) -> ft.Control:
    head = ft.Row([ft.Container(ft.Icon(icon or ft.Icons.INSIGHTS, size=16, color=color), width=28, height=28,
                                border_radius=14, alignment=ft.Alignment.CENTER,
                                bgcolor=ft.Colors.with_opacity(0.18, color)),
                   small(label, expand=True)], spacing=8)
    return ft.Container(col={"xs": 6, "md": 3}, padding=16, border_radius=18,
                        gradient=grad(mix(color, SURF, 0.30), SURF, stops=[0.0, 0.8]),
                        border=ft.Border.all(1, ft.Colors.with_opacity(0.35, color)),
                        content=ft.Column([head, display(value, 34), small(sub, size=11)], spacing=2))


def stat_tiles(s: dict, source: str) -> ft.Control | None:
    vb, picks, dg = s["vs_book"], s["picks"], s.get("disagree") or {}
    if not s["settled"]:
        return None
    tiles = [stat_tile("Matches", f"{s['settled']:,}",
                       "test seasons 2020/21 on" if source == "backtest" else "settled so far",
                       ft.Icons.SPORTS_SOCCER, ACCENT)]
    if picks["n"]:
        tiles.append(stat_tile("Picks that came true", pct(picks["hit_rate"], 1),
                               f"the model claimed {pct(picks['claimed'], 1)}", ft.Icons.CHECK_CIRCLE_OUTLINE, CYAN))
    if vb["n"]:
        tiles.append(stat_tile("Model error (RPS)", f"{vb['rps_model']:.4f}",
                               f"Bet365 {vb['rps_book']:.4f} · lower is better", ft.Icons.INSIGHTS, VIOLET))
    if dg.get("n"):
        tiles.append(stat_tile("Bet365 closer on big gaps", pct(1 - dg["model_closer"]),
                               f"{dg['n']:,} matches {record.GAP_FLAG * 100:.0f}+ points apart",
                               ft.Icons.WARNING_AMBER_ROUNDED, WARN_C))
    return ft.ResponsiveRow(tiles, spacing=10, run_spacing=10)


def legend() -> ft.Control:
    return ft.Row([dot(CYAN, 10), small("Model said"), ft.Container(width=8), dot(TEXT, 10),
                   small("Happened")], spacing=6, tight=True)


def _two_bars(said: float, happened: float) -> ft.Control:
    """Two thin bars on the same 0–100% scale: what the model said, what happened."""
    def bar(p, col):
        p = max(0.0, min(1.0, p))
        return ft.Stack([
            ft.Container(height=6, border_radius=3, bgcolor=LINE),
            ft.Row([ft.Container(expand=max(int(p * 1000), 1), height=6, bgcolor=col, border_radius=3),
                    ft.Container(expand=max(int((1 - p) * 1000), 1), height=6)], spacing=0)])
    return ft.Column([bar(said, CYAN), bar(happened, TEXT)], spacing=3, expand=True)


def band_rows(bands: list[dict]) -> list[ft.Control]:
    out = []
    for b in bands:
        name = (f"below {b['hi'] * 100:.0f}%" if b["lo"] == 0 and b["hi"] >= 0.6
                else f"{b['lo'] * 100:.0f}–{min(b['hi'], 1) * 100:.0f}%")
        out.append(ft.Column([
            ft.Row([
                txt(name, 13, "Barlow SemiBold", width=80),
                txt(f"said {pct(b['said'])}", 13, color=CYAN, width=80),
                txt(f"happened {pct(b['happened'])}", 13, expand=True),
                small(f"{b['n']:,}×", size=11),
            ], spacing=6),
            ft.Row([_two_bars(b["said"], b["happened"])]),
        ], spacing=4))
    return out


TYPE_VERDICT = {   # verdict -> (chip text, colour)
    "above": ("comes true more than claimed", GOOD_C), "below": ("comes true less than claimed", BAD_C),
    "in line": ("as claimed", CYAN), "few": ("too few to tell", MUTED)}


def type_rows(types: list[dict]) -> list[ft.Control]:
    out = []
    for t in types:
        word, col = TYPE_VERDICT[t["verdict"]]
        out.append(ft.Column([
            ft.Row([txt(t["label"], 13, "Barlow SemiBold", expand=True),
                    small(f"{t['hits']:,}/{t['n']:,}", size=11)], spacing=6),
            ft.Row([txt(f"said {pct(t['claimed'])}", 13, color=CYAN, width=80),
                    txt(f"happened {pct(t['hit_rate'])}", 13, width=110),
                    ft.Container(content=small(word, size=11, color=col), expand=True)], spacing=6),
            ft.Row([_two_bars(t["claimed"], t["hit_rate"])]),
        ], spacing=4, opacity=0.6 if t["verdict"] == "few" else 1))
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
                            color=GOOD_C if better else BAD_C, size=20),
                    txt(verdict, 16, "Barlow Bold", expand=True)], spacing=8),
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
        if picks.get("types"):
            out.append(_section("By pick type", [
                small("Each type is only picked when it is the likeliest market up to 80%, so their hit rates "
                      "look alike by design. What tells you something is a type coming true more or less often "
                      "than the model said; that is only called when the gap is bigger than luck explains "
                      f"(95%), and types with fewer than {record.FEW} picks are greyed out.", size=11),
                legend(), *type_rows(picks["types"]),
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
                 ((ft.Icons.CHECK_ROUNDED, GOOD_C) if r["hit"] else (ft.Icons.CLOSE_ROUNDED, BAD_C)))
    score = f"{int(r['fthg'])}–{int(r['ftag'])}" if r["fthg"] is not None else "–"
    probs = (f"H/D/A {pct(r['pH'])}/{pct(r['pD'])}/{pct(r['pA'])}" if r["pH"] is not None else "")
    ver = (f" · saved by v{r['v']}" if r.get("v") else " · saved by an older version" if r.get("source") == "live" else "")
    ver += " · early result" if r.get("provisional") else ""
    lc = league_color(r["league"])
    return ft.Container(
        padding=ft.Padding.symmetric(horizontal=12, vertical=10), border_radius=14, bgcolor=SURF,
        border=ft.Border.only(left=ft.BorderSide(3, lc)),
        content=ft.Row([
            ft.Container(ft.Icon(icon, color=col, size=18), width=32, height=32, border_radius=16,
                         alignment=ft.Alignment.CENTER, bgcolor=ft.Colors.with_opacity(0.16, col),
                         tooltip="came true" if r["hit"] else "did not" if r["hit"] is False else "not played yet"),
            ft.Column([
                txt(f"{r['home']} v {r['away']}", 15, "Barlow SemiBold"),
                small(f"{r['date']} · {LEAGUE_NAMES.get(r['league'], r['league'])} · "
                      f"pick {record.pick_label(r)} {pct(r['pick_p'])}" + (f" · {probs}" if probs else "") + ver,
                      size=11),
            ], spacing=1, expand=True),
            ft.Container(display(score, 18), border_radius=10, padding=ft.Padding.symmetric(horizontal=12, vertical=4),
                         bgcolor=ft.Colors.with_opacity(0.16, col) if r["hit"] is not None else SURF2),
        ], vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=12))


# ------------------------------------------------------------------------------------- app
def main(page: ft.Page) -> None:
    page.title = "Football model"
    page.fonts = FONTS
    page.theme_mode = ft.ThemeMode.DARK
    page.theme = page.dark_theme = ft.Theme(
        font_family="Barlow", scaffold_bgcolor=BG, card_bgcolor=SURF, divider_color=LINE, canvas_color=SURF,
        color_scheme=ft.ColorScheme(
            primary=ACCENT, on_primary=BG, secondary=CYAN, on_secondary=BG,
            secondary_container=mix(ACCENT, SURF, 0.25), on_secondary_container=TEXT,
            surface=BG, on_surface=TEXT, on_surface_variant=MUTED, surface_container_lowest=BG,
            surface_container_low=SURF, surface_container=SURF, surface_container_high=SURF2,
            surface_container_highest=LINE, outline=LINE, outline_variant=LINE))
    page.bgcolor = BG
    page.padding = 0
    st = {"tab": 0, "day": "today", "league": "all", "sort": "time",
          "src": "backtest", "rleague": "all", "period": "all", "version": "all", "show": "all",
          "limit": PAGE_SIZE, "wide": None}
    cards_by_league: dict = {}
    rec_cache: dict = {}
    scores: dict = {}
    st["schedule"], st["auto_at"] = None, None
    lock = threading.Lock()

    status = small("")
    upd_text = ft.Text("", size=12, color=CYAN, font_family="Barlow SemiBold")
    upd_chip = ft.Container(
        ft.Row([ft.Icon(ft.Icons.UPDATE, size=15, color=CYAN), upd_text], spacing=6, tight=True),
        bgcolor=ft.Colors.with_opacity(0.14, CYAN), border_radius=20, visible=False,
        padding=ft.Padding.symmetric(horizontal=10, vertical=5),
        tooltip="When the job on GitHub next saves new matches and scores. GitHub sometimes starts it a few "
                "minutes late; while the app is open it fetches the new data by itself shortly after.")
    busy = ft.ProgressRing(width=16, height=16, visible=False)
    body = ft.ListView(expand=True, spacing=10, padding=ft.Padding.only(bottom=16))

    def league_options(all_label: str) -> list:
        return [ft.DropdownOption(key="all", text=all_label)] + [
            ft.DropdownOption(key=k, text=v) for k, v in LEAGUE_NAMES.items()]

    def open_detail(c: "predict.Card") -> None:
        dlg = ft.AlertDialog(
            bgcolor=SURF, shape=ft.RoundedRectangleBorder(radius=22),
            title=display(f"{c.home} v {c.away}", 24),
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

    seg_style = ft.ButtonStyle(
        bgcolor={ft.ControlState.SELECTED: ACCENT, ft.ControlState.DEFAULT: SURF},
        color={ft.ControlState.SELECTED: BG, ft.ControlState.DEFAULT: TEXT},
        side=ft.BorderSide(1, LINE), text_style=ft.TextStyle(font_family="Barlow SemiBold", size=14))

    def dropdown(value: str, width: int, on_select, options: list, **kw) -> ft.Dropdown:
        return ft.Dropdown(value=value, dense=True, width=width, on_select=on_select, options=options,
                           filled=True, fill_color=SURF, border_color=LINE, focused_border_color=ACCENT,
                           border_radius=14, text_style=ft.TextStyle(font_family="Barlow Medium", size=14,
                                                                     color=TEXT), **kw)

    day_seg = ft.SegmentedButton(
        selected=[st["day"]], show_selected_icon=False, on_change=on_day, style=seg_style,
        segments=[ft.Segment(value="today", label="Today"), ft.Segment(value="tomorrow", label="Tomorrow"),
                  ft.Segment(value="week", label="7 days")])
    league_dd = dropdown("all", 170, on_league, league_options("All leagues"))
    sort_dd = dropdown("time", 200, on_sort, [
        ft.DropdownOption(key="time", text="By kick-off"),
        ft.DropdownOption(key="favourite", text="Favourite first"),
        ft.DropdownOption(key="gap", text="Biggest gap vs Bet365")])
    matches_bar = ft.Row([day_seg, league_dd, sort_dd], spacing=8, run_spacing=8, wrap=True)

    def render_matches() -> None:
        now = datetime.now()
        cards = select_cards(cards_by_league, st["day"], st["league"], st["sort"], now)
        if cards:
            body.controls = matches_list(cards, st["sort"], now, open_detail, scores)
        elif not cards_by_league:
            body.controls = [small("Loading matches…", size=14)]
        else:
            nxt = select_cards(cards_by_league, "week", st["league"], "time", now)
            body.controls = [small(empty_message(nxt, lock.locked() or not st.get("refreshed"), st.get("fixtures_failed", False)), size=14)]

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
        selected=["backtest"], show_selected_icon=False, on_change=on_src, style=seg_style,
        segments=[ft.Segment(value="backtest", label="Backtest"),
                  ft.Segment(value="live", label="Live")])
    rleague_dd = dropdown("all", 170, on_rleague, league_options("All leagues"))
    period_dd = dropdown("all", 170, on_period, [])
    version_dd = dropdown("all", 170, on_version, [], visible=False)
    show_seg = ft.SegmentedButton(
        selected=["all"], show_selected_icon=False, on_change=on_show, style=seg_style,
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
                                      ft.Row([display(f"Matches ({len(listed):,})", 21), show_seg],
                                             alignment=ft.MainAxisAlignment.SPACE_BETWEEN, wrap=True)]
        controls += [record_row(r) for r in listed[:st["limit"]]]
        if len(listed) > st["limit"]:
            controls.append(ft.TextButton(content=f"Show {min(PAGE_SIZE, len(listed) - st['limit'])} more",
                                          on_click=more))
        if not rows and st["src"] == "live":
            controls.append(small("Nothing saved yet. The scheduled job on GitHub saves every match before "
                                  "kick-off; the app shows its record once it has downloaded it.", size=13))
        body.controls = controls

    # ---------------------------------------------------------------- shell
    def on_tab(e) -> None:
        st["tab"] = int(e.control.selected_index)
        rail.selected_index = navbar.selected_index = st["tab"]
        if st["tab"] == 1 and not period_dd.options:
            period_dd.options = period_options()
        render(top=True)

    title = display("Matches", 32)
    top = ft.Row([ft.Image(src="icon.png", width=38, height=38), title, ft.Container(expand=True), busy,
                  ft.IconButton(icon=ft.Icons.REFRESH_ROUNDED, icon_color=TEXT, tooltip="Download the latest data",
                                bgcolor=SURF, on_click=lambda e: page.run_thread(refresh, True))],
                 spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER)
    bar = ft.Column([matches_bar], spacing=0)
    content = ft.Container(expand=True, padding=ft.Padding.only(left=16, right=16, top=12),
                           content=ft.Column([top, bar, ft.Row([ft.Container(status, expand=True), upd_chip],
                                                               vertical_alignment=ft.CrossAxisAlignment.CENTER),
                                              body], spacing=10, expand=True))
    rail = ft.NavigationRail(
        selected_index=0, label_type=ft.NavigationRailLabelType.ALL, on_change=on_tab, visible=False,
        bgcolor=SURF, indicator_color=ft.Colors.with_opacity(0.22, ACCENT),
        leading=ft.Container(ft.Image(src="icon.png", width=40, height=40), padding=ft.Padding.only(top=12, bottom=12)),
        destinations=[ft.NavigationRailDestination(icon=ft.Icons.SPORTS_SOCCER_OUTLINED,
                                                   selected_icon=ft.Icons.SPORTS_SOCCER, label="Matches"),
                      ft.NavigationRailDestination(icon=ft.Icons.INSIGHTS_OUTLINED,
                                                   selected_icon=ft.Icons.INSIGHTS, label="Track record")])
    divider = ft.VerticalDivider(width=1, visible=False, color=LINE)
    navbar = ft.NavigationBar(selected_index=0, on_change=on_tab, bgcolor=SURF,
                              indicator_color=ft.Colors.with_opacity(0.22, ACCENT), destinations=[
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
            tick()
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
            # a failed download is reported even when an older saved copy stands in for it
            failed = {k: e for k, e in errors.items() if k not in data.LEAGUES}
            for i, lg in enumerate(data.LEAGUES, 1):
                status.value = f"Updating predictions {i}/{len(data.LEAGUES)}: {LEAGUE_NAMES[lg]}…"
                page.update()
                try:
                    cards_by_league[lg] = predict.build_cards(lg, today, log=False)
                    if lg in errors:
                        failed[lg] = errors[lg]
                except Exception as e:
                    failed[lg] = errors.get(lg, e)
                if st["tab"] == 0:
                    render()
            try:   # the one live record, kept on GitHub by the scheduled job
                record.fetch_shared_live()
            except Exception as e:
                failed["live"] = e
            rec_cache.pop("live", None)
            try:   # final scores for the match cards; none yet is not an error
                record.fetch_scores()
            except Exception:
                pass
            load_scores()
            st["fixtures_failed"] = "fixtures" in failed
            status.value = update_message(datetime.now(), failed,
                                          data.saved_on(data.default_cache_dir() / "fixtures.csv"),
                                          any(k in cards_by_league for k in failed))
        except Exception as e:
            status.value = f"Could not update: {e}"
        finally:
            busy.visible = False
            st["refreshed"] = True   # until the first update ends, an empty list means "still updating"
            lock.release()
            render()

    page.on_resize = lambda e: render() if ((getattr(page, "width", None) or 0) >= WIDE) != st["wide"] else None
    page.data = {"body": body, "status": status, "navbar": navbar, "rail": rail, "src": src_seg, "next": upd_text}
    # SafeArea keeps the title clear of the phone's status bar
    page.add(ft.SafeArea(content=ft.Row([rail, divider, content], expand=True, spacing=0), expand=True))

    def load_scores() -> None:
        try:
            new = record.load_scores()
        except Exception:
            return
        scores.clear()
        scores.update(new)
        st["schedule"] = record.load_schedule()

    def tick(auto: bool = False) -> None:
        """Update the countdown; with auto=True also fetch the job's data once its run should be done."""
        now = datetime.now(timezone.utc)
        sch = st["schedule"]
        if sch is not None and not sch.get("runs_per_day"):
            upd_text.value, upd_chip.visible = "GitHub updates paused", True
            return
        nxt = next_run(sch, now)
        upd_chip.visible = nxt is not None
        if nxt is None:
            return
        upd_text.value = countdown(nxt, now)
        if auto and st["auto_at"] is not None and now >= st["auto_at"] and not lock.locked():
            st["auto_at"] = None
            page.run_thread(refresh)
        if st["auto_at"] is None:   # also covers a run that has just happened: its data may not be here yet
            st["auto_at"] = next_run(sch, now - AUTO_FETCH) + AUTO_FETCH

    async def ticker() -> None:
        while True:
            await asyncio.sleep(30)
            try:
                tick(auto=True)
                upd_chip.update()
            except Exception:
                pass

    # instant start: the last saved cards and scores, then update in the background
    load_scores()
    for lg in data.LEAGUES:
        c = predict.cached_cards(lg)
        if c:
            cards_by_league[lg] = c
    if cards_by_league:
        status.value = "Showing saved predictions while updating…"
    render()
    page.run_thread(refresh)
    if hasattr(page, "run_task"):
        page.run_task(ticker)


if __name__ == "__main__":
    ft.run(main, assets_dir="assets")
