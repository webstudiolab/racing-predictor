from __future__ import annotations

import os

import pytest

os.environ["STORAGE_BACKEND"] = "local"
os.environ.setdefault("RACEPRED_SOURCE", "fake")


@pytest.fixture()
def storage(tmp_path):
    from racepred.storage.local import LocalStorage

    return LocalStorage(tmp_path / "data")


START = __import__("datetime").date(2026, 8, 1)
N_DAYS = 56


@pytest.fixture(scope="session")
def trained(tmp_path_factory):
    """Synthetic history with a provisional model (shared by end to end and dashboard tests)."""
    import datetime as dt

    from racepred.pipeline.ingest_results import ingest_results
    from racepred.pipeline.jobs import run_retrain
    from racepred.sources.fake import FakeScraper
    from racepred.storage.local import LocalStorage

    s = LocalStorage(tmp_path_factory.mktemp("e2e") / "data")
    days = [START + dt.timedelta(days=i) for i in range(N_DAYS)]
    ingest_results(s, days, FakeScraper(), bsp_fetcher=None)
    res = run_retrain(s, provisional=True)
    return s, res
