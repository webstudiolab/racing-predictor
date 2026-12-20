from __future__ import annotations

import pandas as pd
import pytest

from racepred.storage import r2_credentials_present
from racepred.storage.local import LocalStorage


@pytest.fixture(params=["local", "r2"])
def backend(request, tmp_path):
    if request.param == "local":
        return LocalStorage(tmp_path / "d")
    if not r2_credentials_present():
        pytest.skip("R2 credentials absent")
    from racepred.storage.r2 import R2Storage

    s = R2Storage()
    s._test_prefix = f"pytest/{pd.Timestamp.now().value}/"
    return s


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
