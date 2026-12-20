from __future__ import annotations

import datetime as dt

from racepred.sources.fake import FakeScraper
from racepred.sources.rpscrape_parse import (
    RESULTS_HEADER,
    normalise_off,
    parse_racecards,
    parse_results,
    read_results_csv,
)


def test_fake_results_use_rpscrape_header():
    data = FakeScraper().results_csv(dt.date(2026, 11, 3), "gb")
    raw = read_results_csv(data)
    assert list(raw.columns) == RESULTS_HEADER


def test_parse_results_canonical():
    races, runners = parse_results(FakeScraper().results_csv(dt.date(2026, 11, 3), "gb"))
    assert len(races) > 0 and len(runners) > 0
    assert set(races["code"]) <= {"flat", "jumps"}
    assert (runners.groupby("race_id")["won"].sum() <= 2).all()
    assert runners.loc[runners["position"] == 1, "beaten_lengths"].eq(0).all()
    assert races["off_utc"].notna().all()


def test_malformed_race_dropped():
    header = ",".join(RESULTS_HEADER)
    good = FakeScraper().results_csv(dt.date(2026, 11, 3), "gb")
    import gzip

    text = gzip.decompress(good).decode()
    lines = text.splitlines()
    lines[1] = lines[1] + ",extra"
    raw = read_results_csv(("\n".join(lines)).encode())
    assert raw.attrs["dropped_races"]
    assert header.split(",")[0] == "date"


def test_off_times():
    assert normalise_off("1:30") == "13:30"
    assert normalise_off("12:15") == "12:15"
    assert normalise_off("2026-06-19T13:30:00+01:00") == "13:30"


def test_parse_racecards():
    races, runners = parse_racecards(FakeScraper().racecards_json(dt.date(2026, 11, 3)), regions=["GB"])
    assert set(races["region"]) == {"GB"}
    assert runners["morning_price"].notna().all()
    assert "declared_runners" in races.columns


def test_race_type_uses_name_to_fix_rpscrape_nh_flat_fallback():
    from racepred.sources.rpscrape_parse import race_type_of

    # rpscrape labels AW flat races "NH Flat" because their type code is unknown to it.
    assert race_type_of("NH Flat", "Free Bets On attheraces.com Handicap") == "Flat"
    assert race_type_of("NH Flat", "EBF Fillies Novice Stakes (GBB Race)") == "Flat"
    assert race_type_of("NH Flat", "Mares Open National Hunt Flat Race (Cat 1 Elim) (GBB)") == "NH Flat"
    assert race_type_of("NH Flat", "Irish Stallion Farms EBF Mares INH Flat Race") == "NH Flat"
    assert race_type_of("Flat", "Standard Open NH Flat Race") == "NH Flat"
    assert race_type_of("Hurdle", "Novices Hurdle") == "Hurdle"
    assert race_type_of("Chase", "Handicap Chase") == "Chase"
