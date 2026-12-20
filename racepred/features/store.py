"""Building and storing historic and daily features (spec 6.1 features/...)."""

from __future__ import annotations

import datetime as dt

import pandas as pd

from racepred.data import load_cards, load_results
from racepred.features.build import build_features
from racepred.storage import Storage


def hist_key(year: int) -> str:
    return f"features/hist/year={year:04d}/data.parquet"


def day_key(day: dt.date) -> str:
    return f"features/day/date={day.isoformat()}/data.parquet"


def build_hist_features(
    storage: Storage, years: list[int] | None = None, half_life: float | None = None, k: float | None = None
) -> pd.DataFrame:
    races, runners = load_results(storage)
    if races.empty:
        return pd.DataFrame()
    feats = build_features(races, runners, half_life=half_life, k=k)
    feats["date"] = pd.to_datetime(feats["date"])
    for y, g in feats.groupby(feats["date"].dt.year):
        if years is None or y in years:
            storage.write_parquet(hist_key(int(y)), g.reset_index(drop=True))
    return feats


def load_hist_features(storage: Storage) -> pd.DataFrame:
    df = storage.read_parquets("features/hist/")
    if len(df):
        df["date"] = pd.to_datetime(df["date"])
    return df


def build_day_features(
    storage: Storage, day: dt.date, half_life: float | None = None, k: float | None = None
) -> pd.DataFrame:
    """Features for the card on `day`, using only results dated before `day`."""
    cr, cu = load_cards(storage, day)
    if cr.empty:
        return pd.DataFrame()
    hr, hu = load_results(storage, None, day - dt.timedelta(days=1))
    races = pd.concat([x for x in (hr, cr) if len(x)], ignore_index=True)
    runners = pd.concat([x for x in (hu, cu) if len(x)], ignore_index=True)
    feats = build_features(races, runners, half_life=half_life, k=k)
    feats = feats[feats["race_id"].isin(cr["race_id"])].reset_index(drop=True)
    storage.write_parquet(day_key(day), feats)
    return feats
