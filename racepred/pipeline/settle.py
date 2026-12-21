"""Paper bets (spec 6.7): creation from final pre-off predictions, and settlement against results."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from racepred.data import load_results
from racepred.storage import Storage

PAPER_KEY = "paper/bets.parquet"
PAPER_COLS = [
    "race_id", "horse_id", "date", "course", "off_time_london", "horse", "code",
    "p_final", "price", "price_source", "ev", "stake_level", "stake_kelly",
    "result", "sp_decimal", "bsp",
    "pnl_level_price", "pnl_kelly_price", "pnl_level_sp", "pnl_level_bsp", "settled_utc",
]  # fmt: skip


def read_bets(storage: Storage) -> pd.DataFrame:
    df = storage.read_parquet_or_empty(PAPER_KEY)
    return df.reindex(columns=PAPER_COLS) if len(df) else pd.DataFrame(columns=PAPER_COLS)


def _write(storage: Storage, df: pd.DataFrame) -> None:
    # reindex: bets written before price_source existed get it empty.
    df = (
        df.reindex(columns=PAPER_COLS)
        .sort_values(["race_id", "horse_id"], kind="mergesort")
        .reset_index(drop=True)
    )
    for c in ["p_final", "price", "ev", "stake_level", "stake_kelly", "sp_decimal", "bsp",
              "pnl_level_price", "pnl_kelly_price", "pnl_level_sp", "pnl_level_bsp"]:  # fmt: skip
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("float32")
    df["date"] = pd.to_datetime(df["date"])
    df["settled_utc"] = pd.to_datetime(df["settled_utc"], utc=True)
    for c in ["course", "off_time_london", "horse", "code", "result", "price_source"]:
        df[c] = df[c].astype("string")
    storage.write_parquet(PAPER_KEY, df)


def final_predictions(preds: pd.DataFrame, races: pd.DataFrame) -> pd.DataFrame:
    """Per runner, the last prediction created strictly before the off."""
    if preds.empty:
        return preds
    m = preds.merge(races[["race_id", "off_utc"]], on="race_id", how="inner")
    m = m[pd.to_datetime(m["created_utc"], utc=True) < pd.to_datetime(m["off_utc"], utc=True)]
    m = m.sort_values(["race_id", "horse_id", "created_utc"], kind="mergesort")
    return m.drop_duplicates(["race_id", "horse_id"], keep="last").drop(columns=["off_utc"])


def update_paper_bets(storage: Storage, day: dt.date) -> int:
    """Rebuild paper bets for `day` from its predictions (idempotent: same predictions give same bets).
    Already settled bets keep their settlement."""
    from racepred.data import load_cards

    keys = [k for k in storage.list(f"predictions/date={day.isoformat()}/") if "/pred_" in k]
    if not keys:
        return 0
    preds = pd.concat([storage.read_parquet(k) for k in keys], ignore_index=True)
    races, runners = load_cards(storage, day)
    if races.empty:
        return 0
    final = final_predictions(preds, races)
    flagged = final[final["value_flag"].astype(bool)]
    info = races[["race_id", "date", "course", "off_time_london"]].merge(
        runners[["race_id", "horse_id", "horse"]], on="race_id"
    )
    new = flagged.merge(info, on=["race_id", "horse_id"], how="left")
    new = new.assign(
        result="pending", sp_decimal=np.nan, bsp=np.nan, pnl_level_price=np.nan, pnl_kelly_price=np.nan,
        pnl_level_sp=np.nan, pnl_level_bsp=np.nan, settled_utc=pd.NaT,
    )[PAPER_COLS]  # fmt: skip
    old = read_bets(storage)
    day_ts = pd.Timestamp(day)
    if len(old):
        old["date"] = pd.to_datetime(old["date"])
        settled_today = old[(old["date"] == day_ts) & (old["result"] != "pending")]
        keep = old[old["date"] != day_ts]
        # Settled bets on this day stay as they are; only pending ones are recomputed.
        new = new[
            ~new.set_index(["race_id", "horse_id"]).index.isin(
                settled_today.set_index(["race_id", "horse_id"]).index
            )
        ]
        out = pd.concat([x for x in (keep, settled_today, new) if len(x)], ignore_index=True)
    else:
        out = new
    _write(storage, out)
    return len(new)


def settle(storage: Storage, days: list[dt.date], now: pd.Timestamp | None = None) -> int:
    """Settle pending bets on `days` against stored results. Non runners are void."""
    bets = read_bets(storage)
    if bets.empty:
        return 0
    bets["date"] = pd.to_datetime(bets["date"])
    now = now if now is not None else pd.Timestamp.now(tz="UTC").floor("s")
    mask = bets["date"].isin([pd.Timestamp(d) for d in days]) & (bets["result"] == "pending")
    if not mask.any():
        return 0
    races, runners = load_results(storage, min(days), max(days))
    if races.empty:
        return 0
    res = runners.set_index(["race_id", "horse_id"])
    settled = 0
    for i in bets.index[mask]:
        rid, hid = int(bets.at[i, "race_id"]), int(bets.at[i, "horse_id"])
        if rid not in set(races["race_id"]):
            continue
        price, stake_k = float(bets.at[i, "price"]), float(bets.at[i, "stake_kelly"])
        if (rid, hid) not in res.index:
            result, won = "void", None
            sp = bsp = np.nan
        else:
            r = res.loc[(rid, hid)]
            won = int(r["won"]) == 1
            result = "won" if won else "lost"
            sp, bsp = r["sp_decimal"], r["bsp"]
        bets.at[i, "result"] = result
        bets.at[i, "sp_decimal"] = sp
        bets.at[i, "bsp"] = bsp
        if won is None:
            pl = pk = psp = pbsp = 0.0
        else:
            pl = price - 1 if won else -1.0
            pk = stake_k * (price - 1) if won else -stake_k
            psp = (float(sp) - 1 if won else -1.0) if pd.notna(sp) else np.nan
            pbsp = (float(bsp) - 1 if won else -1.0) if pd.notna(bsp) else np.nan
        bets.at[i, "pnl_level_price"] = pl
        bets.at[i, "pnl_kelly_price"] = pk
        bets.at[i, "pnl_level_sp"] = psp
        bets.at[i, "pnl_level_bsp"] = pbsp
        bets.at[i, "settled_utc"] = now
        settled += 1
    _write(storage, bets)
    return settled
