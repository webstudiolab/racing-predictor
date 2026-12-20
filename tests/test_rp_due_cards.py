"""Racing Post requests per price refresh, counted with rpscrape's own racecard functions.

A stub network client replaces the real one, so nothing is sent to Racing Post. Skipped when the
rpscrape checkout is absent (CI does not clone it).
"""

from __future__ import annotations

import sys

import pytest

from racepred.sources.rp_due_cards import filter_meetings, filter_regions
from racepred.sources.rpscrape_runner import RPSCRAPE_DIR

SCRIPTS = RPSCRAPE_DIR / "scripts"


class StubResponse:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def json(self) -> dict:
        return self._payload


class CountingClient:
    """Answers the meetings API; refuses race pages with 500 so rpscrape skips parsing them."""

    def __init__(self, meetings: list[dict]) -> None:
        self.meetings = meetings
        self.urls: list[str] = []

    def get(self, url: str, *a, **k):
        self.urls.append(url)
        if "/api/racing/meetings/" in url:
            return 200, StubResponse({"meetings": self.meetings})
        return 500, None


def meetings_like_20_december() -> list[dict]:
    """4 meetings, 28 races, as on the real 20 December 2026 card (2 GB, Hong Kong, Japan)."""
    spec = [
        ("GB", 1, "lingfield-aw", 9),
        ("GB", 2, "fakenham", 7),
        ("HK", 3, "sha-tin", 11),
        ("JPN", 4, "hanshin", 1),
    ]
    rid = 900000
    out = []
    for cc, uid, key, n in spec:
        races = []
        for _ in range(n):
            rid += 1
            races.append({"raceId": rid})
        out.append({"venueCountryCode": cc, "venueUid": uid, "courseKey": key, "races": races})
    return out


def test_filter_meetings_keeps_only_asked_races():
    m = meetings_like_20_december()
    out = filter_meetings(m, {900001, 900012})
    assert [len(x["races"]) for x in out] == [1, 1] and [x["venueUid"] for x in out] == [1, 2]
    assert filter_meetings(m, set()) == []


@pytest.mark.skipif(not (SCRIPTS / "racecards.py").exists(), reason="rpscrape checkout absent")
def test_requests_per_refresh_whole_day_vs_due_only(monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.chdir(SCRIPTS)
    import racecards  # rpscrape's own module

    cfg = {"data_collection": {"fetch_profiles": False, "fetch_stats": False}}
    date = "2026-12-20"

    # Before: racecards.py --day 1 = meetings list + every race worldwide.
    before = CountingClient(meetings_like_20_december())
    ms = racecards.get_meetings(before, [date]).get(date, [])
    racecards.scrape_racecards(ms, date, cfg, before)
    assert len(before.urls) == 1 + 28

    # After: meetings list + the due races only (two races due at once is typical).
    after = CountingClient(meetings_like_20_december())
    ms = racecards.get_meetings(after, [date]).get(date, [])
    racecards.scrape_racecards(filter_meetings(ms, {900001, 900010}), date, cfg, after)
    assert len(after.urls) == 1 + 2
    assert all("/900001/" in u or "/900010/" in u for u in after.urls[1:])
    sys.modules.pop("racecards", None)


def test_filter_regions_keeps_gb_and_ire_meetings_only():
    m = meetings_like_20_december() + [{"venueCountryCode": "IRE", "venueUid": 5, "races": [{"raceId": 1}]}]
    out = filter_regions(m, {"gb", "ire"})
    assert [x["venueCountryCode"] for x in out] == ["GB", "GB", "IRE"]


@pytest.mark.skipif(not (SCRIPTS / "racecards.py").exists(), reason="rpscrape checkout absent")
def test_requests_for_morning_cards_whole_day_vs_gb_ire(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.chdir(SCRIPTS)
    import racecards  # rpscrape's own module

    cfg = {"data_collection": {"fetch_profiles": False, "fetch_stats": False}}
    date = "2026-12-20"

    before = CountingClient(meetings_like_20_december())
    racecards.scrape_racecards(racecards.get_meetings(before, [date]).get(date, []), date, cfg, before)
    assert len(before.urls) == 1 + 28

    # After: meetings list + the 16 GB races; Hong Kong and Japan are never asked for.
    after = CountingClient(meetings_like_20_december())
    ms = filter_regions(racecards.get_meetings(after, [date]).get(date, []), {"gb", "ire"})
    racecards.scrape_racecards(ms, date, cfg, after)
    assert len(after.urls) == 1 + 16
    sys.modules.pop("racecards", None)
