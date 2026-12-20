from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from racepred.data import load_results
from racepred.features.build import build_features, feature_columns
from racepred.pipeline.ingest_results import ingest_results
from racepred.sources.fake import FakeScraper


def test_features_do_not_use_race_day_or_later(storage):
    days = [dt.date(2026, 9, 1) + dt.timedelta(days=i) for i in range(21)]
    ingest_results(storage, days, FakeScraper(), bsp_fetcher=None)
    races, runners = load_results(storage)
    D = pd.Timestamp(days[14])
    base = build_features(races, runners)
    later = races.loc[races["date"] >= D, "race_id"]
    mod = runners.copy()
    m = mod["race_id"].isin(later)
    rng = np.random.default_rng(0)
    mod.loc[m, "position"] = rng.permutation(mod.loc[m, "position"].to_numpy())
    mod.loc[m, "won"] = (mod.loc[m, "position"] == 1).fillna(False).astype("int8")
    mod.loc[m, "rpr"] = 1
    mod.loc[m, "ts"] = 1
    mod.loc[m, "sp_decimal"] = 2.0
    mod.loc[m, "beaten_lengths"] = 29.0
    mod.loc[m, "comment"] = "dwelt"
    mod.loc[m, "style_score"] = 5.0
    changed = build_features(races, mod)
    on_d = races.loc[races["date"] == D, "race_id"]
    cols = feature_columns(base)
    a = base[base["race_id"].isin(on_d)][cols].reset_index(drop=True)
    b = changed[changed["race_id"].isin(on_d)][cols].reset_index(drop=True)
    assert len(a) > 0
    pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-9)
    # Features carry signal for earlier races too (sanity: not all null)
    assert base["h_form_decay"].notna().mean() > 0.3
