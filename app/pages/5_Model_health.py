"""Model health per code."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import ui

ui.setup_page("Model health")
from racepred.config import cfg  # noqa: E402

for code in cfg("model", "codes"):
    card = ui.model_card(code)
    ui.section(code, f"{code.title()} model")
    if not card:
        st.info("No model yet.")
        continue
    h = "amber" if card.get("provisional") else card.get("health", "amber")
    ui.banner(ui.HEALTH_TEXT[h], "ok" if h == "green" else "amber")
    m = st.columns(5)
    m[0].metric("Algorithm", card["algo"])
    m[1].metric("Version", card["version"])
    m[2].metric("Training", f"{card['train_start']} to {card['train_end']}")
    m[3].metric("Stage B α / β", f"{card['alpha']:.2f} / {card['beta']:.2f}")
    m[4].metric("Races in health window", card.get("races", 0))
    ll = card.get("logloss_stage_b"), card.get("logloss_market")
    st.caption(
        f"Log loss per race, Stage B {ll[0]:.4f} vs market {ll[1]:.4f}"
        if None not in ll
        else "Log loss not available"
    )
    c1, c2 = st.columns(2)
    monthly = pd.DataFrame(card.get("monthly_logloss") or [])
    if len(monthly):
        fig = go.Figure()
        for col, name, colour in (("stage_b", "Stage B", "#c8a24a"), ("market", "Market", "#0f1b2d")):
            fig.add_trace(go.Scatter(x=monthly["month"], y=monthly[col], name=name, line=dict(color=colour)))
        fig.update_layout(
            title="Log loss by month (lower is better)", height=320, margin=dict(l=10, r=10, t=40, b=10)
        )
        c1.plotly_chart(fig, use_container_width=True)
    cal = pd.DataFrame(card.get("calibration") or [])
    if len(cal):
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=cal["predicted"],
                y=cal["actual"],
                mode="markers+lines",
                name="Actual",
                line=dict(color="#c8a24a"),
            )
        )
        mx = float(max(cal["predicted"].max(), cal["actual"].max()))
        fig.add_trace(
            go.Scatter(
                x=[0, mx], y=[0, mx], mode="lines", name="Perfect", line=dict(color="#7a8aa0", dash="dash")
            )
        )
        fig.update_layout(
            title="Calibration (10 bins of p_final)", height=320, margin=dict(l=10, r=10, t=40, b=10)
        )
        c2.plotly_chart(fig, use_container_width=True)
    imp = pd.DataFrame(card.get("importance") or []).head(25)
    if len(imp):
        title = "Coefficients (standardised)" if card["algo"] == "clogit" else "Feature importance (gain)"
        fig = px.bar(
            imp[::-1],
            x="value",
            y="feature",
            orientation="h",
            title=title,
            color_discrete_sequence=["#0f1b2d"],
        )
        fig.update_layout(height=600, margin=dict(l=10, r=10, t=40, b=10))
        st.plotly_chart(fig, use_container_width=True)
