"""Storage factory: R2 when credentials exist and STORAGE_BACKEND is not 'local', else ./data.

In GitHub Actions (GITHUB_ACTIONS=true) there is no local fallback: every R2 secret must be set,
or StorageConfigError names the missing ones (the CLI checks this before any job starts)."""

from __future__ import annotations

import os

from racepred.config import ROOT
from racepred.storage.base import Storage

R2_VARS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
R2_SECRETS = (*R2_VARS, "R2_BUCKET")


class StorageConfigError(RuntimeError):
    pass


def r2_credentials_present() -> bool:
    return all(os.environ.get(v) for v in R2_VARS)


def in_github_actions() -> bool:
    return os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true"


def missing_r2_secrets() -> list[str]:
    return [v for v in R2_SECRETS if not os.environ.get(v, "").strip()]


def require_r2_in_actions() -> None:
    """In GitHub Actions, raise unless all R2 secrets are set and the backend is R2."""
    if not in_github_actions():
        return
    missing = missing_r2_secrets()
    if missing:
        names = ", ".join(missing)
        raise StorageConfigError(
            f"Missing R2 secret{'s' if len(missing) > 1 else ''}: {names}. Running in GitHub Actions, "
            "where local storage is never used. Add it under Settings > Secrets and variables > Actions "
            "(see SETUP.md section 3)."
        )
    if os.environ.get("STORAGE_BACKEND", "").strip().lower() == "local":
        raise StorageConfigError("STORAGE_BACKEND=local is not allowed in GitHub Actions; use r2.")


def get_storage() -> Storage:
    require_r2_in_actions()
    if in_github_actions():
        from racepred.storage.r2 import R2Storage

        return R2Storage()
    backend = os.environ.get("STORAGE_BACKEND", "").lower()
    if backend != "local" and r2_credentials_present():
        from racepred.storage.r2 import R2Storage

        return R2Storage()
    from racepred.storage.local import LocalStorage

    root = os.environ.get("RACEPRED_DATA_DIR", str(ROOT / "data"))
    return LocalStorage(root)


__all__ = [
    "Storage",
    "StorageConfigError",
    "get_storage",
    "in_github_actions",
    "missing_r2_secrets",
    "r2_credentials_present",
    "require_r2_in_actions",
]
