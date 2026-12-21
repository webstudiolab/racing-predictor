"""Shared styling and cached data access for the Streamlit dashboard (spec 10)."""

from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

NAVY = "#0f1b2d"
GOLD = "#c8a24a"

CSS = f"""
<style>
.wsl-bar {{ background:{NAVY}; padding:14px 22px; margin:-1rem -1rem 1.2rem -1rem; border-radius:0 0 6px 6px; }}
.wsl-brand {{ color:{GOLD}; font-variant:small-caps; letter-spacing:.14em; font-size:.8rem; font-weight:600; }}
.wsl-title {{ color:#ffffff; font-size:1.55rem; font-weight:600; margin-top:2px; }}
.wsl-label {{ color:{GOLD}; text-transform:uppercase; letter-spacing:.12em; font-size:.72rem; font-weight:600; margin:1.2rem 0 0 0; }}
.wsl-heading {{ color:{NAVY}; font-size:1.25rem; font-weight:600; margin:0 0 .5rem 0; }}
.wsl-banner {{ padding:10px 14px; border-radius:4px; margin:4px 0; font-size:.92rem; }}
.wsl-ok {{ background:#eef6ee; border-left:4px solid #3c8c4a; }}
.wsl-amber {{ background:#fdf6e6; border-left:4px solid {GOLD}; }}
.wsl-red {{ background:#fbeaea; border-left:4px solid #b3261e; color:#7a1712; font-weight:600; }}
</style>
"""


def load_secrets_into_env() -> None:
    """Streamlit Community Cloud: read only R2 keys live in st.secrets."""
    try:
        for k in (
            "R2_ACCOUNT_ID",
            "R2_ACCESS_KEY_ID",
            "R2_SECRET_ACCESS_KEY",
            "R2_BUCKET",
            "STORAGE_BACKEND",
        ):
            if k in st.secrets and not os.environ.get(k):
                os.environ[k] = str(st.secrets[k])
    except Exception:  # noqa: BLE001 - no secrets file locally
        pass


def setup_page(title: str) -> None:
    st.set_page_config(page_title=f"{title} | Racing Predictor", layout="wide")
    load_secrets_into_env()
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(
        f'<div class="wsl-bar"><div class="wsl-brand">Web Studio Lab</div><div class="wsl-title">{title}</div></div>',
        unsafe_allow_html=True,
    )
    provisional_banner()


def provisional_banner() -> None:
    """Shown on every page while any current model is provisional (spec 10)."""
    from racepred.config import cfg

    months = []
    for code in cfg("model", "codes"):
        card = model_card(code)
        if card and card.get("provisional"):
            n = card.get("history_months")
            if n is None and card.get("train_start") and card.get("train_end"):
                span = dt.date.fromisoformat(card["train_end"]) - dt.date.fromisoformat(card["train_start"])
                n = round(span.days / 30.44)
            months.append(int(n or 0))
    if months:
        banner(
            f"Provisional model trained on {max(months)} months of history. Value flags are not reliable yet.",
            "amber",
        )


# Where a price came from, as shown on the dashboard. Card prices are Racing Post's forecast SP.
FORECAST = "Racing Post forecast"
PRICE_SOURCE_LABELS = {
    "rpscrape_card": FORECAST,
    "results_sp": "SP (date rebuilt from results)",
    "racingapi": "The Racing API",
    "betfair_exchange": "Betfair Exchange",
}


def price_source_label(source) -> str:
    if source is None or (isinstance(source, float) and pd.isna(source)) or source is pd.NA:
        return "–"
    return PRICE_SOURCE_LABELS.get(str(source), str(source))


def all_forecast(sources: pd.Series) -> bool:
    """True if every known price source in `sources` is the Racing Post forecast."""
    known = sources.dropna().astype(str)
    return len(known) > 0 and bool((known == "rpscrape_card").all())


def add_price_columns(show: pd.DataFrame, price: pd.Series, sources: pd.Series) -> pd.DataFrame:
    """A 'Price (Racing Post forecast)' column when every price is the forecast, else 'Price' plus
    a 'Price from' column naming each runner's source."""
    if all_forecast(sources):
        show[f"Price ({FORECAST})"] = price.to_numpy()
    else:
        show["Price"] = price.to_numpy()
        show["Price from"] = [price_source_label(s) for s in sources]
    return show


def section(label: str, heading: str) -> None:
    st.markdown(
        f'<div class="wsl-label">{label}</div><div class="wsl-heading">{heading}</div>',
        unsafe_allow_html=True,
    )


def banner(text: str, kind: str = "ok") -> None:
    st.markdown(f'<div class="wsl-banner wsl-{kind}">{text}</div>', unsafe_allow_html=True)


@st.cache_resource
def storage():
    from racepred.config import load_dotenv
    from racepred.storage import get_storage

    load_dotenv()
    return get_storage()


@st.cache_data(ttl=300)
def read_parquet(key: str) -> pd.DataFrame:
    s = storage()
    return s.read_parquet(key) if s.exists(key) else pd.DataFrame()


@st.cache_data(ttl=300)
def read_json(key: str):
    return storage().read_json(key)


@st.cache_data(ttl=300)
def list_keys(prefix: str) -> list[str]:
    return storage().list(prefix)


@st.cache_data(ttl=300)
def results(start: dt.date | None = None, end: dt.date | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    from racepred.data import load_results

    return load_results(storage(), start, end)


@st.cache_data(ttl=300)
def cards(day: dt.date) -> tuple[pd.DataFrame, pd.DataFrame]:
    from racepred.data import load_cards

    return load_cards(storage(), day)


@st.cache_data(ttl=300)
def hist_features() -> pd.DataFrame:
    from racepred.features.store import load_hist_features

    return load_hist_features(storage())


@st.cache_data(ttl=300)
def runs() -> pd.DataFrame:
    from racepred.status import read_runs

    return read_runs(storage())


@st.cache_data(ttl=300)
def model_card(code: str):
    from racepred.model.registry import load_card

    return load_card(storage(), code)


@st.cache_resource(ttl=300)
def model_bundle(code: str):
    from racepred.model.registry import load_model

    return load_model(storage(), code)


def london_today() -> dt.date:
    from racepred.clock import london_date

    return london_date()


def to_london(ts) -> str:
    if ts is None or pd.isna(ts):
        return "never"
    return pd.Timestamp(ts).tz_convert("Europe/London").strftime("%a %d %b %H:%M")


def highlight_value(df: pd.DataFrame, flag_col: str = "Value"):
    def style(row):
        on = bool(row.get(flag_col, False))
        return [f"border-left: 4px solid {GOLD}; background-color: #fbf6e9" if on else "" for _ in row]

    return df.style.apply(style, axis=1)


HEALTH_TEXT = {
    "green": "Green: over the last 12 months the model plus market beat the market alone on log loss.",
    "amber": "Amber: the model is not currently beating the market (or is provisional). Treat value flags with caution.",
}
