"""The Racing API (theracingapi.com) free endpoints: optional fallback for cards and results.

Only used when RACINGAPI_USER and RACINGAPI_PASS exist. Probe D records which fields come back.
"""

from __future__ import annotations

import os
from typing import Any

import requests

BASE = "https://api.theracingapi.com/v1"


def credentials() -> tuple[str, str] | None:
    u, p = os.environ.get("RACINGAPI_USER"), os.environ.get("RACINGAPI_PASS")
    return (u, p) if u and p else None


def available() -> bool:
    return credentials() is not None


def get(path: str, params: dict[str, Any] | None = None, timeout: int = 30) -> Any:
    creds = credentials()
    if creds is None:
        raise RuntimeError("Racing API credentials are not set")
    r = requests.get(f"{BASE}{path}", params=params or {}, auth=creds, timeout=timeout)
    r.raise_for_status()
    return r.json()


def free_racecards(day: str = "today") -> Any:
    return get("/racecards/free", {"day": day})


def free_results() -> Any:
    return get("/results/today/free")


def runner_prices(card: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract best decimal back price per runner from a free racecard response, if any odds are present."""
    out = []
    for race in card.get("racecards", []):
        for rn in race.get("runners", []):
            odds = rn.get("odds") or []
            decs = []
            for o in odds:
                try:
                    decs.append(float(o.get("decimal")))
                except (TypeError, ValueError):
                    continue
            if decs:
                out.append(
                    {"race_id": race.get("race_id"), "horse": rn.get("horse"), "price_decimal": max(decs)}
                )
    return out
