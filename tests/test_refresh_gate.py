"""refresh-prices skips if a refresh ran in the last 10 minutes (the Worker and Mac mode can both ask)."""

from __future__ import annotations

import datetime as dt

import pandas as pd

from racepred.config import cfg
from racepred.pipeline import refresh_prices as rp
from racepred.status import append_run, read_runs

NOW = dt.datetime(2026, 12, 21, 13, 7, tzinfo=dt.UTC)


def _ok_refresh_at(storage, t):
    append_run(storage, "refresh-prices", pd.Timestamp(t), "ok", 3, "")


def _refresh_calls(monkeypatch, enabled=True):
    real = rp.cfg
    monkeypatch.setattr(rp, "cfg", lambda *k: enabled if k == ("price_refresh_enabled",) else real(*k))
    calls = []
    monkeypatch.setattr(
        rp, "refresh_prices", lambda st, now=None, force=False: calls.append(force) or {"status": "ok"}
    )
    return calls


def test_gap_is_ten_minutes():
    assert cfg("schedule", "refresh_min_gap_minutes") == 10


def test_skips_within_ten_minutes_of_an_ok_refresh(storage, monkeypatch):
    calls = _refresh_calls(monkeypatch)
    _ok_refresh_at(storage, NOW - dt.timedelta(minutes=9))
    res = rp.run_refresh(storage, now=NOW)
    assert res["status"] == "skipped" and "within 10 minutes" in res["message"]
    assert calls == []
    last = read_runs(storage).iloc[-1]
    assert last["job"] == "refresh-prices" and last["status"] == "skipped"


def test_runs_after_ten_minutes(storage, monkeypatch):
    calls = _refresh_calls(monkeypatch)
    _ok_refresh_at(storage, NOW - dt.timedelta(minutes=11))
    assert rp.run_refresh(storage, now=NOW)["status"] == "ok"
    assert calls == [False]


def test_skipped_refreshes_do_not_count(storage, monkeypatch):
    calls = _refresh_calls(monkeypatch)
    append_run(
        storage, "refresh-prices", pd.Timestamp(NOW - dt.timedelta(minutes=2)), "skipped", 0, "no races"
    )
    assert rp.run_refresh(storage, now=NOW)["status"] == "ok"
    assert calls == [False]


def test_force_runs_straight_away(storage, monkeypatch):
    calls = _refresh_calls(monkeypatch)
    _ok_refresh_at(storage, NOW - dt.timedelta(minutes=1))
    assert rp.run_refresh(storage, now=NOW, force=True)["status"] == "ok"
    assert calls == [True]


def test_refresh_is_off_in_config():
    assert cfg("price_refresh_enabled") is False


def test_disabled_refresh_records_skip_and_makes_no_request(storage, monkeypatch):
    calls = _refresh_calls(monkeypatch, enabled=False)
    for force in (False, True):
        res = rp.run_refresh(storage, now=NOW, force=force)
        assert res["status"] == "skipped" and "price_refresh_enabled: false" in res["message"]
    assert calls == []
    runs = read_runs(storage)
    assert list(runs["status"]) == ["skipped", "skipped"]
    assert runs["message"].str.contains("disabled").all()


def test_disabled_refresh_never_builds_a_scraper(storage, monkeypatch):
    """The real refresh_prices is not reached, so no scraper or provider is created."""

    def boom(*a, **k):
        raise AssertionError("a Racing Post request was attempted")

    monkeypatch.setattr("racepred.pipeline.refresh_prices.get_scraper", boom)
    monkeypatch.setattr("racepred.pipeline.refresh_prices.choose_provider", boom)
    assert rp.run_refresh(storage, now=NOW, force=True)["status"] == "skipped"
