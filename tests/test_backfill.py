from __future__ import annotations

import datetime as dt

import pytest

from racepred.config import get_config
from racepred.data import load_results
from racepred.pipeline import backfill as bf
from racepred.sources.fake import FakeScraper


class FakeClock:
    def __init__(self, step: float) -> None:
        self.t = 0.0
        self.step = step

    def __call__(self) -> float:
        self.t += self.step
        return self.t


@pytest.fixture()
def short_history(monkeypatch):
    cfgd = dict(get_config())
    cfgd["history_start"] = "2026-09-01"
    monkeypatch.setattr("racepred.pipeline.backfill.cfg", lambda *k: _get(cfgd, k))
    monkeypatch.setattr("racepred.pipeline.ingest_results.cfg", lambda *k: _get(cfgd, k))
    monkeypatch.setattr(bf, "london_date", lambda: dt.date(2026, 11, 15))
    return cfgd


def _get(d, keys):
    for k in keys:
        d = d[k]
    return d


def test_first_run_starts_month_before_first_daily(storage, short_history):
    st = bf.read_state(storage)
    assert st["next_month"] == "2026-10"


def test_resumes_mid_month_then_finishes(storage, short_history):
    s = FakeScraper()
    # Each clock call advances 60s; 5 minute budget stops part way through the month.
    res = bf.backfill_chunk(storage, scraper=s, max_minutes=5, clock=FakeClock(60))
    assert res["month"] == "2026-10" and not res["month_complete"]
    st = storage.read_json(bf.STATE_KEY)
    assert st["resume_day"] is not None and st["next_month"] == "2026-10"
    resume = dt.date.fromisoformat(st["resume_day"])
    res = bf.backfill_chunk(storage, scraper=s, max_minutes=10_000, clock=FakeClock(0))
    assert res["month_complete"]
    st = storage.read_json(bf.STATE_KEY)
    assert st["next_month"] == "2026-09" and "2026-10" in st["completed_months"]
    races, _ = load_results(storage)
    dates = {d.date() for d in races["date"]}
    assert dt.date(2026, 10, 1) in dates and resume in dates and dt.date(2026, 10, 31) in dates
    res = bf.backfill_chunk(storage, scraper=s, max_minutes=10_000, clock=FakeClock(0))
    assert res["done"] is True
    assert bf.backfill_chunk(storage, scraper=s)["status"] == "skipped"
