"""Configuration loaded from config.yaml (all tunable values live there)."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]


def read_dotenv(path: Path | None = None) -> dict[str, str]:
    """KEY=VALUE pairs from <repo>/.env, without touching the environment."""
    path = path or ROOT / ".env"
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from <repo>/.env into the environment (Mac mode). Existing vars win.
    RACEPRED_NO_DOTENV=1 turns it off (pytest sets it, so tests never pick up real settings)."""
    if os.environ.get("RACEPRED_NO_DOTENV") == "1":
        return
    for key, value in read_dotenv(path).items():
        os.environ.setdefault(key, value)


_cache: dict[str, Any] = {"key": None, "config": None}
_lock = threading.Lock()


def get_config() -> dict[str, Any]:
    """config.yaml, re-read whenever its path or modification time changes.

    A long-running process (the Streamlit dashboard) keeps working after a git pull
    changes config.yaml, instead of holding the copy it loaded at start-up."""
    path = Path(os.environ.get("RACEPRED_CONFIG", ROOT / "config.yaml")).resolve()
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _lock:
        if _cache["key"] != key:
            with open(path) as f:
                _cache["config"] = yaml.safe_load(f)
            _cache["key"] = key
        return _cache["config"]


def _clear_config_cache() -> None:
    with _lock:
        _cache["key"] = _cache["config"] = None


get_config.cache_clear = _clear_config_cache  # type: ignore[attr-defined]


def cfg(*keys: str) -> Any:
    """cfg("value", "min_ev") -> 0.05"""
    node: Any = get_config()
    for k in keys:
        node = node[k]
    return node
