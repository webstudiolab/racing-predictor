"""Storage factory: R2 when credentials exist and STORAGE_BACKEND is not 'local', else ./data."""

from __future__ import annotations

import os

from racepred.config import ROOT
from racepred.storage.base import Storage

R2_VARS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")


def r2_credentials_present() -> bool:
    return all(os.environ.get(v) for v in R2_VARS)


def get_storage() -> Storage:
    backend = os.environ.get("STORAGE_BACKEND", "").lower()
    if backend != "local" and r2_credentials_present():
        from racepred.storage.r2 import R2Storage

        return R2Storage()
    from racepred.storage.local import LocalStorage

    root = os.environ.get("RACEPRED_DATA_DIR", str(ROOT / "data"))
    return LocalStorage(root)


__all__ = ["Storage", "get_storage", "r2_credentials_present"]
