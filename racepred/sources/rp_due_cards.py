"""Racecards for chosen races only, using rpscrape's own functions (run with cwd = rpscrape/scripts).

rpscrape's racecards.py command line can only fetch a whole day (every race worldwide). Its functions
take the meeting list, so this script fetches the day's meeting list once, keeps only the races asked
for, and passes them to rpscrape's scrape_racecards with rpscrape's own client, pacing and parser.

Prints RACEPRED_REQUESTS=<n>, the number of Racing Post requests made, whatever the outcome.

Usage: python rp_due_cards.py --date YYYY-MM-DD --races 123,456 --out /path/file.json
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--races", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    race_ids = {int(x) for x in args.races.split(",") if x.strip()}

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
        wanted = filter_meetings(meetings, race_ids)
        cards = scrape_racecards(wanted, args.date, load_field_config(), client) if wanted else {}
        with open(args.out, "wb") as fh:
            fh.write(dumps(cards))
    finally:
        print(f"RACEPRED_REQUESTS={count['n']}", flush=True)


if __name__ == "__main__":
    main()
