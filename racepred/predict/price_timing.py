"""Price timing: how prices move from the morning card to the last refresh before the off, and what
the value flags would have made at each price (morning, last pre-off, industry SP, Betfair SP).

Used by the Value and paper bets page and by `racepred price-timing`, so both show the same figures.
"""

from __future__ import annotations

import datetime as dt
import re

import numpy as np
import pandas as pd

from racepred.clock import nominal_daily_utc
from racepred.data import load_cards
from racepred.pipeline.settle import read_bets
from racepred.storage import Storage

MIN_BETS = 200
# Cards rebuilt from results for past dates carry SP as the "morning price": not a real morning card.
NOT_MORNING_SOURCES = {"results_sp"}
SNAP_RE = re.compile(r"^prices/date=(\d{4}-\d{2}-\d{2})/.+\.parquet$")
PATH_COLS = [
    "date", "race_id", "horse_id", "code", "course", "off_time_london", "horse",
    "morning_price", "last_price", "refreshes", "changes", "avg_change_pct", "net_move_pct",
]  # fmt: skip
BASES = [
    ("Morning price (Racing Post forecast)", "pnl_morning"),
    ("Last pre-off price", "pnl_level_price"),
    ("Industry SP", "pnl_level_sp"),
    ("Betfair SP", "pnl_level_bsp"),
]


def _in_range(day: dt.date, start: dt.date | None, end: dt.date | None) -> bool:
    return (start is None or day >= start) and (end is None or day <= end)


def snapshot_dates(
    storage: Storage, start: dt.date | None = None, end: dt.date | None = None
) -> list[dt.date]:
    days = set()
    for k in storage.list("prices/"):
        m = SNAP_RE.match(k)
        if m:
            d = dt.date.fromisoformat(m.group(1))
            if _in_range(d, start, end):
                days.add(d)
    return sorted(days)


def _day_snapshots(storage: Storage, day: dt.date) -> pd.DataFrame:
    keys = [k for k in storage.list(f"prices/date={day.isoformat()}/") if k.endswith(".parquet")]
    if not keys:
        return pd.DataFrame()
    p = pd.concat([storage.read_parquet(k) for k in keys], ignore_index=True)
    p["captured_utc"] = pd.to_datetime(p["captured_utc"], utc=True)
    return p


def _runner_path(prices: np.ndarray) -> tuple[int, float, float]:
    """(changes, mean absolute change %, net move %) along one runner's price sequence."""
    prev, nxt = prices[:-1], prices[1:]
    moved = ~np.isclose(prev, nxt, rtol=0, atol=1e-6)
    changes = int(moved.sum())
    avg = float(np.mean(np.abs(nxt[moved] / prev[moved] - 1)) * 100) if changes else 0.0
    net = float((prices[-1] / prices[0] - 1) * 100)
    return changes, avg, net


def price_paths(
    storage: Storage, start: dt.date | None = None, end: dt.date | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per runner with a real morning card price: the morning price and every snapshot before the off.

    Returns (paths, morning): `paths` has one row per runner with at least one refresh before the off;
    `morning` has the morning price of every runner with one (used to settle bets at the morning price).
    """
    rows, morning_rows = [], []
    for day in snapshot_dates(storage, start, end):
        snaps = _day_snapshots(storage, day)
        if snaps.empty:
            continue
        races, runners = load_cards(storage, day)
        if races.empty:
            continue
        nominal = nominal_daily_utc(day)
        m = snaps[(snaps["captured_utc"] == nominal) & ~snaps["source"].astype(str).isin(NOT_MORNING_SOURCES)]
        m = m[(m["price_decimal"] > 1) & ~m["non_runner"].astype(bool)]
        if m.empty:
            continue
        info = races[["race_id", "code", "course", "off_time_london", "off_utc"]].merge(
            runners[["race_id", "horse_id", "horse"]], on="race_id"
        )
        info["off_utc"] = pd.to_datetime(info["off_utc"], utc=True)
        morning = m[["race_id", "horse_id", "price_decimal"]].rename(
            columns={"price_decimal": "morning_price"}
        )
        morning_rows.append(morning.assign(date=pd.Timestamp(day)))
        later = snaps[(snaps["captured_utc"] > nominal)].merge(info[["race_id", "horse_id", "off_utc"]])
        later = later[(later["captured_utc"] < later["off_utc"]) & (later["price_decimal"] > 1)]
        later = later[~later["non_runner"].astype(bool)]
        later = later.sort_values(["race_id", "horse_id", "captured_utc"], kind="mergesort")
        by_runner = {k: g["price_decimal"].to_numpy(float) for k, g in later.groupby(["race_id", "horse_id"])}
        details = info.set_index(["race_id", "horse_id"])
        for r in morning.itertuples(index=False):
            key = (int(r.race_id), int(r.horse_id))
            refresh = by_runner.get(key)
            if refresh is None or key not in details.index:
                continue
            seq = np.concatenate([[float(r.morning_price)], refresh])
            changes, avg, net = _runner_path(seq)
            d = details.loc[key]
            rows.append(
                {
                    "date": pd.Timestamp(day),
                    "race_id": key[0],
                    "horse_id": key[1],
                    "code": d["code"],
                    "course": d["course"],
                    "off_time_london": d["off_time_london"],
                    "horse": d["horse"],
                    "morning_price": float(r.morning_price),
                    "last_price": float(seq[-1]),
                    "refreshes": len(refresh),
                    "changes": changes,
                    "avg_change_pct": avg,
                    "net_move_pct": net,
                }
            )
    paths = pd.DataFrame(rows, columns=PATH_COLS)
    morning = (
        pd.concat(morning_rows, ignore_index=True)
        if morning_rows
        else pd.DataFrame(columns=["race_id", "horse_id", "morning_price", "date"])
    )
    return paths, morning


def movement_summary(paths: pd.DataFrame) -> dict:
    n = len(paths)
    if not n:
        return {"runners": 0, "races": 0, "days": 0}
    moved = paths[paths["changes"] > 0]
    return {
        "runners": n,
        "races": int(paths["race_id"].nunique()),
        "days": int(paths["date"].nunique()),
        "share_changed": len(moved) / n,
        "changes_per_runner": float(paths["changes"].mean()),
        "avg_change_pct": float(moved["avg_change_pct"].mean()) if len(moved) else 0.0,
        "avg_abs_net_move_pct": float(paths["net_move_pct"].abs().mean()),
        "share_shortened": float((paths["net_move_pct"] < 0).mean()),
        "share_drifted": float((paths["net_move_pct"] > 0).mean()),
    }


def bet_comparison(bets: pd.DataFrame, morning: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Level stake profit of settled (won or lost) value flag bets at each price."""
    settled = bets[bets["result"].isin(["won", "lost"])].copy()
    if len(morning):
        settled = settled.merge(
            morning[["race_id", "horse_id", "morning_price"]].drop_duplicates(["race_id", "horse_id"]),
            on=["race_id", "horse_id"],
            how="left",
        )
    else:
        settled["morning_price"] = np.nan
    won = settled["result"] == "won"
    mp = pd.to_numeric(settled["morning_price"], errors="coerce")
    settled["pnl_morning"] = np.where(mp.notna(), np.where(won, mp - 1, -1.0), np.nan)
    have_all = settled[[c for _, c in BASES]].notna().all(axis=1)
    rows = []
    for label, col in BASES:
        x = pd.to_numeric(settled[col], errors="coerce")
        has = x.notna()
        n = int(has.sum())
        common = x[have_all]
        rows.append(
            {
                "Price": label,
                "Bets": n,
                "Winners": int((won & has).sum()),
                "Profit (pts)": float(x[has].sum()) if n else np.nan,
                "ROI": float(x[has].sum() / n) if n else np.nan,
                "Profit, bets with all four prices (pts)": float(common.sum()) if have_all.any() else np.nan,
                "ROI, bets with all four prices": float(common.mean()) if have_all.any() else np.nan,
            }
        )
    cover = {
        "bets": len(settled),
        "races": int(settled["race_id"].nunique()) if len(settled) else 0,
        "days": int(pd.to_datetime(settled["date"]).dt.normalize().nunique()) if len(settled) else 0,
        "bets_with_all_four": int(have_all.sum()),
    }
    return pd.DataFrame(rows), cover


def price_timing_report(
    storage: Storage,
    start: dt.date | None = None,
    end: dt.date | None = None,
    codes: list[str] | None = None,
) -> dict:
    paths, morning = price_paths(storage, start, end)
    bets = read_bets(storage)
    if len(bets):
        bets["date"] = pd.to_datetime(bets["date"])
        bets = bets[[_in_range(d.date(), start, end) for d in bets["date"]]]
    if codes is not None:
        paths = paths[paths["code"].isin(codes)]
        bets = bets[bets["code"].isin(codes)]
    table, cover = bet_comparison(bets, morning)
    warning = None
    if cover["bets"] < MIN_BETS:
        warning = (
            f"Only {cover['bets']} settled value flag bets (fewer than {MIN_BETS}): "
            "the profit comparison is mostly noise so far."
        )
    return {
        "movement": movement_summary(paths),
        "runners": paths,
        "bets": table,
        "bet_coverage": cover,
        "warning": warning,
    }


def _pct(x: float | None) -> str:
    return "–" if x is None or pd.isna(x) else f"{x:.1%}"


def format_report(rep: dict) -> list[str]:
    """Plain text lines for the CLI."""
    mv, cov = rep["movement"], rep["bet_coverage"]
    out = ["Price timing", "", "1. Price moves, morning card to last refresh before the off"]
    if not mv["runners"]:
        out.append("   No runners with a morning card price and a refresh before the off.")
    else:
        out += [
            f"   Covers {mv['runners']} runners in {mv['races']} races on {mv['days']} days.",
            f"   Price changed at least once: {_pct(mv['share_changed'])} of runners",
            f"   Changes per runner: {mv['changes_per_runner']:.2f}",
            f"   Average size of a change: {mv['avg_change_pct']:.1f}%",
            f"   Average move, morning to last pre-off (either way): {mv['avg_abs_net_move_pct']:.1f}%",
            f"   Shortened: {_pct(mv['share_shortened'])}, drifted: {_pct(mv['share_drifted'])}",
        ]
    out += [
        "",
        "2. Value flags: level stake profit at each price",
        f"   Covers {cov['bets']} settled bets in {cov['races']} races on {cov['days']} days "
        f"({cov['bets_with_all_four']} have all four prices).",
    ]
    t = rep["bets"]
    w = max(len(p) for p in t["Price"])
    out.append(
        f"   {'Price':<{w}}  {'Bets':>5}  {'Won':>4}  {'Profit':>8}  {'ROI':>7}  {'ROI (all four)':>14}"
    )
    for r in t.itertuples(index=False):
        profit = "–" if pd.isna(r[3]) else f"{r[3]:.2f}"
        out.append(f"   {r[0]:<{w}}  {r[1]:>5}  {r[2]:>4}  {profit:>8}  {_pct(r[4]):>7}  {_pct(r[6]):>14}")
    if rep["warning"]:
        out += ["", f"WARNING: {rep['warning']}"]
    return out
