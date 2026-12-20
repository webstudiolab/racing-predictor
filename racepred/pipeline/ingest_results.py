"""Results ingestion: scrape, store raw, parse, enrich BSP, upsert clean partitions."""

from __future__ import annotations

import datetime as dt
import logging
import os
from collections.abc import Callable

import pandas as pd

from racepred.config import cfg
from racepred.data import month_key, raw_results_key
from racepred.schema import RACE_COLS, RUNNER_COLS, conform
from racepred.sources.rpscrape_parse import parse_results
from racepred.sources.rpscrape_runner import ScrapeError, Scraper
from racepred.status import read_sources, record_source, recorded_run
from racepred.storage import Storage

log = logging.getLogger(__name__)

BspFetcher = Callable[[dt.date, str], pd.DataFrame]


def default_bsp_fetcher(storage: Storage) -> BspFetcher | None:
    if os.environ.get("RACEPRED_SOURCE", "").lower() == "fake":
        return None
    state = read_sources(storage).get("betfair_sp", {})
    if state.get("enabled") is False:
        return None
    from racepred.sources.betfair_sp import fetch_bsp

    return fetch_bsp


def replace_races(storage: Storage, races: pd.DataFrame, runners: pd.DataFrame) -> int:
    """Upsert by race: every race in `races` fully replaces its old race row and runner rows."""
    if races.empty:
        return 0
    races = conform(races, RACE_COLS)
    runners = conform(runners, RUNNER_COLS)
    races["_y"] = races["date"].dt.year
    races["_m"] = races["date"].dt.month
    written = 0
    for (y, m), rg in races.groupby(["_y", "_m"]):
        rg = rg.drop(columns=["_y", "_m"])
        ids = set(rg["race_id"])
        rk, uk = month_key("races", y, m), month_key("runners", y, m)
        old_r = storage.read_parquet_or_empty(rk)
        old_u = storage.read_parquet_or_empty(uk)
        new_u = runners[runners["race_id"].isin(ids)]
        if len(old_r):
            old_r = old_r[~old_r["race_id"].isin(ids)]
        if len(old_u):
            old_u = old_u[~old_u["race_id"].isin(ids)]
        out_r = pd.concat([x for x in (old_r, rg) if len(x)], ignore_index=True)
        out_u = pd.concat([x for x in (old_u, new_u) if len(x)], ignore_index=True)
        out_r = conform(out_r, RACE_COLS).sort_values("race_id", kind="mergesort")
        out_u = conform(out_u, RUNNER_COLS).sort_values(["race_id", "horse_id"], kind="mergesort")
        storage.write_parquet(rk, out_r)
        storage.write_parquet(uk, out_u)
        written += len(new_u)
    return written


def ingest_day(
    storage: Storage,
    day: dt.date,
    region: str,
    scraper: Scraper,
    bsp_fetcher: BspFetcher | None = None,
) -> tuple[int, int]:
    """Scrape one date and region. Returns (races, runners). Raises ScrapeError on failure."""
    data = scraper.results_csv(day, region)
    storage.write_bytes(raw_results_key(day, region), data)
    races, runners = parse_results(data)
    if len(races) and bsp_fetcher is not None:
        try:
            from racepred.sources.betfair_sp import enrich_bsp

            runners = enrich_bsp(races, runners, bsp_fetcher(day, region))
            record_source(storage, "betfair_sp", ok=True, counts_for_block=False)
        except Exception as e:  # noqa: BLE001
            record_source(storage, "betfair_sp", ok=False, error=repr(e), counts_for_block=False)
    n = replace_races(storage, races, runners)
    return len(races), n


def ingest_results(
    storage: Storage,
    days: list[dt.date],
    scraper: Scraper,
    regions: list[str] | None = None,
    bsp_fetcher: BspFetcher | None | str = "default",
) -> dict:
    regions = regions or list(cfg("regions_collect"))
    if bsp_fetcher == "default":
        bsp_fetcher = default_bsp_fetcher(storage)
    summary = {"races": 0, "runners": 0, "failures": []}
    for day in days:
        for region in regions:
            try:
                r, n = ingest_day(storage, day, region, scraper, bsp_fetcher)  # type: ignore[arg-type]
                summary["races"] += r
                summary["runners"] += n
                record_source(storage, scraper.name, ok=True)
            except ScrapeError as e:
                summary["failures"].append(f"{day} {region}: {e.kind}")
                state = record_source(
                    storage,
                    scraper.name,
                    ok=False,
                    error=str(e),
                    counts_for_block=e.kind in ("blocked", "empty"),
                )
                if e.kind == "blocked" or state.get("blocked"):
                    # Rule 6: stop at the first block (HTTP 406 or other) and pause all backfill for
                    # block_pause_hours; backfill resumes from this day after the pause.
                    from racepred.pipeline.pause import pause_backfill

                    pause_backfill(storage, str(e), blocked_day=day)
                    summary["blocked"] = True
                    summary["blocked_day"] = day.isoformat()
                    return summary
    return summary


def reparse_results(storage: Storage, start: dt.date, end: dt.date) -> dict:
    """Rebuild clean races and runners from stored raw CSVs, with no network use.

    Used after a parser fix so that Racing Post is not asked again. BSP already matched is kept.
    """
    from racepred.data import load_results

    _, old = load_results(storage, start, end)
    bsp = old.dropna(subset=["bsp"]).set_index(["race_id", "horse_id"])["bsp"] if len(old) else None
    summary = {"files": 0, "races": 0, "runners": 0}
    with recorded_run(storage, "reparse") as rec:
        day = start
        while day <= end:
            for region in cfg("regions_collect"):
                key = raw_results_key(day, region)
                if not storage.exists(key):
                    continue
                races, runners = parse_results(storage.read_bytes(key))
                if bsp is not None and len(runners):
                    idx = pd.MultiIndex.from_frame(runners[["race_id", "horse_id"]])
                    runners["bsp"] = runners["bsp"].fillna(
                        pd.Series(bsp.reindex(idx).to_numpy(), index=runners.index)
                    )
                summary["files"] += 1
                summary["races"] += len(races)
                summary["runners"] += replace_races(storage, races, runners)
            day += dt.timedelta(days=1)
        rec.rows = summary["runners"]
        rec.note(f"{start}..{end} files={summary['files']}")
    return summary
