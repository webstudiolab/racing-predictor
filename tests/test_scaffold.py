from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

from racepred.config import ROOT, cfg

REQUIRED_IGNORES = ["data/", "models/", ".env", "*.parquet", "*.pkl", "rpscrape/"]


def test_config_loads():
    assert cfg("value", "min_ev") == 0.05
    assert cfg("model", "codes") == ["flat", "jumps"]
    assert len(cfg("scrape", "rpscrape_commit")) == 40


def test_gitignore_covers_secret_and_data_paths():
    lines = (ROOT / ".gitignore").read_text().splitlines()
    for item in REQUIRED_IGNORES:
        assert item in lines


def test_no_data_or_secrets_tracked():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    bad = [
        f
        for f in out
        if f.endswith((".parquet", ".pkl", ".env")) or f.startswith(("data/", "models/", "rpscrape/"))
    ]
    assert bad == []


def test_workflows_are_valid_yaml():
    wf = Path(ROOT, ".github", "workflows")
    for f in wf.glob("*.yml"):
        assert isinstance(yaml.safe_load(f.read_text()), dict), f
