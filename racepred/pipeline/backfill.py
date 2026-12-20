"""Backfill engine (spec 11.3): one calendar month per run, newest first, resumable by day."""

from __future__ import annotations

import datetime as dt
import time

from racepred.clock import london_date
from racepred.config import cfg
from racepred.pipeline.ingest_results import ingest_results
from racepred.sources.rpscrape_runner import Scraper, get_scraper
from racepred.status import read_runs, recorded_run
from racepred.storage import Storage

STATE_KEY = "state/backfill.json"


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


def read_state(storage: Storage) -> dict:
    state = storage.read_json(STATE_KEY)
    if state is None:
        state = {
            "next_month": _prev_month(_first_daily_month(storage)),
            "done": False,
            "completed_months": [],
            "failures": {},
            "resume_day": None,
        }
    state.setdefault("resume_day", None)
    return state


def backfill_progress(storage: Storage) -> dict:
    state = storage.read_json(STATE_KEY) or {}
    start = dt.date.fromisoformat(cfg("history_start"))
    total = (london_date().year - start.year) * 12 + london_date().month - start.month
    done = len(state.get("completed_months", []))
    return {
        "completed": done,
        "total": max(total, 1),
        "next_month": state.get("next_month"),
        "done": bool(state.get("done")),
        "failures": state.get("failures", {}),
    }


def backfill_chunk(
    storage: Storage,
    scraper: Scraper | None = None,
    max_minutes: float | None = None,
    clock=time.monotonic,
) -> dict:
    state = read_state(storage)
    if state.get("done"):
        return {"status": "skipped", "message": "backfill done"}
    scraper = scraper or get_scraper()
    max_s = 60 * float(max_minutes if max_minutes is not None else cfg("backfill", "max_runtime_minutes"))
    history_start = dt.date.fromisoformat(cfg("history_start"))
    stop_month = _prev_month(_month_str(history_start))
    t0 = clock()
    month = state["next_month"]
    days = _month_days(month, upto=london_date() - dt.timedelta(days=1))
    if state.get("resume_day"):
        resume = dt.date.fromisoformat(state["resume_day"])
        days = [d for d in days if d >= resume]
    rows = 0
    completed_month = True
    for day in days:
        if clock() - t0 >= max_s:
            state["resume_day"] = day.isoformat()
            completed_month = False
            break
        res = ingest_results(storage, [day], scraper)
        rows += res["runners"]
        if not res.get("blocked"):
            state.pop("stopped_blocked_utc", None)
        if res.get("blocked"):
            state["resume_day"] = day.isoformat()
            state["stopped_blocked_utc"] = dt.datetime.now(dt.UTC).isoformat()
            completed_month = False
            break
        if res["failures"]:
            state["failures"][day.isoformat()] = res["failures"]
        else:
            state["failures"].pop(day.isoformat(), None)
        state["resume_day"] = (day + dt.timedelta(days=1)).isoformat()
        storage.write_json(STATE_KEY, state)
    if completed_month:
        if month not in state["completed_months"]:
            state["completed_months"].append(month)
        state["next_month"] = _prev_month(month)
        state["resume_day"] = None
        if state["next_month"] == stop_month:
            state["done"] = True
    storage.write_json(STATE_KEY, state)
    out = {
        "status": "blocked" if state.get("stopped_blocked_utc") and not completed_month else "ok",
        "month": month,
        "month_complete": completed_month,
        "runners": rows,
        "done": state["done"],
    }
    if state["done"]:
        out["retrain"] = "triggered"
    return out


def run_backfill_chunk(
    storage: Storage, max_minutes: float | None = None, scraper: Scraper | None = None
) -> dict:
    with recorded_run(storage, "backfill-chunk") as rec:
        res = backfill_chunk(storage, scraper=scraper, max_minutes=max_minutes)
        rec.status = {"skipped": "skipped", "blocked": "failed"}.get(res["status"], "ok")
        rec.rows = int(res.get("runners", 0))
        rec.note(str(res))
    if res.get("retrain") == "triggered":
        from racepred.pipeline.jobs import run_retrain

        res["retrain_result"] = run_retrain(storage, full=True, force=True)
    return res


def run_backfill_range(
    storage: Storage, start: dt.date, end: dt.date, scraper: Scraper | None = None
) -> dict:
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
                break
            d += dt.timedelta(days=1)
        rec.rows = total["runners"]
        rec.note(f"{start}..{end} races={total['races']} failures={len(total['failures'])}")
    storage.write_json(f"state/backfill_range_{start}_{end}.json", {"timings": timings, **total})
    secs = [t["seconds"] for t in timings if t["runners"] > 0]
    total["mean_seconds_per_racing_day"] = round(sum(secs) / len(secs), 2) if secs else None
    return total
