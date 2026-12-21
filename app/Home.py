"""Today page (spec 10.3)."""

from __future__ import annotations

import pandas as pd
import streamlit as st
import ui

ui.setup_page("Today")
from racepred.config import cfg  # noqa: E402
from racepred.status import utcnow  # noqa: E402

runs = ui.runs()
sources = ui.read_json("state/sources.json") or {}


def last_ok(job: str):
    if runs.empty:
        return None
    r = runs[(runs["job"] == job) & (runs["status"] == "ok")]
    return None if r.empty else r["finished_utc"].max()


last_daily = last_ok("daily")
last_refresh = last_ok("refresh-prices")
c1, c2 = st.columns(2)
c1.markdown(f"**Last daily run:** {ui.to_london(last_daily)}")
if cfg("price_refresh_enabled"):
    c2.markdown(f"**Last price refresh:** {ui.to_london(last_refresh)}")
else:
    c2.markdown(f"**Live price refresh:** off. Prices are the {ui.FORECAST} from the morning card.")
if last_daily is None or utcnow() - pd.Timestamp(last_daily) > pd.Timedelta(hours=26):
    ui.banner("The last successful daily run is more than 26 hours old.", "red")
if any(v.get("blocked") for k, v in sources.items() if k.startswith("rpscrape")):
    ui.banner("Racing Post is blocking the cloud runner. Switch to Mac mode (see SETUP.md).", "red")
api = sources.get("racingapi", {})
if not (api.get("available") and api.get("has_prices")):
    card = sources.get("rpscrape_card", {})
    if card.get("odds_populated", 1) > 0:
        ui.banner("No live price source: prices are the Racing Post forecast from the morning card.", "amber")
    else:
        ui.banner("No live price source.", "amber")
for code in cfg("model", "codes"):
    mc = ui.model_card(code)
    if mc is None:
        ui.banner(
            f"{code.title()}: no model yet (one is trained once {cfg('model', 'provisional_min_months')} months of history exist).",
            "amber",
        )
    else:
        h = "amber" if mc.get("provisional") else mc.get("health", "amber")
        prov = " Provisional model." if mc.get("provisional") else ""
        ui.banner(
            f"<b>{code.title()}</b> ({mc['version']}): {ui.HEALTH_TEXT[h]}{prov}",
            "ok" if h == "green" else "amber",
        )

day = st.date_input("Date", value=ui.london_today(), format="DD/MM/YYYY")
races, runners = ui.cards(day)
preds = ui.read_parquet(f"predictions/date={day.isoformat()}/latest.parquet")
if races.empty:
    st.info("No racecards stored for this date.")
    st.stop()
gb = races[races["region"] == "GB"].sort_values("off_utc")
ui.section("Racecards", f"{len(gb)} GB races")
now = utcnow()
for _, r in gb.iterrows():
    dist = f"{r['distance_f']:.1f}f" if pd.notna(r["distance_f"]) else ""
    cls = f"Class {int(r['race_class'])}" if pd.notna(r["race_class"]) else ""
    rr = runners[(runners["race_id"] == r["race_id"]) & (~runners["non_runner"])]
    with st.expander(
        f"{r['off_time_london']}  {r['course']}  {r['race_name']}  ·  {cls} {dist} {r['going_raw'] or ''} · {len(rr)} runners"
    ):
        t = rr[["horse_id", "horse", "jockey", "trainer", "draw", "weight_lbs", "or_rating"]]
        p = preds[preds["race_id"] == r["race_id"]] if len(preds) else pd.DataFrame()
        if len(p):
            t = t.merge(p, on="horse_id", how="left")
            t["price_age"] = (
                (now - pd.to_datetime(t["price_captured_utc"], utc=True)).dt.total_seconds() / 60
            ).round()
        else:
            for c in (
                "p_final",
                "p_market",
                "fair_odds",
                "price",
                "price_age",
                "ev",
                "value_flag",
                "stake_level",
                "stake_kelly",
            ):
                t[c] = None
        show = pd.DataFrame(
            {
                "Horse": t["horse"], "Jockey": t["jockey"], "Trainer": t["trainer"], "Draw": t["draw"],
                "Weight (lb)": t["weight_lbs"], "OR": t["or_rating"],
                "Model %": (t["p_final"].astype(float) * 100).round(1), "Market %": (t["p_market"].astype(float) * 100).round(1),
                "Fair odds": t["fair_odds"].astype(float).round(2),
                "EV %": (t["ev"].astype(float) * 100).round(1), "Value": t["value_flag"].fillna(False).astype(bool),
                "Level stake": t["stake_level"], "Quarter Kelly (£)": t["stake_kelly"].astype(float).round(2),
            }
        )  # fmt: skip
        src = t["price_source"] if "price_source" in t else pd.Series([None] * len(t))
        show = ui.add_price_columns(show, t["price"], src)
        show["Price age (min)"] = t["price_age"].to_numpy()
        show = show.sort_values("Model %", ascending=False)
        st.dataframe(ui.highlight_value(show), hide_index=True, width="stretch")
