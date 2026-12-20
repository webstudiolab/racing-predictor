from __future__ import annotations

import datetime as dt

from racepred.pipeline.jobs import run_daily, run_predict_date
from racepred.sources.fake import FakeScraper
from tests.conftest import N_DAYS, START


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
