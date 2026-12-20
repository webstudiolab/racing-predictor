"""Price refresh for races starting within the lookahead window (spec 11.3)."""

from __future__ import annotations

import datetime as dt

from racepred.clock import london_date, now_utc, races_due_for_refresh
from racepred.data import load_cards
from racepred.pipeline.ingest_cards import price_snapshot_key
from racepred.sources.prices import PriceProvider, choose_provider
from racepred.sources.rpscrape_runner import ScrapeError, Scraper, get_scraper
from racepred.status import record_source, recorded_run
from racepred.storage import Storage


def refresh_prices(
    storage: Storage,
    now: dt.datetime | None = None,
    scraper: Scraper | None = None,
    provider: PriceProvider | None = None,
    force: bool = False,
) -> dict:
    now = now or now_utc()
    day = london_date(now)
    races, runners = load_cards(storage, day)
    due = races_due_for_refresh(now, races)
    if force and due.empty and len(races):
        due = races[races["region"].astype(str).str.upper() == "GB"]
        due = due[due["off_utc"] > now] if len(due) else due
    if due.empty:
        return {"status": "skipped", "message": "no races due"}
    scraper = scraper or get_scraper()
    provider = provider or choose_provider(storage, scraper, races, runners)
    race_ids = [int(r) for r in due["race_id"]]
    try:
        prices = provider.get_prices(race_ids)
        if provider.name != "none":
            record_source(storage, provider.name, ok=True, counts_for_block=False)
    except Exception as e:  # noqa: BLE001
        if isinstance(e, ScrapeError) and e.kind == "blocked":
            from racepred.pipeline.pause import pause_backfill

            pause_backfill(storage, str(e))
        record_source(
            storage, provider.name, ok=False, error=repr(e), counts_for_block=provider.name == "rpscrape_card"
        )
        prices = None
    rows = 0
    if prices is not None and len(prices):
        captured = prices["captured_utc"].iloc[0]
        storage.write_parquet(price_snapshot_key(day, captured), prices)
        rows = len(prices)
    from racepred.predict.predict import predict_day

    preds = predict_day(storage, day, run_kind="refresh", race_ids=race_ids, created=now)
    return {
        "status": "ok",
        "races": len(race_ids),
        "prices": rows,
        "predictions": len(preds),
        "provider": provider.name,
        "rp_requests": provider.rp_requests,
    }


def run_refresh(storage: Storage, force: bool = False, now: dt.datetime | None = None) -> dict:
    with recorded_run(storage, "refresh-prices") as rec:
        res = refresh_prices(storage, now=now, force=force)
        rec.status = "skipped" if res["status"] == "skipped" else "ok"
        rec.rows = int(res.get("predictions", 0))
        rec.note(str({k: v for k, v in res.items() if k != "status"}))
    return res
