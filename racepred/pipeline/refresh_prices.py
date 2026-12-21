"""Price refresh for races starting within the lookahead window (spec 11.3)."""

from __future__ import annotations

import datetime as dt

import pandas as pd

from racepred.clock import london_date, now_utc, races_due_for_refresh
from racepred.config import cfg
from racepred.data import load_cards
from racepred.pipeline.ingest_cards import price_snapshot_key
from racepred.sources.prices import PriceProvider, choose_provider
from racepred.sources.rpscrape_runner import ScrapeError, Scraper, get_scraper
from racepred.status import append_run, read_runs, record_source, recorded_run, utcnow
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


def last_refresh_within(storage: Storage, now: dt.datetime, minutes: float) -> pd.Timestamp | None:
    """Start time of an ok refresh-prices run in the last `minutes`, if any."""
    runs = read_runs(storage)
    if runs.empty:
        return None
    ok = runs[(runs["job"] == "refresh-prices") & (runs["status"] == "ok")]
    if ok.empty:
        return None
    last = pd.to_datetime(ok["started_utc"], utc=True).max()
    t = pd.Timestamp(now)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return last if t - pd.Timedelta(minutes=minutes) < last <= t else None


def run_refresh(storage: Storage, force: bool = False, now: dt.datetime | None = None) -> dict:
    """Without --force, skip if a refresh ran in the last refresh_min_gap_minutes. The Worker and the
    fallback schedules can both start one; this keeps it to one refresh per 15 minute slot.
    With price_refresh_enabled false, record a skipped run and stop before any request (even forced)."""
    if not cfg("price_refresh_enabled"):
        msg = "price refresh disabled (price_refresh_enabled: false)"
        append_run(storage, "refresh-prices", utcnow(), "skipped", 0, msg)
        return {"status": "skipped", "message": msg}
    if not force:
        gap = float(cfg("schedule", "refresh_min_gap_minutes"))
        last = last_refresh_within(storage, now or now_utc(), gap)
        if last is not None:
            msg = f"a refresh ran at {last.isoformat()}, within {gap:g} minutes"
            append_run(storage, "refresh-prices", utcnow(), "skipped", 0, msg)
            return {"status": "skipped", "message": msg}
    with recorded_run(storage, "refresh-prices") as rec:
        res = refresh_prices(storage, now=now, force=force)
        rec.status = "skipped" if res["status"] == "skipped" else "ok"
        rec.rows = int(res.get("predictions", 0))
        rec.note(str({k: v for k, v in res.items() if k != "status"}))
    return res
