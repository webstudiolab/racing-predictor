"""Model registry (spec 9.8): versioned model.pkl + model_card.json, current.json pointer, replacement rule."""

from __future__ import annotations

import datetime as dt
import io
import os
import subprocess

import joblib

from racepred.config import ROOT
from racepred.storage import Storage


def short_sha() -> str:
    sha = os.environ.get("GITHUB_SHA")
    if sha:
        return sha[:7]
    try:
        return subprocess.check_output(["git", "rev-parse", "--short=7", "HEAD"], cwd=ROOT, text=True).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "nogit00"


def make_version(code: str, day: dt.date | None = None) -> str:
    return f"{code}-{(day or dt.date.today()):%Y%m%d}-{short_sha()}"


def save_model(storage: Storage, code: str, version: str, bundle: dict, card: dict) -> None:
    buf = io.BytesIO()
    joblib.dump(bundle, buf)
    storage.write_bytes(f"models/{code}/{version}/model.pkl", buf.getvalue())
    storage.write_json(f"models/{code}/{version}/model_card.json", card)


def current_version(storage: Storage, code: str) -> str | None:
    cur = storage.read_json(f"models/{code}/current.json")
    return cur.get("version") if cur else None


def load_card(storage: Storage, code: str, version: str | None = None) -> dict | None:
    version = version or current_version(storage, code)
    if not version:
        return None
    return storage.read_json(f"models/{code}/{version}/model_card.json")


def load_model(storage: Storage, code: str, version: str | None = None) -> dict | None:
    version = version or current_version(storage, code)
    if not version or not storage.exists(f"models/{code}/{version}/model.pkl"):
        return None
    return joblib.load(io.BytesIO(storage.read_bytes(f"models/{code}/{version}/model.pkl")))


def promote(
    storage: Storage, code: str, version: str, card: dict, tolerance: float = 0.001
) -> tuple[bool, str]:
    """Replace the current model only if the new Stage B log loss is no worse than current + tolerance.
    A provisional current model is always replaced: by a non provisional one, or by a newer provisional
    one trained on more history (their log losses come from different test periods, so do not compare)."""
    cur = load_card(storage, code)
    new_ll = card.get("logloss_stage_b")
    if cur is not None and cur.get("version") != version:
        cur_ll = cur.get("logloss_stage_b")
        provisional_upgrade = bool(cur.get("provisional"))
        if (
            not provisional_upgrade
            and cur_ll is not None
            and new_ll is not None
            and new_ll > cur_ll + tolerance
        ):
            return False, f"kept {cur['version']}: new {new_ll:.4f} > current {cur_ll:.4f} + {tolerance}"
    storage.write_json(f"models/{code}/current.json", {"version": version})
    return True, f"promoted {version}"
