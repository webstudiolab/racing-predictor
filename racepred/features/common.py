"""Shared helpers for leakage-safe features.

Every look-back uses either (a) per-horse lags masked to strictly earlier dates, or (b) `window_sums`,
which sums event rows with start <= date < end via cumulative sums and `merge_asof` with
allow_exact_matches=False. Neither can see rows dated on or after the target's race date.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

NULL_KEY = -(2**62)


def window_sums(
    events: pd.DataFrame,
    targets: pd.DataFrame,
    keys: list[str],
    values: list[str],
    start_col: str | None,
    end_col: str,
) -> pd.DataFrame:
    """For each target row, sum `values` over events with matching `keys` and start <= event.date < end.

    events: keys + ['date'] + values. targets: keys + [start_col, end_col]. start_col None means no lower bound.
    Returns a frame aligned to targets.index with one column per value (0 when nothing matched,
    NaN when a key is null).
    """
    ev = events[keys + ["date", *values]].copy()
    tg = targets[keys + ([start_col] if start_col else []) + [end_col]].copy()
    null_target = tg[keys].isna().any(axis=1)
    for k in keys:
        ev[k] = pd.to_numeric(ev[k], errors="coerce").fillna(NULL_KEY).astype("int64")
        tg[k] = pd.to_numeric(tg[k], errors="coerce").fillna(NULL_KEY).astype("int64")
    ev = ev.groupby(keys + ["date"], sort=False)[values].sum().reset_index()
    ev = ev.sort_values(keys + ["date"], kind="mergesort")
    cum = ev.groupby(keys, sort=False)[values].cumsum()
    ev[[f"_c_{v}" for v in values]] = cum.to_numpy()
    ev = ev.drop(columns=values).sort_values("date", kind="mergesort")
    ev["date"] = ev["date"].astype("datetime64[ns]")
    cum_cols = [f"_c_{v}" for v in values]

    def before(col: str) -> pd.DataFrame:
        t = tg[keys + [col]].copy()
        t["_i"] = np.arange(len(t))
        t[col] = pd.to_datetime(t[col]).astype("datetime64[ns]")
        t = t.sort_values(col, kind="mergesort")
        m = pd.merge_asof(
            t, ev, left_on=col, right_on="date", by=keys, allow_exact_matches=False, direction="backward"
        )
        m = m.sort_values("_i")
        return m[cum_cols].fillna(0.0).to_numpy()

    total = before(end_col)
    if start_col:
        total = total - before(start_col)
    out = pd.DataFrame(total, columns=values, index=targets.index)
    out.loc[null_target.to_numpy()] = np.nan
    return out


def shrunk_rate(wins: pd.Series, runs: pd.Series, prior: pd.Series | float, k: float) -> pd.Series:
    return (wins + k * prior) / (runs + k)


def shrunk_ae(wins: pd.Series, expected: pd.Series, k: float) -> pd.Series:
    return (wins + k) / (expected + k)


def lag(df: pd.DataFrame, col: str, k: int, by: str = "horse_id") -> pd.Series:
    return df.groupby(by, sort=False)[col].shift(k)


def market_probs(df: pd.DataFrame, price_col: str = "sp_decimal", race_col: str = "race_id") -> pd.Series:
    inv = 1.0 / pd.to_numeric(df[price_col], errors="coerce").where(lambda s: s > 1)
    total = inv.groupby(df[race_col]).transform("sum")
    return inv / total
