"""Backfill pause after a block (Racing Post 406 or any other block), stored in state/backfill.json.

Any job that is blocked while scraping Racing Post sets the pause. All backfill (scheduled chunks and
manual ranges) waits until it ends; `--force` does not lift it. The pause is never cleared early: it
ends by time, and a later block moves the end to 24 hours after that block.
"""

from __future__ import annotations

import datetime as dt

from racepred.clock import now_utc
from racepred.config import cfg
from racepred.storage import Storage

STATE_KEY = "state/backfill.json"
PAUSE_KEYS = ("paused_until_utc", "paused_at_utc", "pause_reason", "blocked_day")


def pause_backfill(
    storage: Storage, reason: str, blocked_day: dt.date | None = None, now: dt.datetime | None = None
) -> dict:
    now = now or now_utc()
    until = now + dt.timedelta(hours=float(cfg("backfill", "block_pause_hours")))
    state = storage.read_json(STATE_KEY) or {}
    state["paused_until_utc"] = until.isoformat()
    state["paused_at_utc"] = now.isoformat()
    state["pause_reason"] = reason[:300]
    if blocked_day is not None:
        state["blocked_day"] = blocked_day.isoformat()
    storage.write_json(STATE_KEY, state)
    return state


def active_pause(storage: Storage, now: dt.datetime | None = None) -> dict | None:
    """The pause in force at `now`, or None."""
    now = now or now_utc()
    state = storage.read_json(STATE_KEY) or {}
    until = state.get("paused_until_utc")
    if not until or dt.datetime.fromisoformat(until) <= now:
        return None
    return {k: state.get(k) for k in PAUSE_KEYS}


def with_stored_pause(storage: Storage, state: dict) -> dict:
    """Copy the stored pause fields into `state` before writing it, so a pause set meanwhile survives."""
    cur = storage.read_json(STATE_KEY) or {}
    for k in PAUSE_KEYS:
        if k in cur:
            state[k] = cur[k]
        else:
            state.pop(k, None)
    return state
