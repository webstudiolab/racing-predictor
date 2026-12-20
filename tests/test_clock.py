from __future__ import annotations

import datetime as dt

import pandas as pd

from racepred.clock import (
    in_racing_window,
    is_daily_due,
    is_retrain_due,
    nominal_daily_utc,
    races_due_for_refresh,
)
from racepred.status import append_run

UTC = dt.UTC


def t(*a):
    return dt.datetime(*a, tzinfo=UTC)


def test_daily_gate_gmt_and_bst(storage):
    # Winter (GMT): 08:07 UTC is 08:07 London
    assert is_daily_due(t(2026, 12, 20, 8, 7), storage)
    assert not is_daily_due(t(2026, 12, 20, 7, 7), storage)
    # Summer (BST): 07:07 UTC is 08:07 London
    assert is_daily_due(t(2026, 7, 1, 7, 7), storage)
    assert not is_daily_due(t(2026, 7, 1, 8, 7), storage)


def test_daily_gate_on_clock_change_days(storage):
    # Last Sunday in March 2027 (28th): clocks go forward at 01:00 UTC, so 07:07 UTC is 08:07 BST
    assert is_daily_due(t(2027, 3, 28, 7, 7), storage)
    assert not is_daily_due(t(2027, 3, 28, 8, 7), storage)
    # Last Sunday in October 2026 (25th): clocks go back at 01:00 UTC, so 08:07 UTC is 08:07 GMT
    assert is_daily_due(t(2026, 10, 25, 8, 7), storage)
    assert not is_daily_due(t(2026, 10, 25, 7, 7), storage)


def test_daily_gate_once_per_day(storage):
    now = t(2026, 12, 20, 8, 7)
    append_run(storage, "daily", pd.Timestamp(now), "ok")
    assert not is_daily_due(now + dt.timedelta(minutes=30), storage)
    assert is_daily_due(t(2026, 12, 21, 8, 7), storage)
    # A forced past date run does not count as today's daily
    append_run(storage, "daily-date", pd.Timestamp(t(2026, 12, 21, 6, 0)), "ok")
    assert is_daily_due(t(2026, 12, 21, 8, 7), storage)


def test_retrain_gate(storage):
    # Sunday 20 Dec 2026 (GMT): 21:41 UTC is 21:41, too early; 22:41 UTC is due
    assert not is_retrain_due(t(2026, 12, 20, 21, 41), storage)
    assert is_retrain_due(t(2026, 12, 20, 22, 41), storage)
    # Sunday in summer (BST): 21:41 UTC is 22:41 London
    assert is_retrain_due(t(2026, 7, 5, 21, 41), storage)
    # Not Sunday
    assert not is_retrain_due(t(2026, 12, 21, 22, 41), storage)
    append_run(storage, "retrain", pd.Timestamp(t(2026, 12, 20, 22, 41)), "ok")
    assert not is_retrain_due(t(2026, 12, 20, 22, 50), storage)


def test_races_due_for_refresh():
    now = t(2026, 12, 20, 13, 0)
    races = pd.DataFrame(
        {
            "race_id": [1, 2, 3, 4, 5],
            "region": ["GB", "GB", "GB", "IRE", "GB"],
            "off_utc": pd.to_datetime(
                [
                    "2026-12-20 13:00",
                    "2026-12-20 13:20",
                    "2026-12-20 13:35",
                    "2026-12-20 13:10",
                    "2026-12-20 13:36",
                ],
                utc=True,
            ),
        }
    )
    assert races_due_for_refresh(now, races)["race_id"].tolist() == [2, 3]


def test_nominal_time_and_window():
    assert nominal_daily_utc(dt.date(2026, 7, 1)) == pd.Timestamp("2026-07-01 07:00", tz="UTC")
    assert nominal_daily_utc(dt.date(2026, 12, 1)) == pd.Timestamp("2026-12-01 08:00", tz="UTC")
    assert in_racing_window(t(2026, 7, 1, 21, 0))  # 22:00 BST
    assert not in_racing_window(t(2026, 7, 1, 22, 0))  # 23:00 BST
