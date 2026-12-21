"""Backfill engine (spec 11.3): at most `days_per_run` days per run, newest month first, resumable by day,
paused for `block_pause_hours` after any block."""

from __future__ import annotations

import datetime as dt
import time

from racepred.clock import london_date, now_utc
from racepred.config import cfg
from racepred.pipeline.ingest_results import ingest_results
from racepred.pipeline.pause import STATE_KEY, active_pause, with_stored_pause
from racepred.sources.rpscrape_runner import Scraper, get_scraper
from racepred.status import read_runs, recorded_run
from racepred.storage import Storage


def _month_str(d: dt.date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _prev_month(m: str) -> str:
    y, mo = map(int, m.split("-"))
    return f"{y - 1:04d}-12" if mo == 1 else f"{y:04d}-{mo - 1:02d}"


def _month_days(m: str, upto: dt.date | None = None) -> list[dt.date]:
    y, mo = map(int, m.split("-"))
    d = dt.date(y, mo, 1)
    out = []
    while d.month == mo:
        if upto is None or d <= upto:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _first_daily_month(storage: Storage) -> str:
    runs = read_runs(storage)
    if len(runs):
        daily = runs[runs["job"] == "daily"]
        if len(daily):
            first = daily["started_utc"].min()
            return _month_str(first.date())
    return _month_str(london_date())


def _month_end(m: str) -> dt.date:
    return _month_days(m)[-1]


def read_state(storage: Storage) -> dict:
    state = storage.read_json(STATE_KEY) or {}
    if "next_month" not in state:
        first = _prev_month(_first_daily_month(storage))
        state["next_month"] = first
        state.setdefault("start_month", first)
    state.setdefault("start_month", max([state["next_month"], *state.get("completed_months", [])]))
    state.setdefault("done", False)
    state.setdefault("completed_months", [])
    state.setdefault("failures", {})
    state.setdefault("resume_day", None)
    state.setdefault("last_run_utc", None)
    return state


def _save(storage: Storage, state: dict) -> None:
    storage.write_json(STATE_KEY, with_stored_pause(storage, state))


def runs_per_day() -> float:
    return 24.0 / float(cfg("backfill", "min_hours_between_runs"))


def backfill_progress(storage: Storage, now: dt.datetime | None = None) -> dict:
    """Days collected out of the days from history_start to the month before the first daily run."""
    raw = storage.read_json(STATE_KEY) or {}
    state = read_state(storage)
    start = dt.date.fromisoformat(cfg("history_start"))
    last = _month_end(state["start_month"])
    total = max((last - start).days + 1, 1)
    done_days = sum(len(_month_days(m)) for m in state["completed_months"] if m >= _month_str(start))
    if state.get("resume_day") and not state["done"]:
        done_days += (
            dt.date.fromisoformat(state["resume_day"]) - dt.date.fromisoformat(state["next_month"] + "-01")
        ).days
    done_days = total if state["done"] else min(done_days, total)
    per_day = int(cfg("backfill", "days_per_run")) * runs_per_day()
    remaining = total - done_days
    return {
        "started": bool(raw),
        "completed_days": done_days,
        "total_days": total,
        "completed": len(state["completed_months"]),
        "next_month": state["next_month"],
        "resume_day": state.get("resume_day"),
        "done": bool(state["done"]),
        "failures": state.get("failures", {}),
        "last_run_utc": state.get("last_run_utc"),
        "days_per_day": per_day,
        "days_to_finish": None if state["done"] else round(remaining / per_day, 1),
        "pause": active_pause(storage, now),
    }


def backfill_chunk(
    storage: Storage,
    scraper: Scraper | None = None,
    max_minutes: float | None = None,
    clock=time.monotonic,
    force: bool = False,
    now: dt.datetime | None = None,
) -> dict:
    """Scrape at most `days_per_run` days of history, newest month first, resumable by day.

    Not while a block pause is in force (`force` does not lift it). Without `force`, not within
    `min_hours_between_runs` of the last run, so Mac mode's 15 minute tick asks no more often than
    the GitHub schedule.
    """
    now = now or now_utc()
    state = read_state(storage)
    if state.get("done"):
        return {"status": "skipped", "message": "backfill done"}
    pause = active_pause(storage, now)
    if pause:
        return {
            "status": "paused",
            "message": f"paused after a block until {pause['paused_until_utc']}",
            **pause,
        }
    gap = dt.timedelta(hours=float(cfg("backfill", "min_hours_between_runs")))
    slack = dt.timedelta(minutes=float(cfg("backfill", "gap_tolerance_minutes") or 0))
    if (
        not force
        and state.get("last_run_utc")
        and now - dt.datetime.fromisoformat(state["last_run_utc"]) < gap - slack
    ):
        return {"status": "skipped", "message": f"last run {state['last_run_utc']}, next after {gap}"}
    scraper = scraper or get_scraper()
    max_s = 60 * float(max_minutes if max_minutes is not None else cfg("backfill", "max_runtime_minutes"))
    limit = int(cfg("backfill", "days_per_run"))
    stop_month = _prev_month(_month_str(dt.date.fromisoformat(cfg("history_start"))))
    yesterday = london_date(now) - dt.timedelta(days=1)
    t0 = clock()
    state["last_run_utc"] = now.isoformat()
    rows, scraped, blocked = 0, [], False
    months_done: list[str] = []
    while not state["done"] and len(scraped) < limit and not blocked:
        month = state["next_month"]
        days = _month_days(month, upto=yesterday)
        if state.get("resume_day"):
            days = [d for d in days if d >= dt.date.fromisoformat(state["resume_day"])]
        for day in days:
            if len(scraped) >= limit or clock() - t0 >= max_s:
                state["resume_day"] = day.isoformat()
                break
            res = ingest_results(storage, [day], scraper)
            rows += res["runners"]
            if res.get("blocked"):
                # Resume from the blocked day once the pause (set by ingest_results) has ended.
                state["resume_day"] = day.isoformat()
                blocked = True
                break
            scraped.append(day.isoformat())
            if res["failures"]:
                state["failures"][day.isoformat()] = res["failures"]
            else:
                state["failures"].pop(day.isoformat(), None)
            state["resume_day"] = (day + dt.timedelta(days=1)).isoformat()
            _save(storage, state)
        else:
            if month not in state["completed_months"]:
                state["completed_months"].append(month)
            months_done.append(month)
            state["next_month"] = _prev_month(month)
            state["resume_day"] = None
            if state["next_month"] == stop_month:
                state["done"] = True
            continue
        break
    _save(storage, state)
    out = {
        "status": "blocked" if blocked else "ok",
        "days": scraped,
        "months_completed": months_done,
        "next_month": state["next_month"],
        "resume_day": state.get("resume_day"),
        "runners": rows,
        "done": state["done"],
    }
    if blocked:
        out["pause"] = active_pause(storage, now_utc())
    if state["done"]:
        out["retrain"] = "triggered"
    return out


def run_backfill_chunk(
    storage: Storage, max_minutes: float | None = None, scraper: Scraper | None = None, force: bool = False
) -> dict:
    with recorded_run(storage, "backfill-chunk") as rec:
        res = backfill_chunk(storage, scraper=scraper, max_minutes=max_minutes, force=force)
        rec.status = {"skipped": "skipped", "paused": "skipped", "blocked": "failed"}.get(res["status"], "ok")
        rec.rows = int(res.get("runners", 0))
        rec.note(str(res))
    if res.get("retrain") == "triggered":
        from racepred.pipeline.jobs import run_retrain

        res["retrain_result"] = run_retrain(storage, full=True, force=True)
    return res


def run_backfill_range(
    storage: Storage, start: dt.date, end: dt.date, scraper: Scraper | None = None
) -> dict:
    pause = active_pause(storage)
    if pause:
        return {
            "status": "paused",
            "message": f"paused after a block until {pause['paused_until_utc']}",
            **pause,
        }
    scraper = scraper or get_scraper()
    timings = []
    total = {"races": 0, "runners": 0, "failures": []}
    with recorded_run(storage, "backfill-range") as rec:
        d = start
        while d <= end:
            t = time.monotonic()
            res = ingest_results(storage, [d], scraper)
            timings.append(
                {"date": d.isoformat(), "seconds": round(time.monotonic() - t, 2), "runners": res["runners"]}
            )
            for k in ("races", "runners"):
                total[k] += res[k]
            total["failures"] += res["failures"]
            if res.get("blocked"):
                total["stopped_blocked_on"] = d.isoformat()
                total["pause"] = active_pause(storage)
                break
            d += dt.timedelta(days=1)
        rec.rows = total["runners"]
        rec.note(f"{start}..{end} races={total['races']} failures={len(total['failures'])}")
    storage.write_json(f"state/backfill_range_{start}_{end}.json", {"timings": timings, **total})
    secs = [t["seconds"] for t in timings if t["runners"] > 0]
    total["mean_seconds_per_racing_day"] = round(sum(secs) / len(secs), 2) if secs else None
    return total
