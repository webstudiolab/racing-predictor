"""Read helpers over the storage layout (spec 6.1)."""

from __future__ import annotations

import datetime as dt

import pandas as pd

from racepred.config import cfg
from racepred.storage import Storage


def month_key(table: str, year: int, month: int) -> str:
    return f"clean/{table}/year={year:04d}/month={month:02d}/data.parquet"


def raw_results_key(day: dt.date, region: str) -> str:
    return f"raw/results/{day:%Y}/{day:%m}/{day.isoformat()}_{region}.csv.gz"


def cards_key(day: dt.date, table: str) -> str:
    return f"cards/date={day.isoformat()}/{table}.parquet"


def months_between(start: dt.date, end: dt.date) -> list[tuple[int, int]]:
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _partition_months(storage: Storage, table: str) -> list[tuple[int, int]]:
    out = []
    for k in storage.list(f"clean/{table}/"):
        parts = dict(p.split("=") for p in k.split("/") if "=" in p)
        if "year" in parts and "month" in parts:
            out.append((int(parts["year"]), int(parts["month"])))
    return sorted(set(out))


def load_results(
    storage: Storage, start: dt.date | None = None, end: dt.date | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Races and runners with start <= date <= end (inclusive; None means open)."""
    months = _partition_months(storage, "races")
    if start:
        months = [m for m in months if m >= (start.year, start.month)]
    if end:
        months = [m for m in months if m <= (end.year, end.month)]
    races = [
        storage.read_parquet(month_key("races", y, m))
        for y, m in months
        if storage.exists(month_key("races", y, m))
    ]
    runners = [
        storage.read_parquet(month_key("runners", y, m))
        for y, m in months
        if storage.exists(month_key("runners", y, m))
    ]
    races_df = (
        pd.concat([r for r in races if len(r)], ignore_index=True)
        if any(len(r) for r in races)
        else pd.DataFrame()
    )
    runners_df = (
        pd.concat([r for r in runners if len(r)], ignore_index=True)
        if any(len(r) for r in runners)
        else pd.DataFrame()
    )
    if races_df.empty:
        return races_df, runners_df
    races_df["date"] = pd.to_datetime(races_df["date"])
    if start:
        races_df = races_df[races_df["date"] >= pd.Timestamp(start)]
    if end:
        races_df = races_df[races_df["date"] <= pd.Timestamp(end)]
    runners_df = runners_df[runners_df["race_id"].isin(races_df["race_id"])]
    return races_df.reset_index(drop=True), runners_df.reset_index(drop=True)


def load_cards(storage: Storage, day: dt.date) -> tuple[pd.DataFrame, pd.DataFrame]:
    return storage.read_parquet_or_empty(cards_key(day, "races")), storage.read_parquet_or_empty(
        cards_key(day, "runners")
    )


def result_dates(storage: Storage) -> list[dt.date]:
    races, _ = load_results(storage)
    if races.empty:
        return []
    return sorted({d.date() for d in pd.to_datetime(races["date"])})


def history_complete(storage: Storage) -> bool:
    """True once the backfill is done: its state says so, or results reach back to history_start."""
    if (storage.read_json("state/backfill.json") or {}).get("done"):
        return True
    dates = result_dates(storage)
    start = dt.date.fromisoformat(cfg("history_start"))
    return bool(dates) and dates[0] <= start + dt.timedelta(days=31)


def history_span_months(storage: Storage) -> float:
    dates = result_dates(storage)
    if not dates:
        return 0.0
    return (dates[-1] - dates[0]).days / 30.44
