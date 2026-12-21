"""In GitHub Actions the jobs never fall back to local storage: a missing R2 secret fails at once."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from racepred.cli import app
from racepred.storage import R2_SECRETS, StorageConfigError, get_storage

ALL = {k: f"test{i}" for i, k in enumerate(R2_SECRETS)}


@pytest.fixture()
def actions(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("STORAGE_BACKEND", "r2")
    for k, v in ALL.items():
        monkeypatch.setenv(k, v)
    return monkeypatch


class NoScraping:
    """Fails the test if anything tries to reach Racing Post."""

    def __getattr__(self, name):
        raise AssertionError(f"Racing Post request attempted: {name}")


@pytest.mark.parametrize("missing", R2_SECRETS)
@pytest.mark.parametrize(
    "command", [["daily", "--force"], ["refresh-prices", "--force"], ["backfill-chunk", "--force"], ["probe"]]
)
def test_cli_fails_before_any_scrape_naming_the_missing_secret(actions, monkeypatch, missing, command):
    actions.setenv(missing, "")  # GitHub passes an unset secret as an empty string
    monkeypatch.setattr("racepred.sources.rpscrape_runner.get_scraper", lambda: NoScraping())
    monkeypatch.setattr("racepred.sources.rpscrape_runner.ensure_rpscrape", NoScraping)
    res = CliRunner().invoke(app, command)
    assert res.exit_code == 1, res.output
    assert f"Missing R2 secret: {missing}." in res.output
    assert "::error" in res.output


def test_all_missing_are_named(actions):
    for k in R2_SECRETS:
        actions.delenv(k)
    with pytest.raises(
        StorageConfigError, match="R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET"
    ):
        get_storage()


def test_local_backend_refused_in_actions(actions):
    actions.setenv("STORAGE_BACKEND", "local")
    with pytest.raises(StorageConfigError, match="STORAGE_BACKEND=local"):
        get_storage()


def test_actions_with_all_secrets_uses_r2(actions):
    from racepred.storage.r2 import R2Storage

    s = get_storage()  # builds the client only; no request is made
    assert isinstance(s, R2Storage) and s.bucket == ALL["R2_BUCKET"]


def test_outside_actions_local_fallback_still_works(monkeypatch):
    from racepred.storage.local import LocalStorage

    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert isinstance(get_storage(), LocalStorage)
