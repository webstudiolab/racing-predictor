"""Europe/London helpers, racing hours and job gates (spec 11.1)."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pandas as pd

from racepred.config import cfg
from racepred.storage import Storage

LONDON = ZoneInfo("Europe/London")


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def to_london(t: dt.datetime) -> dt.datetime:
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.UTC)
    return t.astimezone(LONDON)


def london_date(t: dt.datetime | None = None) -> dt.date:
    return to_london(t or now_utc()).date()


def nominal_daily_utc(day: dt.date) -> pd.Timestamp:
    """The scheduled morning run time for a race date, in UTC (used for deterministic timestamps)."""
    local = dt.datetime.combine(day, dt.time(int(cfg("schedule", "daily_hour_london"))), tzinfo=LONDON)
    return pd.Timestamp(local).tz_convert("UTC")


def in_racing_window(t: dt.datetime) -> bool:
    start, end = cfg("schedule", "racing_window_london")
    local = to_london(t).time()
    return dt.time.fromisoformat(start) <= local <= dt.time.fromisoformat(end)


def _has_ok_run(storage: Storage, job: str, predicate) -> bool:
    from racepred.status import read_runs

    runs = read_runs(storage)
    if runs.empty:
        return False
    ok = runs[(runs["job"] == job) & (runs["status"] == "ok")]
    if ok.empty:
        return False
    return any(predicate(pd.Timestamp(t).to_pydatetime()) for t in ok["started_utc"])


def is_daily_due(now: dt.datetime, storage: Storage) -> bool:
    local = to_london(now)
    if local.hour != int(cfg("schedule", "daily_hour_london")):
        return False
    today = local.date()
    return not _has_ok_run(storage, "daily", lambda t: to_london(t).date() == today)


def races_due_for_refresh(now: dt.datetime, races: pd.DataFrame) -> pd.DataFrame:
    """Today's GB races with off_utc in (now, now + lookahead]."""
    if races is None or races.empty:
        return pd.DataFrame(columns=getattr(races, "columns", []))
    look = pd.Timedelta(minutes=int(cfg("schedule", "refresh_lookahead_minutes")))
    t = pd.Timestamp(now)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    off = pd.to_datetime(races["off_utc"], utc=True)
    gb = races["region"].astype(str).str.upper() == "GB"
    return races[gb & (off > t) & (off <= t + look)]


def is_retrain_due(now: dt.datetime, storage: Storage) -> bool:
    local = to_london(now)
    if local.weekday() != int(cfg("schedule", "retrain_weekday")) or local.hour < 22:
        return False
    week = local.isocalendar()[:2]
    return not _has_ok_run(storage, "retrain", lambda t: to_london(t).isocalendar()[:2] == week)
