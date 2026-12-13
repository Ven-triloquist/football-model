"""One scheduled run: save every upcoming match before kick-off, settle what has finished.

Run by .github/workflows/live-log.yml a few times a day, so predictions are saved whether or not
anyone opens the app:

    python -m fm.lite.scheduled --log live/pick_log.json --summary live/LIVE.md

The log has the same format as the app's own pick log (see predict.log_and_settle). Results come
from football-data.co.uk and, when FOOTBALL_DATA_ORG_KEY is set, earlier from football-data.org.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from . import data, fdorg, predict, record
from .version import VERSION

SURINAME = timezone(timedelta(hours=-3))
# The run times (UTC) in the order LIVE_LOG_RUNS_PER_DAY counts them; cron-job.org starts the job at the
# first five (see live-log.yml).
SCORE_DAYS = 3   # scores.json covers matches from this many days back
SLOTS = ["13:37", "17:37", "10:37", "05:37", "21:37", "15:37", "19:37", "01:37"]   # one minute: one cron-job.org job


def runs_per_day() -> int:
    """LIVE_LOG_RUNS_PER_DAY as the workflow passes it in: 0-8, default 5."""
    try:
        return max(0, min(len(SLOTS), int(os.environ.get("LIVE_LOG_RUNS_PER_DAY") or 5)))
    except ValueError:
        return 5


def schedule(n: int) -> dict:
    """The run times the app counts down to."""
    return {"runs_per_day": n, "slots_utc": sorted(SLOTS[:n])}


def run(log_file: Path, summary_file: Path | None, cache: Path, now: datetime | None = None,
        scores_file: Path | None = None, fetch=fdorg.matches) -> dict:
    now = now or datetime.now(timezone.utc)
    today = now.date()
    if log_file.exists():
        shutil.copyfile(log_file, cache / "pick_log.json")
    errors = data.prefetch(data.LEAGUES, today, cache=cache, force_current=True)
    built, played = {}, []
    for lg in data.LEAGUES:
        try:
            cards, _ = predict.build_cards(lg, today, cache=cache, now=now)
            built[lg] = len(cards)
        except Exception as e:
            built[lg] = f"error: {errors.get(lg, e)}"
            continue
        try:   # scores: the last few days' fixtures too, so a late match is not lost when the UTC date turns
            played += [SimpleNamespace(league=lg, date=f.date.isoformat(), time=f.odds.get("time", ""),
                                       home=f.home, away=f.away)
                       for f in data.load_fixtures(lg, today - timedelta(days=SCORE_DAYS), cache=cache)]
        except Exception:
            pass   # only fewer scores on the cards
    log = predict.load_log(cache)
    fetch = fdorg.once_per_league(today, fetch)
    early = fdorg.settle(log, today, fetch=fetch)
    score_stats: dict = {}
    final = fdorg.scores(played, now, fetch=fetch, days=SCORE_DAYS, stats=score_stats)
    if scores_file:
        scores_file.parent.mkdir(parents=True, exist_ok=True)
        scores_file.write_text(json.dumps({"updated": now.isoformat(timespec="minutes"),
                                           "schedule": schedule(runs_per_day()), "scores": final}, indent=1))
    (cache / "pick_log.json").write_text(json.dumps(log, indent=1))
    log_file.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cache / "pick_log.json", log_file)
    if summary_file:
        summary_file.write_text(summary(record.load_live(cache), now))
    return {"cards": built, "football-data.org": early if fdorg.api_key() else "no key",
            "scores": len(final), "scores by league": score_stats, "entries": len(log), "open": sum(e["hit"] is None for e in log.values())}


def _pct(x) -> str:
    return "–" if x is None else f"{x:.0%}"


def _goals(x) -> str:
    return "?" if x is None else f"{x:.0f}"


def summary(rows: list[dict], now: datetime) -> str:
    """A page to read on GitHub: the totals, the latest results and what is coming."""
    s = record.summarize(rows)
    pk, vb = s["picks"], s["vs_book"]
    local = now.astimezone(SURINAME)
    out = [f"# Live record",
           "",
           f"Updated {now:%a %d %b %H:%M} UTC ({local:%H:%M} Suriname) by the scheduled job, app model v{VERSION}.",
           "Every match is saved before kick-off and never changed after it. "
           "Results: football-data.org when available (provisional), football-data.co.uk final.",
           "",
           f"* Saved: {s['n']} matches, settled: {s['settled']}",
           f"* Picks that came true: {pk['hits']} of {pk['n']} ({_pct(pk['hit_rate'])}); "
           f"the model claimed {_pct(pk['claimed'])}" if pk["n"] else "* Picks: none settled yet",
           (f"* Home/draw/away error (RPS, lower is better): model {vb['rps_model']:.4f}, "
            f"Bet365 {vb['rps_book']:.4f} over {vb['n']} matches") if vb["n"] else "* Model vs Bet365: nothing settled yet",
           ""]
    done = sorted((r for r in rows if r["hit"] is not None), key=lambda r: (r["date"], r["home"]), reverse=True)
    if done:
        out += ["## Latest results", "", "| Date | Match | H / D / A | Pick | Score | |", "|---|---|---|---|---|---|"]
        for r in done[:40]:
            out.append(f"| {r['date']} | {r['home']} v {r['away']} | {_pct(r['pH'])} / {_pct(r['pD'])} / "
                       f"{_pct(r['pA'])} | {record.pick_label(r)} {_pct(r['pick_p'])} | "
                       f"{_goals(r['fthg'])}-{_goals(r['ftag'])} | {'✅' if r['hit'] else '❌'} |")
        out.append("")
    if pk["n"]:
        verdict = {"above": "more than claimed", "below": "less than claimed", "in line": "as claimed",
                   "few": f"too few to tell (under {record.FEW})"}
        out += ["## By pick type", "", "| Pick type | Picks | Came true | Claimed | |", "|---|---|---|---|---|"]
        for t in pk["types"]:
            out.append(f"| {t['label']} | {t['n']} | {t['hits']} ({_pct(t['hit_rate'])}) | {_pct(t['claimed'])} | "
                       f"{verdict[t['verdict']]} |")
        out.append("")
    todo = sorted((r for r in rows if r["hit"] is None), key=lambda r: (r["date"], r["home"]))
    if todo:
        out += ["## Saved, waiting for the result", "", "| Date | Match | H / D / A | Pick |", "|---|---|---|---|"]
        for r in todo[:60]:
            out.append(f"| {r['date']} | {r['home']} v {r['away']} | {_pct(r['pH'])} / {_pct(r['pD'])} / "
                       f"{_pct(r['pA'])} | {record.pick_label(r)} {_pct(r['pick_p'])} |")
        out.append("")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m fm.lite.scheduled")
    ap.add_argument("--log", required=True, type=Path)
    ap.add_argument("--summary", type=Path)
    ap.add_argument("--scores", type=Path, help="final scores of recent matches, for the match cards")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(a.log, a.summary, Path(tmp), scores_file=a.scores), indent=1))


if __name__ == "__main__":
    main()
