from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from racepred.clock import london_date
from racepred.data import cards_key, load_cards, load_results
from racepred.pipeline.ingest_cards import ingest_cards
from racepred.pipeline.ingest_results import ingest_results
from racepred.pipeline.settle import PAPER_COLS, _write, read_bets, settle
from racepred.sources.fake import FakeScraper
from racepred.sources.rpscrape_runner import ScrapeError
from racepred.status import read_sources

DAYS = [dt.date(2026, 10, 1), dt.date(2026, 10, 2)]


def _snapshot(storage):
    return {k: storage.read_bytes(k) for k in storage.list("clean/")}


def test_ingest_results_idempotent(storage):
    s = FakeScraper()
    res = ingest_results(storage, DAYS, s, bsp_fetcher=None)
    assert res["races"] > 0 and not res["failures"]
    first = _snapshot(storage)
    ingest_results(storage, DAYS, s, bsp_fetcher=None)
    assert _snapshot(storage) == first
    races, runners = load_results(storage)
    assert races["race_id"].is_unique
    assert not runners.duplicated(["race_id", "horse_id"]).any()
    assert set(races["region"]) == {"GB", "IRE"}
    assert storage.exists("raw/results/2026/10/2026-10-01_gb.csv.gz")


def test_corrected_race_replaces_runners(storage):
    s = FakeScraper()
    ingest_results(storage, DAYS[:1], s, regions=["gb"], bsp_fetcher=None)
    races, runners = load_results(storage)
    rid = int(races["race_id"].iloc[0])
    from racepred.pipeline.ingest_results import replace_races

    replace_races(storage, races[races.race_id == rid], runners[runners.race_id == rid].iloc[:-1])
    _, after = load_results(storage)
    assert (after.race_id == rid).sum() == (runners.race_id == rid).sum() - 1


class BlockedScraper(FakeScraper):
    name = "rpscrape"

    def results_csv(self, date, region):
        raise ScrapeError("HTTP 403", "blocked")


def test_blocking_flag_set_and_cleared(storage):
    from racepred.pipeline.pause import active_pause

    days = [dt.date(2026, 10, d) for d in (1, 2, 3)]
    res = ingest_results(storage, days, BlockedScraper(), regions=["gb"], bsp_fetcher=None)
    # The first block stops the job and pauses backfill; the banner flag needs 3 blocked runs in a row.
    assert res["blocked_day"] == "2026-10-01" and active_pause(storage) is not None
    assert read_sources(storage)["rpscrape"]["blocked"] is False
    for day in days[1:]:
        ingest_results(storage, [day], BlockedScraper(), regions=["gb"], bsp_fetcher=None)
    assert read_sources(storage)["rpscrape"]["blocked"] is True
    ok = FakeScraper()
    ok.name = "rpscrape"
    ingest_results(storage, days[:1], ok, regions=["gb"], bsp_fetcher=None)
    assert read_sources(storage)["rpscrape"]["blocked"] is False


def test_ingest_cards_past_and_live(storage):
    s = FakeScraper()
    ingest_results(storage, DAYS, s, bsp_fetcher=None)
    out = ingest_cards(storage, DAYS[1], s)
    assert out["source"] == "results_sp" and out["races"] > 0
    races, runners = load_cards(storage, DAYS[1])
    assert "declared_runners" in races.columns and "position" not in runners.columns
    today = london_date()
    live = ingest_cards(storage, today, s)
    assert live["source"] == "rpscrape_card"
    assert storage.exists(cards_key(today, "runners"))
    assert any(k.startswith(f"prices/date={today.isoformat()}/snap_") for k in storage.list("prices/"))


def test_settlement(storage):
    s = FakeScraper()
    ingest_results(storage, DAYS[:1], s, regions=["gb"], bsp_fetcher=None)
    races, runners = load_results(storage)
    winner = runners[runners.won == 1].iloc[0]
    loser = runners[(runners.won == 0) & (runners.race_id == winner.race_id)].iloc[0]
    rows = []
    for hid, price in ((winner.horse_id, 5.0), (loser.horse_id, 4.0), (999999, 3.0)):
        rows.append({c: np.nan for c in PAPER_COLS} | {
            "race_id": winner.race_id, "horse_id": hid, "date": pd.Timestamp(DAYS[0]), "course": "X",
            "off_time_london": "13:00", "horse": "H", "code": "flat", "p_final": 0.3, "price": price, "ev": 0.2,
            "stake_level": 1.0, "stake_kelly": 10.0, "result": "pending", "settled_utc": pd.NaT,
        })  # fmt: skip
    _write(storage, pd.DataFrame(rows))
    assert settle(storage, DAYS[:1]) == 3
    bets = read_bets(storage).set_index("horse_id")
    assert bets.loc[winner.horse_id, "result"] == "won"
    assert bets.loc[winner.horse_id, "pnl_level_price"] == 4.0
    assert bets.loc[winner.horse_id, "pnl_kelly_price"] == 40.0
    assert bets.loc[loser.horse_id, "pnl_level_price"] == -1.0
    assert bets.loc[999999, "result"] == "void" and bets.loc[999999, "pnl_level_price"] == 0.0
    before = storage.read_bytes("paper/bets.parquet")
    assert settle(storage, DAYS[:1]) == 0
    assert storage.read_bytes("paper/bets.parquet") == before


def test_reparse_rebuilds_from_raw_and_keeps_bsp(storage):
    import datetime as dt

    from racepred.data import load_results
    from racepred.pipeline.ingest_results import ingest_results, reparse_results
    from racepred.sources.fake import FakeScraper

    day = dt.date(2026, 10, 3)
    ingest_results(storage, [day], FakeScraper(), bsp_fetcher=None)
    races, runners = load_results(storage)
    runners = runners.copy()
    runners["bsp"] = 4.2  # as if matched from Betfair earlier
    from racepred.pipeline.ingest_results import replace_races

    replace_races(storage, races, runners)
    res = reparse_results(storage, day, day)
    assert res["files"] >= 1 and res["runners"] == len(runners)
    r2, u2 = load_results(storage)
    assert len(r2) == len(races) and (u2["bsp"] == 4.2).all()
