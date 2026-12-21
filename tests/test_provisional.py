"""Provisional model until the backfill is done: 6 month threshold, weekly provisional retrains,
amber health and the banner on every dashboard page."""

from __future__ import annotations

import shutil

import pytest
from streamlit.testing.v1 import AppTest

from racepred.config import ROOT, cfg
from racepred.model.registry import load_card
from racepred.pipeline import jobs
from racepred.storage.local import LocalStorage
from tests.test_dashboard import PAGES


@pytest.fixture()
def copy_of_trained(trained, tmp_path):
    s, _ = trained
    shutil.copytree(s.root, tmp_path / "data")
    return LocalStorage(tmp_path / "data")


def test_threshold_is_six_months():
    assert cfg("model", "provisional_min_months") == 6


def test_weekly_retrain_skips_below_threshold(copy_of_trained, monkeypatch):
    s = copy_of_trained
    monkeypatch.setattr(jobs, "history_span_months", lambda st: 5.9)
    res = jobs.run_retrain(s, force=True)
    assert res["status"] == "skipped" and "provisional model needs 6" in res["message"]


def test_weekly_retrain_is_provisional_until_backfill_done(copy_of_trained, monkeypatch):
    s = copy_of_trained
    before = {c: load_card(s, c)["version"] for c in cfg("model", "codes")}
    monkeypatch.setattr(jobs, "history_span_months", lambda st: 6.0)
    monkeypatch.setattr(jobs, "make_version", lambda code, day: f"{code}-v-next")
    res = jobs.run_retrain(s, force=True)
    assert res["status"] == "ok"
    for code in cfg("model", "codes"):
        m = res["models"][code]
        assert m["health"] == "amber"
        assert m["promoted"], m["message"]  # a newer provisional model always replaces the old one
        card = load_card(s, code)
        assert card["version"] != before[code] and card["provisional"] is True
        assert card["history_months"] >= 1


def test_first_retrain_after_backfill_is_full_and_not_provisional(copy_of_trained, monkeypatch):
    s = copy_of_trained
    s.write_json("state/backfill.json", {"done": True, "next_month": "2020-12", "completed_months": []})
    monkeypatch.setattr(jobs, "make_version", lambda code, day: f"{code}-v-final")
    calls = []
    real = jobs.train_models
    monkeypatch.setattr(
        jobs,
        "train_models",
        lambda st, full=False, provisional=False: (
            calls.append((full, provisional)) or real(st, full, provisional)
        ),
    )
    res = jobs.run_retrain(s, force=True)
    assert calls == [(True, False)]
    for code in cfg("model", "codes"):
        assert res["models"][code]["promoted"]
        assert load_card(s, code)["provisional"] is False


@pytest.mark.parametrize("page", PAGES)
def test_provisional_banner_on_every_page(page, trained, monkeypatch):
    s, _ = trained
    monkeypatch.setenv("RACEPRED_DATA_DIR", str(s.root))
    at = AppTest.from_file(str(ROOT / page), default_timeout=120)
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    html = " ".join(m.value for m in at.markdown)
    n = max(load_card(s, c)["history_months"] for c in cfg("model", "codes"))
    assert f"Provisional model trained on {n} months of history. Value flags are not reliable yet." in html
