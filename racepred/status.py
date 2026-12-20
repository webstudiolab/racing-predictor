"""Runs log (state/runs.parquet) and source health (state/sources.json)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import pandas as pd

from racepred.config import cfg
from racepred.storage import Storage

RUNS_KEY = "state/runs.parquet"
SOURCES_KEY = "state/sources.json"


def utcnow() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def read_runs(storage: Storage) -> pd.DataFrame:
    df = storage.read_parquet_or_empty(RUNS_KEY)
    if df.empty:
        return pd.DataFrame(
            columns=["job", "started_utc", "finished_utc", "status", "rows_written", "message"]
        )
    return df


def append_run(
    storage: Storage,
    job: str,
    started: pd.Timestamp,
    status: str,
    rows_written: int = 0,
    message: str = "",
    finished: pd.Timestamp | None = None,
) -> None:
    row = pd.DataFrame(
        [
            {
                "job": job,
                "started_utc": started,
                "finished_utc": finished if finished is not None else utcnow(),
                "status": status,
                "rows_written": int(rows_written),
                "message": message[:2000],
            }
        ]
    )
    old = read_runs(storage)
    out = pd.concat([old, row], ignore_index=True) if len(old) else row
    out["started_utc"] = pd.to_datetime(out["started_utc"], utc=True)
    out["finished_utc"] = pd.to_datetime(out["finished_utc"], utc=True)
    out["rows_written"] = out["rows_written"].astype("int64")
    storage.write_parquet(RUNS_KEY, out)


@dataclass
class RunRecorder:
    storage: Storage
    job: str
    started: pd.Timestamp = field(default_factory=utcnow)
    rows: int = 0
    messages: list[str] = field(default_factory=list)
    status: str = "ok"

    def note(self, msg: str) -> None:
        self.messages.append(msg)


@contextmanager
def recorded_run(storage: Storage, job: str) -> Iterator[RunRecorder]:
    rec = RunRecorder(storage, job)
    try:
        yield rec
    except Exception as e:
        append_run(storage, job, rec.started, "failed", rec.rows, "; ".join([*rec.messages, repr(e)]))
        raise
    append_run(storage, job, rec.started, rec.status, rec.rows, "; ".join(rec.messages))


def read_sources(storage: Storage) -> dict:
    return storage.read_json(SOURCES_KEY, default={}) or {}


def record_source(
    storage: Storage, source: str, ok: bool, error: str = "", counts_for_block: bool = True, **extra: object
) -> dict:
    """Update consecutive failures. A source is blocked after N consecutive failures on racing days."""
    sources = read_sources(storage)
    s = sources.get(
        source, {"last_ok_utc": None, "consecutive_failures": 0, "blocked": False, "last_error": ""}
    )
    if ok:
        s.update(last_ok_utc=utcnow().isoformat(), consecutive_failures=0, blocked=False)
    else:
        if counts_for_block:
            s["consecutive_failures"] = int(s.get("consecutive_failures", 0)) + 1
        s["last_error"] = error[:500]
        s["last_error_utc"] = utcnow().isoformat()
        if s["consecutive_failures"] >= int(cfg("scrape", "consecutive_failures_for_block")):
            s["blocked"] = True
    s.update(extra)
    sources[source] = s
    storage.write_json(SOURCES_KEY, sources)
    return s


def last_ok(storage: Storage, job: str) -> pd.Timestamp | None:
    runs = read_runs(storage)
    if runs.empty:
        return None
    ok = runs[(runs["job"] == job) & (runs["status"] == "ok")]
    return None if ok.empty else pd.Timestamp(ok["finished_utc"].max())


def status_summary(storage: Storage) -> dict:
    from racepred.pipeline.backfill import backfill_progress

    runs = read_runs(storage)
    size = storage.size_bytes()
    return {
        "sources": read_sources(storage),
        "last_runs": runs.tail(10).to_dict("records") if len(runs) else [],
        "backfill": backfill_progress(storage),
        "bucket_bytes": size,
        "bucket_gb": round(size / 1e9, 3),
        "size_warning": size / 1e9 >= float(cfg("storage", "size_warning_gb")),
        "generated_utc": dt.datetime.now(dt.UTC).isoformat(),
    }
