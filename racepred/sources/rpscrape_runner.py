"""Clone, pin and run rpscrape (community continuation, see DECISIONS.md).

Only one scraper process runs at a time: every call takes a process wide file lock.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import gzip
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

from racepred.config import ROOT, cfg

RPSCRAPE_DIR = ROOT / "rpscrape"
LOCK_PATH = Path(os.environ.get("RACEPRED_SCRAPE_LOCK", str(Path.home() / ".racepred.scrape.lock")))

BLOCK_PATTERNS = re.compile(
    r"PersistentBlockError|status: ?(403|406|429)|\b(403|406|429)\b.*(Forbidden|Too Many|Not Acceptable)"
    r"|cf-chl|Just a moment|challenge-platform|Attention Required",
    re.IGNORECASE,
)


class ScrapeError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind  # "blocked", "empty", "error"


class Scraper(Protocol):
    name: str

    def results_csv(self, date: dt.date, region: str) -> bytes:
        """Gzipped rpscrape results CSV for one date and region. Header only when there was no racing."""

    def racecards_json(self, date: dt.date) -> bytes:
        """rpscrape racecards JSON for one date (today or tomorrow only)."""

    def racecards_due_json(self, date: dt.date, race_ids: list[int]) -> bytes:
        """Racecards JSON for the given races only (same format as racecards_json)."""


USER_SETTINGS = """# Written by racepred. All fields on (Probe B). Auto update off so the pinned commit is kept.
auto_update = false
gzip_output = true
betfair_data = false  # BSP is filled by racepred.sources.betfair_sp instead

[network]
timeout = 20
min_interval = 2.5
jitter = 1.5
retries = 2          # rpscrape makes retries - 1 attempts: one attempt, never retry a blocked request
retry_delay = 2.0
"""

USER_RACECARD_SETTINGS = """# Written by racepred.
[data_collection]
fetch_stats = false
fetch_profiles = false
max_days = 2

[field_groups]
core = true
basic_info = true
performance = true
jockey = true
trainer = true
weight = true
equipment = true
breeding = true
ownership = true
comments = true
status = true
silk = false
profile = false
stats = false
history = false
medical = false
quotes = false
forecasted_odds = true
"""


@contextmanager
def scrape_lock() -> Iterator[None]:
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK_PATH, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.check_output(("git", *args), cwd=cwd, text=True, stderr=subprocess.STDOUT).strip()


def ensure_rpscrape() -> Path:
    """Clone rpscrape if missing, check out the pinned commit and write our settings files."""
    repo = cfg("scrape", "rpscrape_repo")
    commit = cfg("scrape", "rpscrape_commit")
    if not (RPSCRAPE_DIR / ".git").exists():
        _git("clone", "--quiet", repo, str(RPSCRAPE_DIR))
    if commit:
        head = _git("rev-parse", "HEAD", cwd=RPSCRAPE_DIR)
        if head != commit:
            try:
                _git("checkout", "--quiet", commit, cwd=RPSCRAPE_DIR)
            except subprocess.CalledProcessError:
                _git("fetch", "--quiet", "origin", cwd=RPSCRAPE_DIR)
                _git("checkout", "--quiet", commit, cwd=RPSCRAPE_DIR)
    settings = RPSCRAPE_DIR / "settings"
    default = (settings / "default_settings.toml").read_text()
    fields_part = default[default.index("[fields]") :]
    fields_part = re.sub(r"=\s*false", "= true", fields_part)
    (settings / "user_settings.toml").write_text(USER_SETTINGS + "\n" + fields_part)
    (settings / "user_racecard_settings.toml").write_text(USER_RACECARD_SETTINGS)
    return RPSCRAPE_DIR


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=RPSCRAPE_DIR / "scripts",
        capture_output=True,
        text=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
    )


class RpscrapeScraper:
    name = "rpscrape"

    def __init__(self, timeout_s: int = 3600) -> None:
        self.timeout_s = timeout_s
        self.last_requests: int | None = None

    def results_csv(self, date: dt.date, region: str) -> bytes:
        ensure_rpscrape()
        with scrape_lock():
            try:
                proc = _run(
                    ["rpscrape.py", "-d", date.strftime("%Y/%m/%d"), "-r", region, "--clean"], self.timeout_s
                )
            except subprocess.TimeoutExpired as e:
                raise ScrapeError(f"rpscrape timed out for {date} {region}", "error") from e
        out = proc.stdout + "\n" + proc.stderr
        m = re.search(r"OUTPUT_CSV=(.+)", proc.stdout)
        if BLOCK_PATTERNS.search(out) or "Failed to get results" in out:
            raise ScrapeError(f"rpscrape blocked or failed for {date} {region}: {out[-500:]}", "blocked")
        if proc.returncode != 0 or not m:
            raise ScrapeError(f"rpscrape exit {proc.returncode} for {date} {region}: {out[-500:]}", "error")
        path = Path(m.group(1).strip())
        data = path.read_bytes()
        if not path.name.endswith(".gz"):
            data = gzip.compress(data, mtime=0)
        return data

    def racecards_json(self, date: dt.date) -> bytes:
        ensure_rpscrape()
        today = dt.date.today()
        day = (date - today).days + 1
        if day not in (1, 2):
            raise ScrapeError(f"racecards only cover today and tomorrow, asked for {date}", "error")
        with scrape_lock():
            try:
                proc = _run(["racecards.py", "--day", str(day)], self.timeout_s)
            except subprocess.TimeoutExpired as e:
                raise ScrapeError(f"racecards timed out for {date}", "error") from e
        out = proc.stdout + "\n" + proc.stderr
        path = RPSCRAPE_DIR / "racecards" / f"{date.isoformat()}.json"
        if BLOCK_PATTERNS.search(out):
            raise ScrapeError(f"racecards blocked for {date}: {out[-500:]}", "blocked")
        if proc.returncode != 0 or not path.exists():
            raise ScrapeError(f"racecards exit {proc.returncode} for {date}: {out[-500:]}", "error")
        return path.read_bytes()

    def racecards_due_json(self, date: dt.date, race_ids: list[int]) -> bytes:
        """One meetings request plus one page per race asked for. Sets self.last_requests."""
        ensure_rpscrape()
        self.last_requests = None
        out_path = RPSCRAPE_DIR / "racecards" / f"due_{date.isoformat()}.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        script = str(Path(__file__).with_name("rp_due_cards.py"))
        args = [
            script,
            "--date",
            date.isoformat(),
            "--races",
            ",".join(map(str, race_ids)),
            "--out",
            str(out_path),
        ]
        with scrape_lock():
            try:
                proc = _run(args, self.timeout_s)
            except subprocess.TimeoutExpired as e:
                raise ScrapeError(f"due racecards timed out for {date}", "error") from e
        out = proc.stdout + "\n" + proc.stderr
        m = re.search(r"RACEPRED_REQUESTS=(\d+)", proc.stdout)
        self.last_requests = int(m.group(1)) if m else None
        if BLOCK_PATTERNS.search(out):
            raise ScrapeError(f"due racecards blocked for {date}: {out[-500:]}", "blocked")
        if proc.returncode != 0 or not out_path.exists():
            raise ScrapeError(f"due racecards exit {proc.returncode} for {date}: {out[-500:]}", "error")
        return out_path.read_bytes()


def get_scraper() -> Scraper:
    """RACEPRED_SOURCE=fake gives the synthetic scraper (tests and offline acceptance)."""
    if os.environ.get("RACEPRED_SOURCE", "").lower() == "fake":
        from racepred.sources.fake import FakeScraper

        return FakeScraper()
    return RpscrapeScraper()
