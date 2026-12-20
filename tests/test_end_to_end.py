from __future__ import annotations

import datetime as dt

import pytest

from racepred.pipeline.ingest_results import ingest_results
from racepred.pipeline.jobs import run_daily, run_predict_date, run_retrain
from racepred.sources.fake import FakeScraper

START = dt.date(2026, 8, 1)
N_DAYS = 56


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    from racepred.storage.local import LocalStorage

    s = LocalStorage(tmp_path_factory.mktemp("e2e") / "data")
    days = [START + dt.timedelta(days=i) for i in range(N_DAYS)]
    ingest_results(s, days, FakeScraper(), bsp_fetcher=None)
    res = run_retrain(s, provisional=True)
    return s, res


def test_provisional_models(trained):
    s, res = trained
    assert res["status"] == "ok"
    for code in ("flat", "jumps"):
        m = res["models"][code]
        assert isinstance(m, dict), m
        assert m["health"] == "amber"
        card = s.read_json(f"models/{code}/{m['version']}/model_card.json")
        assert card["provisional"] is True
        # synthetic data has real signal: the model should beat a uniform guess
        assert card["logloss_model"] < 2.3


def test_predict_date_meets_acceptance_checks(trained):
    s, _ = trained
    day = START + dt.timedelta(days=N_DAYS - 2)
    out = run_predict_date(s, day, scraper=FakeScraper())
    c = out["checks"]
    assert out["predictions"] > 0
    assert c["sums_ok"] and c["fair_odds_ok"] and c["flag_rules_ok"]


def test_daily_force_date_is_idempotent(trained):
    s, _ = trained
    day = START + dt.timedelta(days=N_DAYS - 1)
    run_daily(s, force=True, date=day, scraper=FakeScraper())
    snap1 = {k: s.read_bytes(k) for k in s.list("") if not k.startswith("state/")}
    run_daily(s, force=True, date=day, scraper=FakeScraper())
    snap2 = {k: s.read_bytes(k) for k in s.list("") if not k.startswith("state/")}
    assert snap1.keys() == snap2.keys()
    diff = [k for k in snap1 if snap1[k] != snap2[k]]
    assert diff == []
