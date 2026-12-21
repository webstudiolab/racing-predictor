"""Dashboard price labels: card prices are shown as the Racing Post forecast."""

from __future__ import annotations

import sys

import pandas as pd
import pytest

from racepred.config import ROOT


@pytest.fixture(scope="module")
def ui():
    sys.path.insert(0, str(ROOT / "app"))
    import ui as ui_module

    yield ui_module
    sys.path.remove(str(ROOT / "app"))


def test_all_forecast_prices_get_a_forecast_header(ui):
    show = ui.add_price_columns(
        pd.DataFrame({"Horse": ["A", "B"]}), pd.Series([3.0, 5.5]), pd.Series(["rpscrape_card"] * 2)
    )
    assert list(show.columns) == ["Horse", "Price (Racing Post forecast)"]
    assert list(show["Price (Racing Post forecast)"]) == [3.0, 5.5]


def test_mixed_sources_name_each_price(ui):
    show = ui.add_price_columns(
        pd.DataFrame({"Horse": ["A", "B", "C"]}),
        pd.Series([3.0, 5.5, None]),
        pd.Series(["rpscrape_card", "racingapi", None]),
    )
    assert list(show.columns) == ["Horse", "Price", "Price from"]
    assert list(show["Price from"]) == ["Racing Post forecast", "The Racing API", "–"]


def test_rebuilt_dates_are_labelled_sp(ui):
    assert ui.price_source_label("results_sp") == "SP (date rebuilt from results)"
    assert not ui.all_forecast(pd.Series(["results_sp"]))
    assert not ui.all_forecast(pd.Series([None], dtype="object"))


def test_home_says_refresh_is_off_and_prices_are_the_forecast(trained, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    s, _ = trained
    monkeypatch.setenv("RACEPRED_DATA_DIR", str(s.root))
    st.cache_resource.clear()
    st.cache_data.clear()
    try:
        at = AppTest.from_file(str(ROOT / "app/Home.py"), default_timeout=120)
        at.run()
        assert not at.exception, [e.message for e in at.exception]
        text = " ".join(m.value for m in at.markdown)
        assert "Live price refresh:** off. Prices are the Racing Post forecast from the morning card." in text
    finally:
        st.cache_resource.clear()
        st.cache_data.clear()
