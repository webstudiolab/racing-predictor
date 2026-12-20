"""Build probes (spec 13.1). Results go to DECISIONS.md (between markers) and state/sources.json."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import time
import traceback
from pathlib import Path

from racepred.config import ROOT, cfg
from racepred.status import record_source
from racepred.storage import Storage

START = "<!-- PROBES:START -->"
END = "<!-- PROBES:END -->"


def _recent_racing_date(today: dt.date) -> dt.date:
    d = today - dt.timedelta(days=1)
    while (d.month, d.day) in ((12, 24), (12, 25)):
        d -= dt.timedelta(days=1)
    return d


def probe_a(storage: Storage, lines: list[str], location: str) -> None:
    from racepred.sources.rpscrape_parse import parse_results, read_results_csv
    from racepred.sources.rpscrape_runner import RPSCRAPE_DIR, RpscrapeScraper, ScrapeError

    day = _recent_racing_date(dt.date.today())
    lines.append(f"### Probe A, results ({location}, {day.isoformat()}, GB)")
    try:
        data = RpscrapeScraper(timeout_s=2400).results_csv(day, "gb")
        raw = read_results_csv(data)
        races, runners = parse_results(data)
        lines.append(f"- Output path: `{RPSCRAPE_DIR}/data/region/gb/all/{day.strftime('%Y_%m_%d')}.csv.gz`")
        lines.append(f"- Header ({len(raw.columns)} columns): `{','.join(raw.columns)}`")
        lines.append(f"- Rows: {len(raw)}; races parsed: {len(races)}; runners parsed: {len(runners)}")
        empty = [c for c in runners.columns if runners[c].isna().all()] + [
            c for c in races.columns if races[c].isna().all()
        ]
        lines.append(f"- Canonical columns with no data: {', '.join(empty) or 'none'}")
        record_source(storage, "rpscrape", ok=True, probe_location=location)
    except ScrapeError as e:
        lines.append(f"- FAILED ({e.kind}): {str(e)[:400]}")
        record_source(storage, "rpscrape", ok=False, error=str(e), probe_location=location)
    except Exception as e:  # noqa: BLE001
        lines.append(f"- FAILED: {e!r}")
        lines.append("```\n" + traceback.format_exc()[-1500:] + "\n```")
        record_source(storage, "rpscrape", ok=False, error=repr(e), probe_location=location)


def probe_c(storage: Storage, lines: list[str]) -> None:
    from racepred.sources.rpscrape_parse import parse_racecards
    from racepred.sources.rpscrape_runner import RPSCRAPE_DIR, RpscrapeScraper

    day = dt.date.today()
    lines.append(f"### Probe C, racecards ({day.isoformat()})")
    try:
        regions = [r.upper() for r in cfg("regions_collect")]
        scraper = RpscrapeScraper(timeout_s=2400)
        data = scraper.racecards_json(day, regions)
        obj = json.loads(data)
        sample = next(iter(next(iter(next(iter(obj.values())).values())).values()))
        lines.append(f"- Output path: `{RPSCRAPE_DIR}/racecards/{day.isoformat()}.json`")
        lines.append(f"- Race fields: `{','.join(sorted(k for k in sample if k != 'runners'))}`")
        if sample.get("runners"):
            lines.append(f"- Runner fields: `{','.join(sorted(sample['runners'][0]))}`")
        races, runners = parse_racecards(data, regions)
        lines.append(f"- Racing Post requests: {scraper.last_requests} (GB/IRE meetings only)")
        populated = runners["morning_price"].notna().mean() if len(runners) else 0
        lines.append(
            f"- GB/IRE races {len(races)}, runners {len(runners)}; forecasted_odds populated for {populated:.0%}"
        )
        storage.write_json("state/probe_cards.json", {"odds_populated": float(populated)})
        record_source(storage, "rpscrape_card", ok=True, odds_populated=float(populated))
    except Exception as e:  # noqa: BLE001
        lines.append(f"- FAILED: {str(e)[:400]}")
        record_source(storage, "rpscrape_card", ok=False, error=str(e))


def probe_d(storage: Storage, lines: list[str]) -> None:
    from racepred.sources import racingapi

    lines.append("### Probe D, The Racing API")
    if not racingapi.available():
        lines.append("- RACINGAPI_USER / RACINGAPI_PASS absent: provider marked unavailable.")
        record_source(
            storage, "racingapi", ok=False, error="no credentials", counts_for_block=False, available=False
        )
        return
    try:
        cards = racingapi.free_racecards()
        rc = (cards.get("racecards") or [{}])[0]
        lines.append(f"- Free racecards race fields: `{','.join(sorted(rc))}`")
        if rc.get("runners"):
            lines.append(f"- Runner fields: `{','.join(sorted(rc['runners'][0]))}`")
        has_odds = bool(racingapi.runner_prices(cards))
        lines.append(f"- Prices on free plan: {'yes' if has_odds else 'no'}")
        res = racingapi.free_results()
        lines.append(
            f"- Free results keys: `{','.join(sorted(res)) if isinstance(res, dict) else type(res).__name__}`"
        )
        record_source(storage, "racingapi", ok=True, available=True, has_prices=has_odds)
    except Exception as e:  # noqa: BLE001
        lines.append(f"- FAILED: {e!r}")
        record_source(storage, "racingapi", ok=False, error=repr(e), counts_for_block=False, available=False)


def _fetch_with_retry(fetch, day: dt.date, region: str, wait: float = 10.0):
    df = fetch(day, region)
    if len(df) == 0:
        time.sleep(wait)
        df = fetch(day, region)
    return df


def probe_e(storage: Storage, lines: list[str]) -> None:
    import requests

    from racepred.sources.betfair_sp import UA, fetch_bsp

    lines.append("### Probe E, Betfair SP files")
    try:
        listing = requests.get("https://promo.betfair.com/betfairsp/prices/", headers=UA, timeout=20)
        lines.append(f"- Directory listing: HTTP {listing.status_code}")
        day = _recent_racing_date(dt.date.today()) - dt.timedelta(days=1)
        df = _fetch_with_retry(fetch_bsp, day, "gb")
        lines.append(
            f"- UK win file for {day}: {len(df)} runners with BSP (named dwbfpricesukwin{{DDMMYYYY}}.csv, holds the previous day)"
        )
        ire = _fetch_with_retry(fetch_bsp, day, "ire")
        lines.append(f"- IRE win file for {day}: {len(ire)} runners")
        # One empty or redirected download is common and temporary: only switch BSP off when both fail.
        ok = len(df) > 0 or len(ire) > 0
        record_source(
            storage, "betfair_sp", ok=ok, error="" if ok else "no rows", counts_for_block=False, enabled=ok
        )
    except Exception as e:  # noqa: BLE001
        lines.append(f"- FAILED, disabled: {e!r}")
        record_source(storage, "betfair_sp", ok=False, error=repr(e), counts_for_block=False, enabled=False)


def write_probe_block(lines: list[str], path: Path | None = None) -> None:
    path = path or ROOT / "DECISIONS.md"
    text = path.read_text() if path.exists() else "# Decisions\n"
    block = "\n".join(
        [START, f"_Last probe run: {dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M} UTC_", "", *lines, END]
    )
    if START in text and END in text:
        text = text[: text.index(START)] + block + text[text.index(END) + len(END) :]
    else:
        text = text.rstrip() + "\n\n## Probe results (written by `racepred probe`)\n\n" + block + "\n"
    path.write_text(text)


def run_probes(storage: Storage, location: str | None = None, write_decisions: bool = True) -> list[str]:
    location = location or ("github-actions" if os.environ.get("GITHUB_ACTIONS") else "local")
    lines: list[str] = []
    probe_a(storage, lines, location)
    lines.append("### Probe B, settings")
    lines.append(
        "- `settings/user_settings.toml` written with every field on, `auto_update = false`, gzip on."
    )
    lines.append(
        "- No Racing Post account fields exist in this rpscrape version; RP_EMAIL/RP_PASSWORD are not used."
    )
    probe_c(storage, lines)
    probe_d(storage, lines)
    probe_e(storage, lines)
    if write_decisions:
        write_probe_block(lines)
    return lines


def probe_f(storage: Storage) -> None:
    """Runner location probe: Probe A from wherever this runs, recorded in state/sources.json only."""
    lines: list[str] = []
    probe_a(storage, lines, "github-actions" if os.environ.get("GITHUB_ACTIONS") else "local")
    storage.write_bytes("state/probe_f.md.gz", gzip.compress("\n".join(lines).encode(), mtime=0))
