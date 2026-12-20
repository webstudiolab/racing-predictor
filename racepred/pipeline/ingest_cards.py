"""Racecard ingestion (today's declarations) and the morning price snapshot."""

from __future__ import annotations

import datetime as dt
import gzip

import pandas as pd

from racepred.clock import london_date, nominal_daily_utc
from racepred.config import cfg
from racepred.data import cards_key, load_results
from racepred.schema import PRICE_COLS, conform
from racepred.sources.rpscrape_parse import cards_from_results, parse_racecards
from racepred.sources.rpscrape_runner import ScrapeError, Scraper
from racepred.status import record_source
from racepred.storage import Storage


def price_snapshot_key(day: dt.date, captured: pd.Timestamp) -> str:
    return f"prices/date={day.isoformat()}/snap_{captured.tz_convert('UTC'):%H%M%S}.parquet"


def ingest_cards(storage: Storage, day: dt.date, scraper: Scraper) -> dict:
    """Store cards for `day`. Live dates come from rpscrape racecards; past dates are rebuilt from results."""
    regions = [r.upper() for r in cfg("regions_collect")]
    source = "rpscrape_card"
    rp_requests = None
    if day >= london_date():
        try:
            data = scraper.racecards_json(day, regions)
        except ScrapeError as e:
            record_source(
                storage, "rpscrape_card", ok=False, error=str(e), counts_for_block=e.kind == "blocked"
            )
            if e.kind == "blocked":
                from racepred.pipeline.pause import pause_backfill

                pause_backfill(storage, str(e))
            raise
        rp_requests = getattr(scraper, "last_requests", None)
        storage.write_bytes(f"raw/racecards/{day.isoformat()}.json.gz", gzip.compress(data, mtime=0))
        races, runners = parse_racecards(data, regions)
        record_source(storage, "rpscrape_card", ok=True, rp_requests=rp_requests)
    else:
        hr, hu = load_results(storage, day, day)
        if hr.empty:
            return {"races": 0, "runners": 0, "source": "none"}
        races, runners = cards_from_results(hr, hu)
        source = "results_sp"
    races = races.sort_values("race_id", kind="mergesort")
    runners = fill_card_sex(storage, runners.sort_values(["race_id", "horse_id"], kind="mergesort"), day)
    storage.write_parquet(cards_key(day, "races"), races)
    storage.write_parquet(cards_key(day, "runners"), runners)
    morning = runners[runners["morning_price"].notna()]
    if len(morning):
        captured = nominal_daily_utc(day)
        snap = pd.DataFrame(
            {
                "race_id": morning["race_id"],
                "horse_id": morning["horse_id"],
                "captured_utc": captured,
                "source": source,
                "price_decimal": morning["morning_price"],
                "non_runner": morning["non_runner"],
            }
        )
        storage.write_parquet(price_snapshot_key(day, captured), conform(snap, PRICE_COLS))
    return {"races": len(races), "runners": len(runners), "source": source, "rp_requests": rp_requests}


def fill_card_sex(storage: Storage, runners: pd.DataFrame, day: dt.date) -> pd.DataFrame:
    """Cards without profiles may lack sex: use the horse's last known sex from results."""
    if runners.empty or runners["sex"].notna().all():
        return runners
    _, hu = load_results(storage, day - dt.timedelta(days=730), day - dt.timedelta(days=1))
    if hu.empty:
        return runners
    last = hu.dropna(subset=["sex"]).drop_duplicates("horse_id", keep="last").set_index("horse_id")["sex"]
    out = runners.copy()
    out["sex"] = out["sex"].fillna(out["horse_id"].map(last)).astype("string")
    return out
