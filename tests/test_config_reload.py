"""get_config() re-reads config.yaml when the file changes (long-running dashboard)."""

import os

import yaml

from racepred.config import cfg, get_config


def test_config_reloads_when_file_changes(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({"value": {"min_ev": 0.05}}))
    monkeypatch.setenv("RACEPRED_CONFIG", str(path))
    get_config.cache_clear()
    try:
        first = get_config()
        assert "price_refresh_enabled" not in first
        assert get_config() is first  # unchanged file: served from cache

        path.write_text(yaml.safe_dump({"value": {"min_ev": 0.05}, "price_refresh_enabled": False}))
        st = path.stat()
        # Move the mtime forward so the change is seen even on coarse-timestamp filesystems.
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))

        assert get_config()["price_refresh_enabled"] is False
        assert cfg("price_refresh_enabled") is False
    finally:
        monkeypatch.delenv("RACEPRED_CONFIG")
        get_config.cache_clear()
    assert "price_refresh_enabled" in get_config()  # back to the real config.yaml
