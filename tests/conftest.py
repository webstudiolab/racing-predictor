from __future__ import annotations

import os
import shutil
import tempfile

import pytest

# Tests always use local storage in a temporary folder, whatever .env or the shell says.
# R2 settings are taken out of the environment and kept only for the opt-in R2 tests
# (RUN_R2_TESTS=1, see tests/test_storage.py), and .env is never loaded during tests.
R2_ENV_VARS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")


def _stash_r2_settings() -> dict[str, str]:
    from racepred.config import read_dotenv

    dotenv = read_dotenv()
    stash = {k: os.environ.get(k) or dotenv.get(k, "") for k in R2_ENV_VARS}
    for k in R2_ENV_VARS:
        os.environ.pop(k, None)
    return {k: v for k, v in stash.items() if v}


R2_TEST_SETTINGS = _stash_r2_settings()
TEST_DATA_DIR = tempfile.mkdtemp(prefix="racepred-pytest-")
os.environ["RACEPRED_NO_DOTENV"] = "1"
os.environ.pop("GITHUB_ACTIONS", None)  # CI runs pytest in Actions; tests set it themselves when needed
os.environ["STORAGE_BACKEND"] = "local"
os.environ["RACEPRED_DATA_DIR"] = TEST_DATA_DIR
os.environ.setdefault("RACEPRED_SOURCE", "fake")


@pytest.fixture(scope="session", autouse=True)
def _remove_test_data_dir():
    yield
    shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)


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
