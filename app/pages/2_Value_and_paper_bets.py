"""Paper bets: filters, totals and cumulative profit."""

from __future__ import annotations

import datetime as dt

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import ui

ui.setup_page("Value and paper bets")
bets = ui.read_parquet("paper/bets.parquet")
if bets.empty:
    st.info("No paper bets yet.")
    st.stop()
bets["date"] = pd.to_datetime(bets["date"])
c1, c2 = st.columns(2)
rng = c1.date_input(
    "Date range",
    value=(bets["date"].min().date(), max(bets["date"].max().date(), dt.date.today())),
    format="DD/MM/YYYY",
)
codes = c2.multiselect("Code", ["flat", "jumps"], default=["flat", "jumps"])
if isinstance(rng, tuple) and len(rng) == 2:
    bets = bets[(bets["date"] >= pd.Timestamp(rng[0])) & (bets["date"] <= pd.Timestamp(rng[1]))]
bets = bets[bets["code"].isin(codes)]
settled = bets[bets["result"].isin(["won", "lost"])]
n = len(settled)
wins = int((settled["result"] == "won").sum())
ui.section("Totals", "Settled paper bets")
m = st.columns(4)
m[0].metric("Bets", n)
m[1].metric("Winners", wins)
m[2].metric("Strike rate", f"{wins / n:.1%}" if n else "–")
m[3].metric("ROI at price (level)", f"{settled['pnl_level_price'].sum() / n:.1%}" if n else "–")
m = st.columns(4)
m[0].metric("Profit at price, level (pts)", f"{settled['pnl_level_price'].sum():.2f}")
m[1].metric("Profit at price, Kelly (£)", f"{settled['pnl_kelly_price'].sum():.2f}")
m[2].metric("Profit at SP (pts)", f"{settled['pnl_level_sp'].sum():.2f}")
m[3].metric("Profit at BSP (pts)", f"{settled['pnl_level_bsp'].sum():.2f}")
if n:
    s = settled.sort_values(["date", "off_time_london"])
    fig = go.Figure()
    for col, name in (
        ("pnl_level_price", "At captured price"),
        ("pnl_level_sp", "At SP"),
        ("pnl_level_bsp", "At BSP"),
    ):
        fig.add_trace(go.Scatter(x=s["date"], y=s[col].fillna(0).cumsum(), name=name, mode="lines"))
    fig.update_layout(
        height=360,
        margin=dict(l=10, r=10, t=30, b=10),
        yaxis_title="Points (level stakes)",
        colorway=["#c8a24a", "#0f1b2d", "#7a8aa0"],
    )
    st.plotly_chart(fig, use_container_width=True)
ui.section("Bets", "All paper bets")
st.dataframe(
    bets.sort_values(["date", "off_time_london"], ascending=False), hide_index=True, use_container_width=True
)
