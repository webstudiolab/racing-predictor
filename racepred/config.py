"""Configuration loaded from config.yaml (all tunable values live there)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from <repo>/.env into the environment (Mac mode). Existing vars win."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@lru_cache(maxsize=1)
def get_config() -> dict[str, Any]:
    path = Path(os.environ.get("RACEPRED_CONFIG", ROOT / "config.yaml"))
    with open(path) as f:
        return yaml.safe_load(f)


def cfg(*keys: str) -> Any:
    """cfg("value", "min_ev") -> 0.05"""
    node: Any = get_config()
    for k in keys:
        node = node[k]
    return node
