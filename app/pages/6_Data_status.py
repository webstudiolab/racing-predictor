"""Data status: backfill, row counts, sources, runs, bucket size."""

from __future__ import annotations

import pandas as pd
import streamlit as st
import ui

ui.setup_page("Data status")
from racepred.pipeline.backfill import backfill_progress  # noqa: E402

s = ui.storage()
prog = backfill_progress(s)
ui.section("Backfill", "History collection")
pause = prog["pause"]
if pause:
    blocked = (
        f" Blocked on {pause['blocked_day']}; it resumes from that day." if pause.get("blocked_day") else ""
    )
    ui.banner(
        f"Backfill paused until {ui.to_london(pause['paused_until_utc'])} after Racing Post blocked a request."
        f"{blocked} Paused backfill is never retried sooner.",
        "red",
    )
    with st.expander("Block message"):
        st.code(pause.get("pause_reason") or "", language=None)
if prog["done"]:
    label = f"{prog['total_days']:,} of {prog['total_days']:,} days collected (done)"
elif not prog["started"]:
    label = "Not started: the first backfill run starts after the first daily run."
else:
    nxt = prog["resume_day"] or f"{prog['next_month']}-01"
    label = f"{prog['completed_days']:,} of {prog['total_days']:,} days collected, next day {nxt}"
st.progress(min(prog["completed_days"] / prog["total_days"], 1.0), text=label)
c1, c2, c3 = st.columns(3)
c1.metric("Last run", ui.to_london(prog["last_run_utc"]) if prog["last_run_utc"] else "never")
c2.metric("Pace", f"{prog['days_per_day']:.0f} days a day")
c3.metric(
    "Time to finish",
    "done" if prog["done"] else f"about {prog['days_to_finish']:.0f} days",
    help="At the current pace with no pauses. Each pause adds a day.",
)
if prog["failures"]:
    st.caption(f"Days with a failed region: {', '.join(sorted(prog['failures']))}")

races, runners = ui.results()
ui.section("Rows", "Rows by year")
if len(races):
    by = (
        races.assign(year=pd.to_datetime(races["date"]).dt.year)
        .groupby("year")
        .agg(races=("race_id", "size"))
    )
    by["runners"] = (
        runners.merge(races[["race_id", "date"]], on="race_id")
        .assign(year=lambda d: pd.to_datetime(d["date"]).dt.year)
        .groupby("year")
        .size()
    )
    st.dataframe(by, width="stretch")
else:
    st.info("No results yet.")

ui.section("Sources", "Source status")
src = ui.read_json("state/sources.json") or {}
if src:
    st.dataframe(pd.DataFrame(src).T, width="stretch")

ui.section("Runs", "Last 50 runs")
runs = ui.runs()
st.dataframe(runs.tail(50).iloc[::-1], hide_index=True, width="stretch")

ui.section("Storage", "Bucket size")
size = s.size_bytes()
st.progress(min(size / 10e9, 1.0), text=f"{size / 1e9:.3f} GB of the 10 GB free tier")
