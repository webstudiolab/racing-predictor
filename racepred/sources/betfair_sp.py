"""Betfair SP enrichment from the public daily CSV files (Probe E).

Probe E (2026-12-20): the directory listing https://promo.betfair.com/betfairsp/prices/ returns 404,
but daily files download directly as dwbfprices{uk|ire}win{DDMMYYYY}.csv. A file named for date X
holds races run on X minus 1 day, so for race date D we read the files for D+1 and D and filter on
event_dt. Matching is on date, course, off time and normalised horse name.
"""

from __future__ import annotations

import datetime as dt
import io
import re

import pandas as pd
import requests

from racepred.parse.names import normalise_name

BASE = "https://promo.betfair.com/betfairsp/prices/dwbfprices{region}win{ddmmyyyy}.csv"
UA = {"User-Agent": "racepred/1.0 (personal research)"}


def file_url(region: str, day: dt.date) -> str:
    return BASE.format(
        region="uk" if region.lower() in ("gb", "uk") else "ire", ddmmyyyy=day.strftime("%d%m%Y")
    )


def parse_bsp_csv(text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text))
    if df.empty or "event_dt" not in df.columns:
        return pd.DataFrame(columns=["date", "off_time_london", "course_norm", "horse_norm", "bsp"])
    ts = pd.to_datetime(df["event_dt"], format="%d-%m-%Y %H:%M", errors="coerce")
    out = pd.DataFrame(
        {
            "date": ts.dt.normalize(),
            "off_time_london": ts.dt.strftime("%H:%M"),
            "course_norm": df["menu_hint"].astype(str).map(course_from_menu_hint),
            "horse_norm": df["selection_name"].map(normalise_name),
            "bsp": pd.to_numeric(df["bsp"], errors="coerce"),
        }
    )
    return out.dropna(subset=["date"])


def course_from_menu_hint(hint: str) -> str:
    """'Chelmsford City 17th Dec' -> 'chelmsford city'."""
    s = re.sub(r"\s+\d{1,2}(st|nd|rd|th)\s+\w{3}.*$", "", hint.strip())
    return normalise_course(s)


def normalise_course(name: object) -> str:
    s = normalise_name(re.sub(r"\(.*?\)", "", str(name or "")))
    return s.replace(" aw", "").strip()


def fetch_bsp(day: dt.date, region: str, timeout: int = 30) -> pd.DataFrame:
    frames = []
    for file_day in (day + dt.timedelta(days=1), day):
        r = requests.get(file_url(region, file_day), headers=UA, timeout=timeout, allow_redirects=False)
        if r.status_code == 200 and r.text.startswith("event_id"):
            frames.append(parse_bsp_csv(r.text))
    if not frames:
        return pd.DataFrame(columns=["date", "off_time_london", "course_norm", "horse_norm", "bsp"])
    df = pd.concat(frames, ignore_index=True)
    df = df[df["date"] == pd.Timestamp(day)]
    return df.drop_duplicates(["off_time_london", "course_norm", "horse_norm"])


def enrich_bsp(races: pd.DataFrame, runners: pd.DataFrame, bsp: pd.DataFrame) -> pd.DataFrame:
    """Fill runners.bsp where missing, matching on date, course, off time and normalised name."""
    if bsp.empty or runners.empty:
        return runners
    keys = races[["race_id", "date", "off_time_london", "course"]].copy()
    keys["course_norm"] = keys["course"].map(normalise_course)
    m = runners[["race_id", "horse_id", "horse_norm"]].merge(keys, on="race_id", how="left")
    m["horse_norm"] = m["horse_norm"].astype(str)
    b = bsp.copy()
    b["date"] = pd.to_datetime(b["date"])
    m["date"] = pd.to_datetime(m["date"])
    m["off_time_london"] = m["off_time_london"].astype(str)
    j = m.merge(b, on=["date", "off_time_london", "course_norm", "horse_norm"], how="left")
    fill = j.set_index(["race_id", "horse_id"])["bsp"]
    out = runners.copy()
    idx = pd.MultiIndex.from_frame(out[["race_id", "horse_id"]])
    new = pd.Series(fill.reindex(idx).to_numpy(), index=out.index).astype("float32")
    out["bsp"] = out["bsp"].fillna(new)
    return out
