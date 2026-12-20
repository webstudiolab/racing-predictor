"""Search horses, jockeys and trainers."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st
import ui

ui.setup_page("Horses, jockeys and trainers")
from racepred.config import cfg  # noqa: E402
from racepred.features.common import market_probs  # noqa: E402

races, runners = ui.results()
if races.empty:
    st.info("No results stored yet.")
    st.stop()
df = runners.merge(races, on="race_id")
df["mkt_p"] = market_probs(df)
df["date"] = pd.to_datetime(df["date"])
kind = st.radio("Search", ["Horse", "Jockey", "Trainer"], horizontal=True)
q = st.text_input("Name contains").strip().lower()
if not q:
    st.stop()

if kind == "Horse":
    m = df[df["horse"].str.lower().str.contains(q, na=False)]
    names = sorted(m["horse"].unique())
    if not names:
        st.warning("No horse found.")
        st.stop()
    h = st.selectbox("Horse", names)
    hist = m[m["horse"] == h].sort_values("date", ascending=False)
    fs = hist["field_size"].astype(float)
    pos = hist["position"].astype(float)
    form = (1 - (pos - 1) / (fs - 1).where(fs > 1)).where(hist["status"] == "finished", 0.0)
    from racepred.parse.lengths import lb_per_length

    lbs = [
        min(b * lb_per_length(c, d), cfg("features", "lbs_behind_cap")) if pd.notna(b) else None
        for b, c, d in zip(hist["beaten_lengths"], hist["code"], hist["distance_f"], strict=False)
    ]
    ui.section("Run history", h)
    st.dataframe(
        pd.DataFrame(
            {
                "Date": hist["date"].dt.strftime("%d/%m/%Y"), "Course": hist["course"], "Race": hist["race_name"],
                "Pos": hist["position"].astype("Int64").astype(str).where(hist["position"].notna(), hist["status"]),
                "Ran": hist["field_size"], "Form score": form.round(2), "Lbs behind": pd.Series(lbs, index=hist.index).round(1),
                "RPR": hist["rpr"], "TS": hist["ts"], "OR": hist["or_rating"], "Going": hist["going_raw"],
                "Distance (f)": hist["distance_f"].round(1), "Class": hist["race_class"], "SP": hist["sp_decimal"],
            }
        ),
        hide_index=True, use_container_width=True,
    )  # fmt: skip
    st.stop()

col, idcol = ("jockey", "jockey_id") if kind == "Jockey" else ("trainer", "trainer_id")
m = df[df[col].str.lower().str.contains(q, na=False)]
names = sorted(m[col].dropna().unique())
if not names:
    st.warning(f"No {kind.lower()} found.")
    st.stop()
name = st.selectbox(kind, names)
p = df[df[col] == name]
end = df["date"].max()
k = float(cfg("features", "shrinkage_k"))
rows = []
for w in cfg("features", "people_windows_days"):
    sub = p[p["date"] > end - pd.Timedelta(days=w)]
    allw = df[df["date"] > end - pd.Timedelta(days=w)]
    prior = allw["won"].mean() if len(allw) else 0.1
    runs, wins, exp = len(sub), sub["won"].sum(), sub["mkt_p"].fillna(0).sum()
    rows.append(
        {
            "Window (days)": w,
            "Runs": runs,
            "Wins": int(wins),
            "Strike rate": (wins + k * prior) / (runs + k),
            "A/E": (wins + k) / (exp + k),
        }
    )
ui.section("Form", f"{name}: shrunk strike rate and A/E")
st.dataframe(pd.DataFrame(rows).round(3), hide_index=True, use_container_width=True)
monthly = (
    p.groupby(p["date"].dt.to_period("M").dt.to_timestamp())
    .agg(runs=("won", "size"), wins=("won", "sum"))
    .reset_index()
)
monthly["strike rate"] = monthly["wins"] / monthly["runs"]
st.plotly_chart(
    px.line(monthly, x="date", y="strike rate", markers=True, color_discrete_sequence=["#c8a24a"]),
    use_container_width=True,
)
course = (
    p.groupby("course")
    .agg(runs=("won", "size"), wins=("won", "sum"), expected=("mkt_p", "sum"))
    .reset_index()
)
course["strike rate"] = (course["wins"] / course["runs"]).round(3)
course["A/E"] = (course["wins"] / course["expected"].where(course["expected"] > 0)).round(2)
ui.section("Courses", "By course")
st.dataframe(course.sort_values("runs", ascending=False), hide_index=True, use_container_width=True)
