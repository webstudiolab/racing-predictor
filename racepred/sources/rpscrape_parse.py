"""Map rpscrape output (results CSV, racecards JSON) to the canonical schema (spec 6.2 to 6.4).

Column names were taken from rpscrape-community at the pinned commit (models/race.py RaceInfo and
RunnerInfo, settings/default_settings.toml); see DECISIONS.md for the full header and gaps.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from racepred.config import cfg
from racepred.parse.comments import style_score
from racepred.parse.distance import distance_yards
from racepred.parse.going import going_group, going_index, normalise_going
from racepred.parse.names import normalise_name
from racepred.parse.odds import parse_odds
from racepred.parse.weight import parse_weight_lbs
from racepred.schema import CARD_RACE_COLS, CARD_RUNNER_COLS, RACE_COLS, RUNNER_COLS, conform

LONDON = ZoneInfo("Europe/London")
EUR_TO_GBP = 0.85

RESULTS_HEADER = [
    "date",
    "region",
    "course_id",
    "course",
    "course_detail",
    "race_id",
    "off",
    "race_name",
    "type",
    "class",
    "pattern",
    "rating_band",
    "age_band",
    "sex_rest",
    "dist",
    "dist_f",
    "dist_m",
    "dist_y",
    "going",
    "surface",
    "ran",
    "num",
    "pos",
    "draw",
    "ovr_btn",
    "btn",
    "horse_id",
    "horse",
    "age",
    "sex",
    "wgt",
    "lbs",
    "hg",
    "time",
    "secs",
    "sp",
    "dec",
    "jockey_id",
    "jockey",
    "trainer_id",
    "trainer",
    "prize",
    "or",
    "rpr",
    "ts",
    "sire_id",
    "sire",
    "dam_id",
    "dam",
    "damsire_id",
    "damsire",
    "owner_id",
    "owner",
    "silk_url",
    "comment",
]

AW_GOINGS = {"fast", "standard to fast", "standard", "standard to slow", "slow"}
STATUS_CODES = {"PU", "F", "UR", "BD", "RO", "SU", "RR", "DSQ"}
RACE_TYPE_MAP = {
    "flat": "Flat",
    "f": "Flat",
    "hurdle": "Hurdle",
    "h": "Hurdle",
    "chase": "Chase",
    "c": "Chase",
    "nh flat": "NH Flat",
    "b": "NH Flat",
    "bumper": "NH Flat",
    "nhf": "NH Flat",
}


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, float) and np.isnan(v)) or str(v).strip() in ("", "-", "nan", "None")


def _num(v: Any) -> float | None:
    if _blank(v):
        return None
    try:
        return float(str(v).replace(",", "").replace("£", "").replace("€", "").strip())
    except ValueError:
        return None


def _region(v: Any) -> str:
    s = str(v or "").strip().upper()
    return {"IE": "IRE", "UK": "GB", "ENG": "GB", "SCO": "GB", "WAL": "GB"}.get(s, s)


NH_FLAT_NAME = re.compile(r"\b(national hunt|i?nh)\s+flat\b|\bbumper\b", re.I)


def race_type_of(v: Any, race_name: Any = None) -> str | None:
    """Map rpscrape's type, correcting its fallback.

    rpscrape knows Racing Post type codes F, H and C only and labels anything else "NH Flat", which
    turns all-weather flat races into bumpers. A bumper is always named as one ("National Hunt Flat",
    "INH Flat", "NH Flat", "Bumper"), so the name decides between Flat and NH Flat.
    """
    if _blank(v):
        return None
    rtype = RACE_TYPE_MAP.get(str(v).strip().lower())
    if race_name is not None and rtype in ("NH Flat", "Flat"):
        return "NH Flat" if NH_FLAT_NAME.search(str(race_name)) else "Flat"
    return rtype


def surface_of(going_raw: Any, course: Any, surface_raw: Any = None) -> str:
    s = str(surface_raw or "").strip().lower()
    if s in ("aw", "all weather", "all-weather", "polytrack", "tapeta", "fibresand", "dirt"):
        return "AW"
    if "(aw)" in str(course or "").lower():
        return "AW"
    if normalise_going(going_raw) in AW_GOINGS:
        return "AW"
    return "Turf"


def class_of(v: Any) -> int | None:
    if _blank(v):
        return None
    m = re.search(r"(\d)", str(v))
    return int(m.group(1)) if m else None


def is_handicap(race_name: Any, rating_band: Any, flag: Any = None) -> bool:
    if isinstance(flag, bool):
        return flag
    name = str(race_name or "").lower()
    return "handicap" in name or "hcap" in name or "h'cap" in name or not _blank(rating_band)


def off_utc(date: str, off: str) -> pd.Timestamp | None:
    try:
        local = pd.Timestamp(f"{date} {off}").tz_localize(LONDON)
    except (ValueError, TypeError):
        return None
    return local.tz_convert("UTC")


def normalise_off(off: Any) -> str:
    """'1:30', '13:30', '2026-12-19T13:30:00+00:00' -> 'HH:MM' London. Racing Post shows 12h times
    without am/pm on results pages; times before 10 are taken as pm (racing never starts before 10:00)."""
    s = str(off or "").strip()
    if "T" in s:
        ts = pd.Timestamp(s)
        if ts.tzinfo is not None:
            ts = ts.tz_convert(LONDON)
        return ts.strftime("%H:%M")
    m = re.match(r"^(\d{1,2}):(\d{2})", s)
    if not m:
        return ""
    h, mi = int(m.group(1)), int(m.group(2))
    if h < 10:
        h += 12
    return f"{h:02d}:{mi:02d}"


def _headgear(hg: Any) -> tuple[str | None, bool]:
    if _blank(hg):
        return None, False
    s = str(hg).strip()
    first = s.endswith("1")
    return (s.rstrip("1") or None), first


def _prize_gbp(v: Any) -> float | None:
    if _blank(v):
        return None
    s = str(v)
    val = _num(s)
    if val is None:
        return None
    return val * EUR_TO_GBP if "€" in s else val


def _status(pos: str) -> tuple[int | None, str]:
    p = str(pos or "").strip().upper()
    if p.isdigit():
        return int(p), "finished"
    if p in STATUS_CODES:
        return None, p
    return None, "other"


def read_results_csv(data: bytes) -> pd.DataFrame:
    """Decode a (possibly gzipped) rpscrape CSV. Races with malformed rows are dropped whole."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    text = data.decode("utf-8", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return pd.DataFrame(columns=RESULTS_HEADER)
    header = rows[0]
    good, bad_races = [], set()
    for r in rows[1:]:
        if not r:
            continue
        if len(r) != len(header):
            if "race_id" in header and len(r) > header.index("race_id"):
                bad_races.add(r[header.index("race_id")])
            continue
        good.append(r)
    df = pd.DataFrame(good, columns=header, dtype="object")
    if bad_races and "race_id" in df.columns:
        df = df[~df["race_id"].isin(bad_races)]
    df.attrs["dropped_races"] = sorted(bad_races)
    return df


def parse_results(data: bytes) -> tuple[pd.DataFrame, pd.DataFrame]:
    """rpscrape results CSV -> (races, runners) in canonical schema."""
    raw = read_results_csv(data)
    if raw.empty:
        return conform(pd.DataFrame(), RACE_COLS), conform(pd.DataFrame(), RUNNER_COLS)
    cap = float(cfg("features", "beaten_lengths_cap"))
    races, runners = [], []
    for race_id, g in raw.groupby("race_id", sort=False):
        first = g.iloc[0]
        rtype = race_type_of(first.get("type"), first.get("race_name")) or "Flat"
        surface = surface_of(first.get("going"), first.get("course"), first.get("surface"))
        gi = going_index(first.get("going"), surface)
        off = normalise_off(first.get("off"))
        positions = []
        rows = []
        for _, r in g.iterrows():
            pos, status = _status(r.get("pos"))
            positions.append(pos)
            sp, fav = parse_odds(r.get("sp"))
            dec = _num(r.get("dec"))
            hg, hg_first = _headgear(r.get("hg"))
            btn = _num(r.get("ovr_btn"))
            if pos == 1:
                btn = 0.0
            weight = _num(r.get("lbs")) or parse_weight_lbs(r.get("wgt"))
            rows.append(
                {
                    "race_id": int(race_id),
                    "horse_id": int(float(r["horse_id"])),
                    "horse": str(r.get("horse") or "").strip(),
                    "horse_norm": normalise_name(r.get("horse")),
                    "age": _num(r.get("age")),
                    "sex": (str(r.get("sex") or "").strip().lower()[:1] or None),
                    "draw": _num(r.get("draw")),
                    "weight_lbs": weight,
                    "claim_lbs": 0,
                    "headgear": hg,
                    "headgear_first_time": hg_first,
                    "or_rating": _num(r.get("or")),
                    "rpr": _num(r.get("rpr")),
                    "ts": _num(r.get("ts")),
                    "jockey_id": _num(r.get("jockey_id")),
                    "jockey": r.get("jockey"),
                    "trainer_id": _num(r.get("trainer_id")),
                    "trainer": r.get("trainer"),
                    "owner_id": _num(r.get("owner_id")),
                    "sire_id": _num(r.get("sire_id")),
                    "dam_id": _num(r.get("dam_id")),
                    "damsire_id": _num(r.get("damsire_id")),
                    "sire": r.get("sire") or None,
                    "position": pos,
                    "status": status,
                    "beaten_lengths": None if btn is None or status != "finished" else min(btn, cap),
                    "sp_decimal": dec if dec and dec > 1 else sp,
                    "sp_fav": fav,
                    "bsp": None,
                    "comment": r.get("comment") or None,
                    "style_score": style_score(r.get("comment")),
                    "_prize": r.get("prize"),
                    "_secs": r.get("secs"),
                }
            )
        counts = pd.Series([p for p in positions if p is not None]).value_counts()
        for row in rows:
            p = row["position"]
            row["dead_heat"] = bool(p is not None and counts.get(p, 0) > 1)
            row["won"] = 1 if p == 1 else 0
        winner = next((r for r in rows if r["position"] == 1), None)
        prize = _prize_gbp(winner["_prize"]) if winner else None
        races.append(
            {
                "race_id": int(race_id),
                "date": pd.Timestamp(first.get("date")),
                "off_time_london": off,
                "off_utc": off_utc(str(first.get("date")), off),
                "region": _region(first.get("region")),
                "course_id": _num(first.get("course_id")),
                "course": first.get("course"),
                "race_name": first.get("race_name"),
                "race_type": rtype,
                "code": "flat" if rtype == "Flat" else "jumps",
                "surface": surface,
                "distance_yards": distance_yards(first.get("dist"), first.get("dist_y"), first.get("dist_f")),
                "going_raw": first.get("going"),
                "going_index": gi,
                "going_group": going_group(gi, surface),
                "race_class": class_of(first.get("class")),
                "pattern": first.get("pattern") or None,
                "is_handicap": is_handicap(first.get("race_name"), first.get("rating_band")),
                "age_band": first.get("age_band") or None,
                "rating_band": first.get("rating_band") or None,
                "prize_gbp": prize,
                "field_size": len(rows),
                "winning_time_s": _num(winner["_secs"]) if winner else None,
            }
        )
        runners.extend(rows)
    races_df = pd.DataFrame(races)
    races_df["distance_f"] = pd.to_numeric(races_df["distance_yards"]) / 220.0
    return conform(races_df, RACE_COLS), conform(pd.DataFrame(runners), RUNNER_COLS)


def _get(d: dict[str, Any], *names: str) -> Any:
    for n in names:
        if n in d and not _blank(d[n]):
            return d[n]
    return None


def _winner_prize(card: dict[str, Any]) -> float | None:
    prizes = card.get("prizes") or []
    for p in prizes:
        if isinstance(p, dict) and "1" in p:
            return _prize_gbp(p["1"])
    return _prize_gbp(card.get("prize_winner")) if card.get("prize_winner") else None


def parse_racecards(data: bytes, regions: list[str] | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """rpscrape racecards JSON {region: {course: {off: racecard}}} -> (card races, card runners)."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    obj = json.loads(data.decode("utf-8"))
    wanted = {r.upper() for r in regions} if regions else None
    races, runners = [], []
    for region_key, courses in obj.items():
        for _course, offs in courses.items():
            for _off, card in offs.items():
                region = _region(card.get("region") or region_key)
                if wanted and region not in wanted:
                    continue
                rtype = race_type_of(card.get("race_type"), card.get("race_name")) or "Flat"
                surface = surface_of(card.get("going"), card.get("course"), card.get("surface"))
                gi = going_index(card.get("going"), surface)
                off = normalise_off(card.get("off_time"))
                date = str(card.get("date"))
                race_id = int(card["race_id"])
                rlist = card.get("runners") or []
                races.append(
                    {
                        "race_id": race_id,
                        "date": pd.Timestamp(date),
                        "off_time_london": off,
                        "off_utc": off_utc(date, off),
                        "region": region,
                        "course_id": _num(card.get("course_id")),
                        "course": card.get("course"),
                        "race_name": card.get("race_name"),
                        "race_type": rtype,
                        "code": "flat" if rtype == "Flat" else "jumps",
                        "surface": surface,
                        "distance_yards": distance_yards(
                            card.get("distance"), card.get("distance_y"), card.get("distance_f")
                        ),
                        "going_raw": card.get("going"),
                        "going_index": gi,
                        "going_group": going_group(gi, surface),
                        "race_class": class_of(card.get("race_class")),
                        "pattern": card.get("pattern") or None,
                        "is_handicap": is_handicap(
                            card.get("race_name"), card.get("rating_band"), card.get("handicap")
                        ),
                        "age_band": card.get("age_band") or None,
                        "rating_band": card.get("rating_band") or None,
                        "prize_gbp": _winner_prize(card),
                        "declared_runners": card.get("field_size") or len(rlist),
                    }
                )
                for r in rlist:
                    hid = _get(r, "horse_id")
                    if hid is None:
                        continue
                    sex = _get(r, "sex_code", "sex")
                    runners.append(
                        {
                            "race_id": race_id,
                            "horse_id": int(hid),
                            "horse": _get(r, "name", "horse"),
                            "horse_norm": normalise_name(_get(r, "name", "horse")),
                            "age": _get(r, "age"),
                            "sex": str(sex).strip().lower()[:1] if sex else None,
                            "draw": _get(r, "draw"),
                            "weight_lbs": _get(r, "lbs"),
                            "claim_lbs": _get(r, "jockey_allowance", "claim") or 0,
                            "headgear": _get(r, "headgear"),
                            "headgear_first_time": bool(r.get("headgear_first")),
                            "or_rating": _get(r, "ofr", "or"),
                            "jockey_id": _get(r, "jockey_id"),
                            "jockey": _get(r, "jockey"),
                            "trainer_id": _get(r, "trainer_id"),
                            "trainer": _get(r, "trainer"),
                            "owner_id": _get(r, "owner_id"),
                            "sire_id": _get(r, "sire_id"),
                            "dam_id": _get(r, "dam_id"),
                            "damsire_id": _get(r, "damsire_id"),
                            "sire": _get(r, "sire"),
                            "non_runner": bool(r.get("non_runner")),
                            "morning_price": _get(r, "forecasted_odds"),
                        }
                    )
    races_df = pd.DataFrame(races)
    if len(races_df):
        races_df["distance_f"] = pd.to_numeric(races_df["distance_yards"]) / 220.0
    return conform(races_df, CARD_RACE_COLS), conform(pd.DataFrame(runners), CARD_RUNNER_COLS)


def cards_from_results(races: pd.DataFrame, runners: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rebuild a card from stored results (used for past dates, which rpscrape racecards cannot fetch).

    Morning price is not known for past dates; SP is used in its place and labelled as such in DECISIONS.md.
    """
    r = races.copy()
    r["declared_runners"] = r["field_size"]
    ru = runners.copy()
    ru["non_runner"] = False
    ru["morning_price"] = ru["sp_decimal"]
    return conform(r, CARD_RACE_COLS), conform(ru, CARD_RUNNER_COLS)
