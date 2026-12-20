"""Price providers (spec 11.4). Interface: get_prices(race_ids) -> DataFrame matching spec 6.5."""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod

import pandas as pd

from racepred.clock import london_date
from racepred.config import cfg
from racepred.parse.names import normalise_name
from racepred.schema import PRICE_COLS, conform
from racepred.sources.rpscrape_parse import parse_racecards
from racepred.sources.rpscrape_runner import Scraper
from racepred.status import read_sources
from racepred.storage import Storage


class PriceProvider(ABC):
    name: str = "none"
    live: bool = False

    @abstractmethod
    def get_prices(self, race_ids: list[int]) -> pd.DataFrame: ...

    @property
    def rp_requests(self) -> int | None:
        """Racing Post requests made by the last get_prices call (0 for providers that make none)."""
        return 0

    def _empty(self) -> pd.DataFrame:
        return conform(pd.DataFrame(), PRICE_COLS)


class RpscrapeCardProvider(PriceProvider):
    """Racecards for the due races only (one meetings request plus one page per due race), using
    rpscrape's own functions. At the pinned commit the only price field is `forecasted_odds`
    (Racing Post forecast SP), so this is a forecast, not a live market price."""

    name = "rpscrape_card"
    live = False

    def __init__(self, scraper: Scraper, day: dt.date | None = None) -> None:
        self.scraper = scraper
        self.day = day or london_date()

    @property
    def rp_requests(self) -> int | None:
        return getattr(self.scraper, "last_requests", None)

    def get_prices(self, race_ids: list[int]) -> pd.DataFrame:
        data = self.scraper.racecards_due_json(self.day, race_ids)
        _, runners = parse_racecards(data, [r.upper() for r in cfg("regions_collect")])
        runners = runners[runners["race_id"].isin(race_ids) & runners["morning_price"].notna()]
        if runners.empty:
            return self._empty()
        df = pd.DataFrame(
            {
                "race_id": runners["race_id"],
                "horse_id": runners["horse_id"],
                "captured_utc": pd.Timestamp.now(tz="UTC").floor("s"),
                "source": self.name,
                "price_decimal": runners["morning_price"],
                "non_runner": runners["non_runner"],
            }
        )
        return conform(df, PRICE_COLS)


class RacingApiProvider(PriceProvider):
    """The Racing API free racecards, matched to Racing Post ids by course, off time and horse name."""

    name = "racingapi"
    live = True

    def __init__(self, card_races: pd.DataFrame, card_runners: pd.DataFrame) -> None:
        self.card_races = card_races
        self.card_runners = card_runners

    def get_prices(self, race_ids: list[int]) -> pd.DataFrame:
        from racepred.sources import racingapi
        from racepred.sources.betfair_sp import normalise_course

        cards = racingapi.free_racecards()
        rows = []
        for race in cards.get("racecards", []):
            course = normalise_course(race.get("course"))
            off = str(race.get("off_time") or race.get("off") or "")[:5]
            for rn in race.get("runners", []):
                decs = []
                for o in rn.get("odds") or []:
                    try:
                        decs.append(float(o.get("decimal")))
                    except (TypeError, ValueError):
                        pass
                if decs:
                    rows.append(
                        {
                            "course_norm": course,
                            "off": off,
                            "horse_norm": normalise_name(rn.get("horse")),
                            "price_decimal": max(decs),
                        }
                    )
        if not rows:
            return self._empty()
        api = pd.DataFrame(rows)
        cr = self.card_races[self.card_races["race_id"].isin(race_ids)].copy()
        cr["course_norm"] = cr["course"].map(normalise_course)
        cr["off"] = cr["off_time_london"].astype(str)
        m = self.card_runners.merge(cr[["race_id", "course_norm", "off"]], on="race_id")
        m["horse_norm"] = m["horse_norm"].astype(str)
        j = m.merge(api, on=["course_norm", "off", "horse_norm"])
        df = pd.DataFrame(
            {
                "race_id": j["race_id"],
                "horse_id": j["horse_id"],
                "captured_utc": pd.Timestamp.now(tz="UTC").floor("s"),
                "source": self.name,
                "price_decimal": j["price_decimal"],
                "non_runner": j["non_runner"],
            }
        )
        return conform(df, PRICE_COLS)


class NoPriceProvider(PriceProvider):
    name = "none"

    def get_prices(self, race_ids: list[int]) -> pd.DataFrame:
        return self._empty()


def choose_provider(
    storage: Storage, scraper: Scraper, card_races: pd.DataFrame, card_runners: pd.DataFrame
) -> PriceProvider:
    """Order of preference settled by Probe C and D results in state/sources.json."""
    src = read_sources(storage)
    card = src.get("rpscrape_card", {})
    api = src.get("racingapi", {})
    if api.get("available") and api.get("has_prices"):
        from racepred.sources import racingapi

        if racingapi.available():
            return RacingApiProvider(card_races, card_runners)
    if card.get("odds_populated", 1.0) > 0 and not card.get("blocked"):
        return RpscrapeCardProvider(scraper)
    return NoPriceProvider()
