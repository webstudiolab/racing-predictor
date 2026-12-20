from __future__ import annotations

import os

import pytest

os.environ["STORAGE_BACKEND"] = "local"
os.environ.setdefault("RACEPRED_SOURCE", "fake")


@pytest.fixture()
def storage(tmp_path):
    from racepred.storage.local import LocalStorage

    return LocalStorage(tmp_path / "data")
