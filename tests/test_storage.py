from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import pytest

from racepred.storage import get_storage
from racepred.storage.local import LocalStorage
from tests.conftest import R2_TEST_SETTINGS, TEST_DATA_DIR

R2_TEST_PREFIX = os.environ.get("R2_TEST_PREFIX", "pytest-racepred")


def r2_tests_enabled() -> bool:
    return os.environ.get("RUN_R2_TESTS") == "1"


@pytest.fixture(params=["local", "r2"])
def backend(request, tmp_path):
    if request.param == "local":
        yield LocalStorage(tmp_path / "d")
        return
    if not r2_tests_enabled():
        pytest.skip("R2 tests run only with RUN_R2_TESTS=1")
    if not all(
        R2_TEST_SETTINGS.get(k) for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
    ):
        pytest.fail("RUN_R2_TESTS=1 but R2 credentials are absent from the environment and .env")
    from racepred.storage.r2 import R2Storage

    s = R2Storage(
        account_id=R2_TEST_SETTINGS["R2_ACCOUNT_ID"],
        access_key_id=R2_TEST_SETTINGS["R2_ACCESS_KEY_ID"],
        secret_access_key=R2_TEST_SETTINGS["R2_SECRET_ACCESS_KEY"],
        bucket=R2_TEST_SETTINGS.get("R2_BUCKET"),
    )
    s._test_prefix = f"{R2_TEST_PREFIX}/{pd.Timestamp.now().value}/"
    yield s
    for key in s.list(s._test_prefix):
        s.delete(key)


def _k(s, key):
    return getattr(s, "_test_prefix", "") + key


def test_bytes_roundtrip(backend):
    backend.write_bytes(_k(backend, "a/b.bin"), b"hello")
    assert backend.exists(_k(backend, "a/b.bin"))
    assert backend.read_bytes(_k(backend, "a/b.bin")) == b"hello"
    assert not backend.exists(_k(backend, "a/missing"))
    assert backend.size_bytes(_k(backend, "a/")) == 5
    assert backend.list(_k(backend, "a/")) == [_k(backend, "a/b.bin")]
    backend.delete(_k(backend, "a/b.bin"))
    assert not backend.exists(_k(backend, "a/b.bin"))


def test_json(backend):
    backend.write_json(_k(backend, "s/x.json"), {"a": 1})
    assert backend.read_json(_k(backend, "s/x.json")) == {"a": 1}
    assert backend.read_json(_k(backend, "s/none.json"), default={}) == {}
    backend.delete(_k(backend, "s/x.json"))


def test_upsert_is_idempotent(backend):
    key = _k(backend, "t/data.parquet")
    df1 = pd.DataFrame({"race_id": [1, 1, 2], "horse_id": [10, 11, 10], "v": [1.0, 2.0, 3.0]})
    backend.upsert_parquet(key, df1, ["race_id", "horse_id"])
    df2 = pd.DataFrame({"race_id": [1, 3], "horse_id": [11, 10], "v": [9.0, 4.0]})
    backend.upsert_parquet(key, df2, ["race_id", "horse_id"])
    first = backend.read_parquet(key)
    backend.upsert_parquet(key, df2, ["race_id", "horse_id"])
    second = backend.read_parquet(key)
    pd.testing.assert_frame_equal(first, second)
    assert len(first) == 4
    assert first.loc[(first.race_id == 1) & (first.horse_id == 11), "v"].item() == 9.0
    assert backend.read_bytes(key) == backend.read_bytes(key)
    backend.delete(key)


def test_local_rejects_escape(tmp_path):
    s = LocalStorage(tmp_path / "d")
    with pytest.raises(ValueError):
        s.write_bytes("../outside.txt", b"x")


def test_pytest_always_uses_local_temp_storage():
    from racepred.config import ROOT

    s = get_storage()
    assert isinstance(s, LocalStorage)
    assert Path(s.root).resolve() == Path(TEST_DATA_DIR).resolve()
    assert Path(TEST_DATA_DIR).resolve() != (ROOT / "data").resolve()
    assert os.environ["STORAGE_BACKEND"] == "local"
    assert not any(os.environ.get(k) for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"))


def test_dotenv_is_not_loaded_in_tests(tmp_path, monkeypatch):
    from racepred.config import load_dotenv

    env = tmp_path / ".env"
    env.write_text("STORAGE_BACKEND=r2\nRACEPRED_TEST_ONLY_VAR=1\n")
    monkeypatch.delenv("RACEPRED_TEST_ONLY_VAR", raising=False)
    load_dotenv(env)
    assert "RACEPRED_TEST_ONLY_VAR" not in os.environ
    assert os.environ["STORAGE_BACKEND"] == "local"
