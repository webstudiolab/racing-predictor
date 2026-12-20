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
st.progress(
    min(prog["completed"] / prog["total"], 1.0),
    text=f"{prog['completed']} of {prog['total']} months complete"
    + (" (done)" if prog["done"] else f", next {prog['next_month']}"),
)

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
    st.dataframe(by, use_container_width=True)
else:
    st.info("No results yet.")

ui.section("Sources", "Source status")
src = ui.read_json("state/sources.json") or {}
if src:
    st.dataframe(pd.DataFrame(src).T, use_container_width=True)

ui.section("Runs", "Last 50 runs")
runs = ui.runs()
st.dataframe(runs.tail(50).iloc[::-1], hide_index=True, use_container_width=True)

ui.section("Storage", "Bucket size")
size = s.size_bytes()
st.progress(min(size / 10e9, 1.0), text=f"{size / 1e9:.3f} GB of the 10 GB free tier")
