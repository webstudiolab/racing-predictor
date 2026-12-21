from __future__ import annotations

import datetime as dt

import pytest

from racepred.config import get_config
from racepred.data import load_results
from racepred.pipeline import backfill as bf
from racepred.pipeline.pause import active_pause, pause_backfill
from racepred.sources.fake import FakeScraper
from racepred.sources.rpscrape_runner import ScrapeError

NOW = dt.datetime(2026, 11, 15, 12, 0, tzinfo=dt.UTC)
H = dt.timedelta(hours=1)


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
    monkeypatch.setattr(bf, "london_date", lambda *a: dt.date(2026, 11, 15))
    return cfgd


def _get(d, keys):
    for k in keys:
        d = d[k]
    return d


class Counting(FakeScraper):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[dt.date, str]] = []

    def results_csv(self, date, region):
        self.calls.append((date, region))
        return super().results_csv(date, region)


class BlockedOn(Counting):
    """Serves every day except `blocked_day`, which Racing Post refuses (HTTP 406)."""

    def __init__(self, blocked_day: dt.date) -> None:
        super().__init__()
        self.blocked_day = blocked_day

    def results_csv(self, date, region):
        if date == self.blocked_day:
            self.calls.append((date, region))
            raise ScrapeError("PersistentBlockError: blocked (status 406) for 1 attempts", "blocked")
        return super().results_csv(date, region)


def test_first_run_starts_month_before_first_daily(storage, short_history):
    st = bf.read_state(storage)
    assert st["next_month"] == "2026-10" and st["start_month"] == "2026-10"


def test_config_asks_for_two_days_and_a_day_long_pause():
    c = get_config()
    assert c["backfill"]["days_per_run"] == 2 and c["backfill"]["block_pause_hours"] == 24
    assert c["history_start"] == "2021-01-01" and c["train_start"] == "2022-01-01"


def test_two_days_per_run_then_crosses_months_and_finishes(storage, short_history):
    s = Counting()
    res = bf.backfill_chunk(storage, scraper=s, now=NOW)
    assert res["days"] == ["2026-10-01", "2026-10-02"]
    assert {d for d, _ in s.calls} == {dt.date(2026, 10, 1), dt.date(2026, 10, 2)}
    assert storage.read_json(bf.STATE_KEY)["resume_day"] == "2026-10-03"
    t = NOW
    for _ in range(40):
        t += 2 * H
        res = bf.backfill_chunk(storage, scraper=s, now=t)
        assert len(res.get("days", [])) <= 2
        if res.get("done"):
            break
    assert res["done"] and res["retrain"] == "triggered"
    days = {d for d, _ in s.calls}
    assert len(days) == 61 and len(s.calls) == 61 * 2  # Sep and Oct, GB and IRE, each asked once
    races, _ = load_results(storage)
    assert races["date"].min().date() == dt.date(2026, 9, 1)
    assert bf.backfill_chunk(storage, scraper=s, now=t + 2 * H)["status"] == "skipped"


def test_month_end_run_continues_into_previous_month(storage, short_history):
    s = Counting()
    storage.write_json(bf.STATE_KEY, {**bf.read_state(storage), "resume_day": "2026-10-31"})
    res = bf.backfill_chunk(storage, scraper=s, now=NOW)
    assert res["days"] == ["2026-10-31", "2026-09-01"] and res["months_completed"] == ["2026-10"]


def test_runs_closer_than_the_gap_are_skipped_unless_forced(storage, short_history):
    s = Counting()
    bf.backfill_chunk(storage, scraper=s, now=NOW)
    res = bf.backfill_chunk(storage, scraper=s, now=NOW + 0.25 * H)  # Mac mode's next tick
    assert res["status"] == "skipped" and len(s.calls) == 4
    res = bf.backfill_chunk(storage, scraper=s, now=NOW + 0.25 * H, force=True)  # workflow_dispatch
    assert res["days"] == ["2026-10-03", "2026-10-04"]


def test_gap_allows_runner_start_up_jitter_but_keeps_mac_ticks_at_two_hours(storage, short_history):
    s = Counting()
    bf.backfill_chunk(storage, scraper=s, now=NOW)
    # Mac mode's tick 1 h 45 m later is still too early.
    assert bf.backfill_chunk(storage, scraper=s, now=NOW + 1.75 * H)["status"] == "skipped"
    # A Worker dispatch whose runner starts 2 minutes earlier than last time still runs.
    res = bf.backfill_chunk(storage, scraper=s, now=NOW + 2 * H - dt.timedelta(minutes=2))
    assert res["days"] == ["2026-10-03", "2026-10-04"]


def test_time_budget_still_stops_a_run(storage, short_history):
    res = bf.backfill_chunk(storage, scraper=Counting(), max_minutes=1.5, clock=FakeClock(60), now=NOW)
    assert res["days"] == ["2026-10-01"]


def test_block_pauses_for_24_hours_then_resumes_from_blocked_day(storage, short_history):
    s = BlockedOn(dt.date(2026, 10, 2))
    res = bf.backfill_chunk(storage, scraper=s, now=NOW)
    assert res["status"] == "blocked" and res["days"] == ["2026-10-01"]
    assert s.calls[-1] == (dt.date(2026, 10, 2), "gb")  # stopped at the first refusal, IRE not asked
    st = storage.read_json(bf.STATE_KEY)
    assert st["resume_day"] == "2026-10-02" and st["blocked_day"] == "2026-10-02"
    until = dt.datetime.fromisoformat(st["paused_until_utc"])
    assert until - dt.datetime.fromisoformat(st["paused_at_utc"]) == 24 * H
    n = len(s.calls)
    for later in (NOW + 2 * H, until - dt.timedelta(minutes=1)):
        for force in (False, True):  # --force never lifts a pause
            res = bf.backfill_chunk(storage, scraper=s, now=later, force=force)
            assert res["status"] == "paused"
    assert len(s.calls) == n  # nothing asked during the pause
    s.blocked_day = None
    res = bf.backfill_chunk(storage, scraper=s, now=until + dt.timedelta(minutes=1))
    assert res["status"] == "ok" and res["days"] == ["2026-10-02", "2026-10-03"]


def test_run_records_blocked_chunk_as_failed_and_paused_as_skipped(storage, short_history):
    from racepred.status import read_runs

    bf.run_backfill_chunk(storage, scraper=BlockedOn(dt.date(2026, 10, 1)))
    bf.run_backfill_chunk(storage, scraper=Counting())
    runs = read_runs(storage)
    assert runs["status"].tolist() == ["failed", "skipped"]
    assert "paused" in runs["message"].iloc[-1]


def test_backfill_range_stops_at_first_block_and_respects_pause(storage, short_history):
    s = BlockedOn(dt.date(2026, 10, 3))
    res = bf.run_backfill_range(storage, dt.date(2026, 10, 1), dt.date(2026, 10, 31), scraper=s)
    assert res["stopped_blocked_on"] == "2026-10-03" and len(s.calls) == 5 and res["pause"]
    s2 = Counting()
    res = bf.run_backfill_range(storage, dt.date(2026, 10, 4), dt.date(2026, 10, 5), scraper=s2)
    assert res["status"] == "paused" and s2.calls == []


def test_pause_set_during_a_run_is_not_overwritten(storage, short_history):
    class PausedMeanwhile(Counting):
        def results_csv(self, date, region):
            if not self.calls:  # e.g. the daily job was blocked while this chunk ran
                pause_backfill(storage, "daily blocked", now=NOW)
            return super().results_csv(date, region)

    bf.backfill_chunk(storage, scraper=PausedMeanwhile(), now=NOW)
    assert active_pause(storage, NOW + H)["pause_reason"] == "daily blocked"


def test_card_block_pauses_backfill(storage, monkeypatch):
    from racepred.pipeline import ingest_cards as ic

    class CardBlocked(FakeScraper):
        def racecards_json(self, date, regions=None):
            raise ScrapeError("status: 406", "blocked")

    monkeypatch.setattr(ic, "london_date", lambda *a: dt.date(2026, 11, 15))
    with pytest.raises(ScrapeError):
        ic.ingest_cards(storage, dt.date(2026, 11, 15), CardBlocked())
    assert active_pause(storage) is not None


def test_progress_counts_days_and_shows_pause(storage, short_history):
    p = bf.backfill_progress(storage, now=NOW)
    assert not p["started"] and p["total_days"] == 61 and p["completed_days"] == 0
    s = Counting()
    bf.backfill_chunk(storage, scraper=s, now=NOW)
    p = bf.backfill_progress(storage, now=NOW)
    assert p["started"] and p["completed_days"] == 2 and p["pause"] is None
    assert p["days_per_day"] == 24 and p["days_to_finish"] == pytest.approx(59 / 24, abs=0.1)
    bf.backfill_chunk(storage, scraper=BlockedOn(dt.date(2026, 10, 3)), now=NOW + 2 * H)
    p = bf.backfill_progress(storage, now=NOW + 3 * H)
    assert p["completed_days"] == 2 and p["pause"]["blocked_day"] == "2026-10-03"


def test_morning_cards_ask_for_gb_and_ire_only(storage, monkeypatch):
    from racepred.pipeline import ingest_cards as ic

    asked: list = []

    class Recording(FakeScraper):
        def racecards_json(self, date, regions=None):
            asked.append(regions)
            return super().racecards_json(date, regions)

    day = dt.date(2026, 11, 15)
    monkeypatch.setattr(ic, "london_date", lambda *a: day)
    res = ic.ingest_cards(storage, day, Recording())
    assert asked == [["GB", "IRE"]]
    assert res["races"] > 0 and res["rp_requests"] == 1 + res["races"]
