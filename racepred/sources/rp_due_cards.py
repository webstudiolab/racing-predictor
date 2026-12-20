"""Racecards for chosen races or countries only, using rpscrape's own functions (cwd = rpscrape/scripts).

rpscrape's racecards.py command line fetches a whole day, or a single country. Its functions take the
meeting list, so this script fetches the day's meeting list once, keeps only the meetings in the
countries asked for and, with --races, only the races asked for, and passes them to rpscrape's
scrape_racecards with rpscrape's own client, pacing and parser.

Prints RACEPRED_REQUESTS=<n>, the number of Racing Post requests made, whatever the outcome.

Usage: python rp_due_cards.py --date YYYY-MM-DD [--races 123,456] [--regions gb,ire] --out /path/file.json
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.getcwd())


def filter_meetings(meetings: list[dict], race_ids: set[int]) -> list[dict]:
    out = []
    for m in meetings:
        races = [r for r in m.get("races", []) if int(r["raceId"]) in race_ids]
        if races:
            out.append({**m, "races": races})
    return out


def filter_regions(meetings: list[dict], regions: set[str]) -> list[dict]:
    """Meetings whose venue country is in `regions` (case ignored, as rpscrape's own --region)."""
    return [m for m in meetings if str(m.get("venueCountryCode", "")).lower() in regions]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--races", default=None)
    ap.add_argument("--regions", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    from orjson import dumps
    from racecards import get_meetings, load_field_config, scrape_racecards
    from utils.network import NetworkClient
    from utils.settings import Settings

    client = NetworkClient(**Settings().network)
    count = {"n": 0}
    real_get = client.get

    def counting_get(url, *a, **k):
        count["n"] += 1
        return real_get(url, *a, **k)

    client.get = counting_get  # type: ignore[method-assign]
    try:
        meetings = get_meetings(client, [args.date]).get(args.date, [])
        wanted = meetings
        if args.regions:
            wanted = filter_regions(wanted, {x.strip().lower() for x in args.regions.split(",") if x.strip()})
        if args.races is not None:
            wanted = filter_meetings(wanted, {int(x) for x in args.races.split(",") if x.strip()})
        cards = scrape_racecards(wanted, args.date, load_field_config(), client) if wanted else {}
        with open(args.out, "wb") as fh:
            fh.write(dumps(cards))
    finally:
        print(f"RACEPRED_REQUESTS={count['n']}", flush=True)


if __name__ == "__main__":
    main()
