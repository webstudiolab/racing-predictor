from __future__ import annotations

import pandas as pd

from racepred.clock import london_date
from racepred.data import load_cards
from racepred.pipeline.ingest_cards import ingest_cards
from racepred.pipeline.refresh_prices import refresh_prices
from racepred.predict.predict import predict_day
from racepred.sources.fake import FakeScraper
from racepred.sources.prices import RpscrapeCardProvider


def test_refresh_predicts_only_due_races(trained):
    s, _ = trained
    day = london_date()
    ingest_cards(s, day, FakeScraper())
    predict_day(s, day, run_kind="morning")
    races, _ = load_cards(s, day)
    gb = races[races["region"] == "GB"].sort_values("off_utc")
    first_off = pd.Timestamp(gb["off_utc"].iloc[0])
    now = (first_off - pd.Timedelta(minutes=20)).to_pydatetime()
    res = refresh_prices(s, now=now, provider=RpscrapeCardProvider(FakeScraper(), day))
    assert res["status"] == "ok" and res["prices"] > 0
    due = gb[
        (gb["off_utc"] > first_off - pd.Timedelta(minutes=20))
        & (gb["off_utc"] <= first_off + pd.Timedelta(minutes=15))
    ]
    assert res["races"] == len(due)
    latest = s.read_parquet(f"predictions/date={day.isoformat()}/latest.parquet")
    assert set(latest.loc[latest["run_kind"] == "refresh", "race_id"]) <= set(due["race_id"])
    later = refresh_prices(s, now=(first_off + pd.Timedelta(hours=12)).to_pydatetime())
    assert later["status"] == "skipped"
