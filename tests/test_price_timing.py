"""Price timing figures: price moves from the morning card to the off, and value flag profit at each price."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from racepred.clock import nominal_daily_utc
from racepred.data import cards_key
from racepred.pipeline.ingest_cards import price_snapshot_key
from racepred.pipeline.settle import PAPER_COLS, _write
from racepred.predict.price_timing import MIN_BETS, format_report, price_timing_report
from racepred.schema import PRICE_COLS, conform

DAY = dt.date(2026, 12, 1)
OFF1 = pd.Timestamp("2026-12-01 13:00", tz="UTC")
OFF2 = pd.Timestamp("2026-12-01 14:00", tz="UTC")


def _cards(storage, day, races):
    r = pd.DataFrame(
        [
            {
                "race_id": rid,
                "date": pd.Timestamp(day),
                "off_utc": off,
                "off_time_london": off.strftime("%H:%M"),
                "course": "Kempton",
                "code": "flat",
                "region": "GB",
            }
            for rid, off in races
        ]  # fmt: skip
    )
    u = pd.DataFrame(
        [{"race_id": rid, "horse_id": h, "horse": f"Horse {h}"} for rid, _ in races for h in (1, 2, 3)]
    )
    storage.write_parquet(cards_key(day, "races"), r)
    storage.write_parquet(cards_key(day, "runners"), u)


def _snap(storage, day, captured, prices, source="rpscrape_card"):
    rows = [
        {"race_id": rid, "horse_id": h, "captured_utc": captured, "source": source, "price_decimal": p,
         "non_runner": False}
        for (rid, h), p in prices.items()
    ]  # fmt: skip
    storage.write_parquet(price_snapshot_key(day, captured), conform(pd.DataFrame(rows), PRICE_COLS))


@pytest.fixture()
def priced(storage):
    _cards(storage, DAY, [(11, OFF1), (12, OFF2)])
    morning = {(11, 1): 4.0, (11, 2): 3.0, (11, 3): 6.0, (12, 1): 2.0, (12, 2): 5.0, (12, 3): 9.0}
    _snap(storage, DAY, nominal_daily_utc(DAY), morning)
    # Race 11: refreshes at 12:30 and 12:45; horse 1 moves 4 -> 5 -> 4, horse 2 3 -> 3 -> 2.5, horse 3 flat.
    _snap(storage, DAY, OFF1 - pd.Timedelta(minutes=30), {(11, 1): 5.0, (11, 2): 3.0, (11, 3): 6.0})
    _snap(storage, DAY, OFF1 - pd.Timedelta(minutes=15), {(11, 1): 4.0, (11, 2): 2.5, (11, 3): 6.0})
    # After the off: ignored.
    _snap(storage, DAY, OFF1 + pd.Timedelta(minutes=5), {(11, 1): 50.0, (11, 2): 50.0, (11, 3): 50.0})
    # Race 12: no refresh before the off, so it is not in the price move figures.
    # A rebuilt past day whose "morning price" is SP: never counted as a morning card.
    past = DAY - dt.timedelta(days=1)
    _cards(storage, past, [(21, OFF1 - pd.Timedelta(days=1))])
    _snap(storage, past, nominal_daily_utc(past), {(21, 1): 3.0, (21, 2): 4.0, (21, 3): 5.0}, "results_sp")
    _snap(storage, past, OFF1 - pd.Timedelta(days=1, minutes=10), {(21, 1): 2.0, (21, 2): 4.0, (21, 3): 5.0})
    return storage


def _bets(storage, rows):
    df = pd.DataFrame(rows)
    for c in PAPER_COLS:
        if c not in df:
            df[c] = np.nan
    df["code"] = df["code"].fillna("flat") if "code" in df else "flat"
    _write(storage, df)


def test_price_moves_per_runner(priced):
    rep = price_timing_report(priced)
    r = rep["runners"].set_index("horse_id")
    assert list(r["race_id"].unique()) == [11]  # race 12 had no refresh; the rebuilt day is skipped
    assert r.loc[1, "changes"] == 2 and r.loc[1, "avg_change_pct"] == pytest.approx((25 + 20) / 2)
    assert r.loc[1, "net_move_pct"] == pytest.approx(0) and r.loc[1, "last_price"] == 4.0
    assert r.loc[2, "changes"] == 1 and r.loc[2, "avg_change_pct"] == pytest.approx(100 / 6)
    assert r.loc[2, "net_move_pct"] == pytest.approx(-100 / 6)
    assert r.loc[3, "changes"] == 0 and r.loc[3, "refreshes"] == 2
    mv = rep["movement"]
    assert (mv["runners"], mv["races"], mv["days"]) == (3, 1, 1)
    assert mv["share_changed"] == pytest.approx(2 / 3)
    assert mv["changes_per_runner"] == pytest.approx(1.0)


def test_bet_profit_at_each_price_with_counts(priced):
    _bets(
        priced,
        [
            # Won: morning 4.0, last pre-off 4.0, SP 3.5, BSP 4.4
            {
                "race_id": 11,
                "horse_id": 1,
                "date": pd.Timestamp(DAY),
                "result": "won",
                "price": 4.0,
                "pnl_level_price": 3.0,
                "sp_decimal": 3.5,
                "pnl_level_sp": 2.5,
                "bsp": 4.4,
                "pnl_level_bsp": 3.4,
            },
            # Lost, no BSP
            {
                "race_id": 11,
                "horse_id": 2,
                "date": pd.Timestamp(DAY),
                "result": "lost",
                "price": 2.5,
                "pnl_level_price": -1.0,
                "sp_decimal": 2.4,
                "pnl_level_sp": -1.0,
            },
            # Lost on race 12 (morning price, no refresh)
            {
                "race_id": 12,
                "horse_id": 3,
                "date": pd.Timestamp(DAY),
                "result": "lost",
                "price": 9.0,
                "pnl_level_price": -1.0,
                "sp_decimal": 8.0,
                "pnl_level_sp": -1.0,
                "bsp": 9.5,
                "pnl_level_bsp": -1.0,
            },
            # Void and pending: not counted
            {
                "race_id": 12,
                "horse_id": 1,
                "date": pd.Timestamp(DAY),
                "result": "void",
                "price": 2.0,
                "pnl_level_price": 0.0,
            },
            {"race_id": 12, "horse_id": 2, "date": pd.Timestamp(DAY), "result": "pending", "price": 5.0},
        ],  # fmt: skip
    )
    rep = price_timing_report(priced)
    t = rep["bets"].set_index("Price")
    assert t.loc["Morning price (Racing Post forecast)", "Bets"] == 3 and t.loc[
        "Morning price (Racing Post forecast)", "Profit (pts)"
    ] == pytest.approx(1.0)
    assert t.loc["Last pre-off price", "Bets"] == 3
    assert t.loc["Last pre-off price", "Profit (pts)"] == pytest.approx(1.0)
    assert t.loc["Industry SP", "Profit (pts)"] == pytest.approx(0.5)
    assert t.loc["Betfair SP", "Bets"] == 2 and t.loc["Betfair SP", "Profit (pts)"] == pytest.approx(2.4)
    assert t.loc["Betfair SP", "Winners"] == 1
    # Bets with all four prices: horse 1 of race 11 and horse 3 of race 12.
    assert t.loc["Industry SP", "Profit, bets with all four prices (pts)"] == pytest.approx(1.5)
    cov = rep["bet_coverage"]
    assert (cov["bets"], cov["races"], cov["days"], cov["bets_with_all_four"]) == (3, 2, 1, 2)
    assert rep["warning"] and f"fewer than {MIN_BETS}" in rep["warning"]


def test_no_warning_from_200_bets(priced):
    rows = [
        {"race_id": 1000 + i, "horse_id": 1, "date": pd.Timestamp(DAY), "result": "lost", "price": 3.0,
         "pnl_level_price": -1.0}
        for i in range(MIN_BETS)
    ]  # fmt: skip
    _bets(priced, rows)
    rep = price_timing_report(priced)
    assert rep["warning"] is None and rep["bet_coverage"]["bets"] == MIN_BETS


def test_date_range_and_code_filter(priced):
    assert price_timing_report(priced, start=DAY + dt.timedelta(days=1))["movement"]["runners"] == 0
    assert price_timing_report(priced, codes=["jumps"])["movement"]["runners"] == 0
    assert price_timing_report(priced, start=DAY, end=DAY)["movement"]["runners"] == 3


def test_empty_storage(storage):
    rep = price_timing_report(storage)
    assert rep["movement"]["runners"] == 0 and rep["bet_coverage"]["bets"] == 0
    assert any("No runners" in line for line in format_report(rep))


def test_cli_prints_the_same_figures(priced, monkeypatch):
    from racepred import cli

    monkeypatch.setattr(cli, "_storage", lambda: priced)
    res = CliRunner().invoke(cli.app, ["price-timing", "--start", DAY.isoformat()])
    assert res.exit_code == 0, res.output
    assert "Covers 3 runners in 1 races on 1 days." in res.output
    assert "Price changed at least once: 66.7% of runners" in res.output
    assert "Betfair SP" in res.output and "WARNING: Only 0 settled value flag bets" in res.output


@pytest.fixture()
def fresh_streamlit_caches():
    """The pages cache their storage: start clean and leave clean for the tests that follow."""
    import streamlit as st

    st.cache_resource.clear()
    st.cache_data.clear()
    yield
    st.cache_resource.clear()
    st.cache_data.clear()


def test_page_shows_price_timing_section(priced, monkeypatch, fresh_streamlit_caches):
    from streamlit.testing.v1 import AppTest

    from racepred.config import ROOT

    _bets(
        priced,
        [
            {
                "race_id": 11,
                "horse_id": 1,
                "date": pd.Timestamp(DAY),
                "result": "won",
                "price": 4.0,
                "pnl_level_price": 3.0,
                "sp_decimal": 3.5,
                "pnl_level_sp": 2.5,
                "bsp": 4.4,
                "pnl_level_bsp": 3.4,
            },
        ],  # fmt: skip
    )
    monkeypatch.setenv("RACEPRED_DATA_DIR", str(priced.root))
    monkeypatch.syspath_prepend(str(ROOT / "app"))
    at = AppTest.from_file(str(ROOT / "app/pages/2_Value_and_paper_bets.py"), default_timeout=120)
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    html = " ".join(m.value for m in at.markdown)
    assert "Price timing" in html and "Only 1 settled value flag bets (fewer than 200)" in html
    captions = " ".join(c.value for c in at.caption)
    assert "Covers 3 runners in 1 races on 1 days" in captions
    assert "Value flags: 1 settled bets in 1 races on 1 days" in captions
    tables = [d.value for d in at.dataframe]
    assert any(
        list(t.get("Price", []))
        == ["Morning price (Racing Post forecast)", "Last pre-off price", "Industry SP", "Betfair SP"]
        for t in tables
    )


def test_page_shows_price_timing_with_no_paper_bets(priced, monkeypatch, fresh_streamlit_caches):
    from streamlit.testing.v1 import AppTest

    from racepred.config import ROOT

    monkeypatch.setenv("RACEPRED_DATA_DIR", str(priced.root))
    monkeypatch.syspath_prepend(str(ROOT / "app"))
    at = AppTest.from_file(str(ROOT / "app/pages/2_Value_and_paper_bets.py"), default_timeout=120)
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    assert any("No paper bets yet" in i.value for i in at.info)
    html = " ".join(m.value for m in at.markdown)
    assert "Price timing" in html and "Only 0 settled value flag bets" in html
    assert "Covers 3 runners in 1 races on 1 days" in " ".join(c.value for c in at.caption)
