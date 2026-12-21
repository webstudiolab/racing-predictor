"""Paper bets: filters, totals, cumulative profit and price timing (shown even with no bets yet)."""

from __future__ import annotations

import datetime as dt

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import ui

from racepred.predict.price_timing import price_timing_report

ui.setup_page("Value and paper bets")
bets = ui.read_parquet("paper/bets.parquet")
if len(bets):
    bets["date"] = pd.to_datetime(bets["date"])
    if "price_source" not in bets:
        bets["price_source"] = pd.NA
first = bets["date"].min().date() if len(bets) else dt.date.today() - dt.timedelta(days=90)
last = max(bets["date"].max().date(), dt.date.today()) if len(bets) else dt.date.today()
c1, c2 = st.columns(2)
rng = c1.date_input("Date range", value=(first, last), format="DD/MM/YYYY")
codes = c2.multiselect("Code", ["flat", "jumps"], default=["flat", "jumps"])
if len(bets):
    if isinstance(rng, tuple) and len(rng) == 2:
        bets = bets[(bets["date"] >= pd.Timestamp(rng[0])) & (bets["date"] <= pd.Timestamp(rng[1]))]
    bets = bets[bets["code"].isin(codes)]
    settled = bets[bets["result"].isin(["won", "lost"])]
    n = len(settled)
    wins = int((settled["result"] == "won").sum())
    # The bet price is the last pre-off price: the Racing Post forecast while there is no live source.
    at = ui.FORECAST if ui.all_forecast(settled["price_source"]) else "bet price"
    ui.section("Totals", "Settled paper bets")
    m = st.columns(4)
    m[0].metric("Bets", n)
    m[1].metric("Winners", wins)
    m[2].metric("Strike rate", f"{wins / n:.1%}" if n else "–")
    m[3].metric(f"ROI at {at} (level)", f"{settled['pnl_level_price'].sum() / n:.1%}" if n else "–")
    m = st.columns(4)
    m[0].metric(f"Profit at {at}, level (pts)", f"{settled['pnl_level_price'].sum():.2f}")
    m[1].metric(f"Profit at {at}, Kelly (£)", f"{settled['pnl_kelly_price'].sum():.2f}")
    m[2].metric("Profit at SP (pts)", f"{settled['pnl_level_sp'].sum():.2f}")
    m[3].metric("Profit at BSP (pts)", f"{settled['pnl_level_bsp'].sum():.2f}")
    if n:
        s = settled.sort_values(["date", "off_time_london"])
        fig = go.Figure()
        for col, name in (
            ("pnl_level_price", f"At {at}"),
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
        st.plotly_chart(fig, width="stretch")
else:
    st.info("No paper bets yet. Price timing below still shows how prices move.")
ui.section("Price timing", "Morning card to the off")
start, end = (rng[0], rng[1]) if isinstance(rng, tuple) and len(rng) == 2 else (None, None)
rep = price_timing_report(ui.storage(), start, end, codes)
mv, cov = rep["movement"], rep["bet_coverage"]
if rep["warning"]:
    ui.banner(rep["warning"], "amber")
if mv["runners"]:
    st.caption(
        f"Covers {mv['runners']} runners in {mv['races']} races on {mv['days']} days with a morning card "
        "price and at least one refresh before the off."
    )
    m = st.columns(4)
    m[0].metric("Price changed", f"{mv['share_changed']:.0%} of runners")
    m[1].metric("Changes per runner", f"{mv['changes_per_runner']:.2f}")
    m[2].metric("Average change", f"{mv['avg_change_pct']:.1f}%")
    m[3].metric("Average move to the off", f"{mv['avg_abs_net_move_pct']:.1f}%")
    with st.expander("Per runner"):
        st.dataframe(
            rep["runners"]
            .drop(columns=["race_id", "horse_id"])
            .rename(
                columns={
                    "date": "Date",
                    "code": "Code",
                    "course": "Course",
                    "off_time_london": "Off",
                    "horse": "Horse",
                    "morning_price": f"Morning ({ui.FORECAST})",
                    "last_price": "Last pre-off",
                    "refreshes": "Refreshes",
                    "changes": "Changes",
                    "avg_change_pct": "Avg change %",
                    "net_move_pct": "Move %",
                }  # fmt: skip
            )
            .sort_values(["Date", "Off"], ascending=False),
            hide_index=True,
            width="stretch",
        )
else:
    st.caption("No runners yet with a morning card price and a refresh before the off.")
st.caption(
    f"Value flags: {cov['bets']} settled bets in {cov['races']} races on {cov['days']} days; "
    f"{cov['bets_with_all_four']} have all four prices. Level stakes of 1 point; Betfair SP before commission."
)
table = rep["bets"].copy()
for c in ("ROI", "ROI, bets with all four prices"):
    table[c] = table[c].map(lambda x: "–" if pd.isna(x) else f"{x:.1%}")
st.dataframe(table, hide_index=True, width="stretch")

if len(bets):
    ui.section("Bets", "All paper bets")
    shown = bets.sort_values(["date", "off_time_london"], ascending=False).copy()
    shown["price_source"] = [ui.price_source_label(x) for x in shown["price_source"]]
    shown = shown.rename(columns={"price": "price (last pre-off)", "price_source": "price from"})
    st.dataframe(shown, hide_index=True, width="stretch")
