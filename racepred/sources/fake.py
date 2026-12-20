"""Synthetic scraper producing output in exactly the rpscrape-community formats.

Used by the test suite and, with RACEPRED_SOURCE=fake, by an offline acceptance run when the live
scraper cannot be used. Output for a date is deterministic. Horses have a latent ability, jockeys and
trainers a small skill effect, and SP is a noisy, overround-inflated view of the true chance, so models
have real signal to find.
"""

from __future__ import annotations

import datetime as dt
import gzip
import io
import json
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache

import numpy as np

from racepred.sources.rpscrape_parse import RESULTS_HEADER

GB_COURSES = [
    (1, "Ascot", "Turf"),
    (2, "Kempton (AW)", "AW"),
    (3, "Newmarket", "Turf"),
    (4, "Lingfield (AW)", "AW"),
    (5, "Cheltenham", "Turf"),
    (6, "Wolverhampton (AW)", "AW"),
    (7, "Haydock", "Turf"),
    (8, "Sandown", "Turf"),
    (9, "York", "Turf"),
    (10, "Chelmsford City (AW)", "AW"),
]
IRE_COURSES = [(101, "Leopardstown", "Turf"), (102, "Dundalk (AW)", "AW"), (103, "Punchestown", "Turf")]
TURF_GOING = [
    "Firm",
    "Good To Firm",
    "Good",
    "Good To Soft",
    "Soft",
    "Heavy",
    "Good (Good To Soft in places)",
]
AW_GOING = ["Standard", "Standard To Slow", "Standard To Fast"]
COMMENTS = {
    1: ["made all", "led until headed final furlong", "soon led - kept on"],
    2: ["prominent - kept on", "tracked leaders - ridden 2f out", "chased leader - no extra"],
    3: ["midfield - kept on", "in touch - one pace", "mid-division - stayed on"],
    4: ["held up - stayed on", "towards rear - never involved", "in rear - late headway"],
    5: ["dwelt - always behind", "slowly away - no impression", "missed break - always in rear"],
}


@dataclass
class World:
    horses: dict[str, np.ndarray]
    n_jockeys: int
    n_trainers: int


@lru_cache(maxsize=1)
def world(n_horses: int = 2400, seed: int = 7) -> World:
    rng = np.random.default_rng(seed)
    code = np.where(rng.random(n_horses) < 0.55, 0, 1)  # 0 flat, 1 jumps
    return World(
        horses={
            "id": np.arange(n_horses) + 500000,
            "code": code,
            "ability": rng.normal(0, 1, n_horses),
            "style": rng.integers(1, 6, n_horses),
            "birth_year": np.where(
                code == 0, rng.integers(2016, 2024, n_horses), rng.integers(2012, 2021, n_horses)
            ),
            "sex": rng.choice(np.array(["g", "f", "c", "m", "h"]), n_horses),
            "sire": rng.integers(0, 60, n_horses) + 900000,
            "trainer": rng.integers(0, 120, n_horses),
            "region": np.where(rng.random(n_horses) < 0.8, 0, 1),  # 0 GB, 1 IRE
        },
        n_jockeys=150,
        n_trainers=120,
    )


JOCKEY_SKILL = np.random.default_rng(11).normal(0, 0.25, 150)
TRAINER_SKILL = np.random.default_rng(13).normal(0, 0.25, 120)


def _frac(dec: float) -> str:
    ladder = [
        (1, 5),
        (2, 7),
        (1, 3),
        (2, 5),
        (1, 2),
        (4, 7),
        (4, 6),
        (8, 11),
        (5, 6),
        (10, 11),
        (1, 1),
        (11, 10),
        (6, 5),
        (5, 4),
        (11, 8),
        (6, 4),
        (13, 8),
        (7, 4),
        (15, 8),
        (2, 1),
        (9, 4),
        (5, 2),
        (11, 4),
        (3, 1),
        (10, 3),
        (7, 2),
        (4, 1),
        (9, 2),
        (5, 1),
        (11, 2),
        (6, 1),
        (13, 2),
        (7, 1),
        (15, 2),
        (8, 1),
        (9, 1),
        (10, 1),
        (11, 1),
        (12, 1),
        (14, 1),
        (16, 1),
        (20, 1),
        (25, 1),
        (33, 1),
        (40, 1),
        (50, 1),
        (66, 1),
        (100, 1),
    ]
    best = min(ladder, key=lambda f: abs(1 + f[0] / f[1] - dec))
    return "Evs" if best == (1, 1) else f"{best[0]}/{best[1]}"


def _races_for(date: dt.date, region: str) -> list[dict]:
    if (date.month, date.day) in ((12, 24), (12, 25)):
        return []
    w = world()
    rng = np.random.default_rng(date.toordinal() * 10 + (0 if region == "gb" else 1))
    courses = GB_COURSES if region == "gb" else IRE_COURSES
    n_meet = int(rng.integers(3, 6)) if region == "gb" else int(rng.integers(1, 3))
    meet_idx = rng.choice(len(courses), size=min(n_meet, len(courses)), replace=False)
    region_code = 0 if region == "gb" else 1
    out = []
    used: set[int] = set()
    for mi, ci in enumerate(sorted(meet_idx)):
        course_id, course, surface = courses[ci]
        code = 0 if surface == "AW" else int(rng.random() < 0.5)
        going = str(rng.choice(AW_GOING if surface == "AW" else TURF_GOING))
        start = 12 * 60 + 15 * mi + (360 if surface == "AW" and rng.random() < 0.5 else 0)
        for ri in range(int(rng.integers(6, 8))):
            pool = np.where((w.horses["code"] == code) & (w.horses["region"] == region_code))[0]
            pool = np.array([p for p in pool if p not in used])
            size = int(min(rng.integers(5, 15), len(pool)))
            if size < 2:
                continue
            idx = rng.choice(pool, size=size, replace=False)
            used.update(idx.tolist())
            if code == 0:
                rtype = "Flat"
                furlongs = float(rng.choice([5, 6, 7, 8, 10, 12, 14]))
            else:
                rtype = str(rng.choice(["Hurdle", "Chase", "NH Flat"], p=[0.5, 0.4, 0.1]))
                furlongs = float(rng.choice([16, 17, 20, 21, 24, 25]))
            mins = start + ri * 35
            off = f"{mins // 60}:{mins % 60:02d}"
            out.append(
                {
                    "race_id": date.toordinal() * 100 + (0 if region == "gb" else 60) + len(out),
                    "course_id": course_id,
                    "course": course,
                    "surface": surface,
                    "going": going,
                    "rtype": rtype,
                    "furlongs": furlongs,
                    "off": off,
                    "class": int(rng.integers(1, 8)) if region == "gb" else None,
                    "handicap": bool(rng.random() < 0.55),
                    "horses": idx,
                    "rng_seed": int(rng.integers(0, 2**31)),
                }
            )
    return out


def _dist_text(furlongs: float) -> str:
    m, f = divmod(int(furlongs), 8)
    return (f"{m}m" if m else "") + (f"{f}f" if f else "")


def _simulate(race: dict, date: dt.date) -> list[dict]:
    w = world()
    rng = np.random.default_rng(race["rng_seed"])
    idx = race["horses"]
    n = len(idx)
    jockeys = rng.integers(0, w.n_jockeys, n)
    trainers = w.horses["trainer"][idx]
    strength = w.horses["ability"][idx] + JOCKEY_SKILL[jockeys] + TRAINER_SKILL[trainers]
    true_p = np.exp(strength * 1.1)
    true_p /= true_p.sum()
    market = np.exp(np.log(true_p) + rng.normal(0, 0.35, n))
    market /= market.sum()
    sp = np.clip(1 / (market * 1.18), 1.1, 150)
    order = np.argsort(-(strength * 1.1 + rng.gumbel(size=n)))
    pos = np.empty(n, dtype=int)
    pos[order] = np.arange(1, n + 1)
    finished = rng.random(n) > (0.08 if race["rtype"] in ("Hurdle", "Chase") else 0.01)
    gaps = np.round(rng.exponential(1.6, n), 1)
    ovr = np.cumsum(np.sort(gaps))[np.argsort(np.argsort(pos))] - np.sort(gaps)[0]
    rows = []
    for k, h in enumerate(idx):
        ability = w.horses["ability"][h]
        style = int(w.horses["style"][h])
        age = date.year - int(w.horses["birth_year"][h])
        or_rating = int(np.clip(70 + 15 * ability + rng.normal(0, 4), 40, 140))
        rpr = int(np.clip(or_rating + (8 - 2 * pos[k]) + rng.normal(0, 6), 20, 150))
        comment = str(rng.choice(COMMENTS[style]))
        status = (
            str(pos[k])
            if finished[k]
            else str(rng.choice(["PU", "F", "UR"]) if race["rtype"] != "Flat" else "PU")
        )
        rows.append(
            {
                "num": k + 1,
                "pos": status,
                "draw": int(rng.integers(1, n + 1)) if race["rtype"] == "Flat" else "",
                "ovr_btn": f"{max(ovr[k], 0):.2f}" if finished[k] else "-",
                "btn": f"{gaps[k]:.2f}" if finished[k] else "-",
                "horse_id": int(w.horses["id"][h]),
                "horse": f"Horse {int(w.horses['id'][h])} ({'GB' if w.horses['region'][h] == 0 else 'IRE'})",
                "age": age,
                "sex": w.horses["sex"][h].upper(),
                "lbs": int(rng.integers(118, 140))
                if race["rtype"] == "Flat"
                else int(rng.integers(140, 168)),
                "hg": str(rng.choice(["", "", "", "p", "b", "t", "v1"])),
                "sp": _frac(float(sp[k])) + ("F" if k == int(np.argmin(sp)) else ""),
                "dec": f"{1 + (1.0 if _frac(float(sp[k])) == 'Evs' else float(Fraction(_frac(float(sp[k]))))):.2f}",
                "jockey_id": int(jockeys[k]) + 700000,
                "jockey": f"Jockey {int(jockeys[k])}",
                "trainer_id": int(trainers[k]) + 800000,
                "trainer": f"Trainer {int(trainers[k])}",
                "or": or_rating if race["handicap"] else "",
                "rpr": rpr if finished[k] else "",
                "ts": max(rpr - int(rng.integers(0, 15)), 1) if finished[k] else "",
                "sire_id": int(w.horses["sire"][h]),
                "sire": f"Sire {int(w.horses['sire'][h])}",
                "dam_id": int(w.horses["id"][h]) + 1000000,
                "dam": "Dam",
                "damsire_id": int(w.horses["sire"][h]) + 50,
                "damsire": "Damsire",
                "owner_id": int(rng.integers(0, 400)) + 600000,
                "owner": "Owner",
                "comment": comment,
                "secs": f"{60 + race['furlongs'] * 12.5 + max(ovr[k], 0) * 0.2:.2f}" if finished[k] else "-",
                "_true_p": float(true_p[k]),
            }
        )
    return rows


def _race_fields(race: dict, date: dt.date, region: str) -> dict:
    return {
        "date": date.isoformat(),
        "region": "GB" if region == "gb" else "IRE",
        "course_id": race["course_id"],
        "course": race["course"],
        "course_detail": "",
        "race_id": race["race_id"],
        "off": race["off"],
        "race_name": ("Handicap " if race["handicap"] else "Maiden Stakes ") + race["rtype"],
        "type": race["rtype"],
        "class": f"Class {race['class']}" if race["class"] else "",
        "pattern": "",
        "rating_band": "0-85" if race["handicap"] else "",
        "age_band": "3yo+",
        "sex_rest": "",
        "dist": _dist_text(race["furlongs"]),
        "dist_f": f"{race['furlongs']}f",
        "dist_m": str(int(race["furlongs"] * 201.168)),
        "dist_y": str(int(race["furlongs"] * 220)),
        "going": race["going"],
        "surface": race["surface"],
        "ran": len(race["horses"]),
    }


class FakeScraper:
    name = "fake"
    last_requests: int | None = None

    def results_csv(self, date: dt.date, region: str) -> bytes:
        buf = io.StringIO()
        buf.write(",".join(RESULTS_HEADER) + "\n")
        for race in _races_for(date, region):
            rf = _race_fields(race, date, region)
            winner_prize = int(5000 * (8 - (race["class"] or 4)))
            for row in _simulate(race, date):
                row = {**rf, **row, "prize": winner_prize if row["pos"] == "1" else ""}
                row.setdefault("wgt", f"{row['lbs'] // 14}-{row['lbs'] % 14}")
                row.setdefault("time", "")
                row.setdefault("silk_url", "")
                buf.write(",".join(str(row.get(c, "")) for c in RESULTS_HEADER) + "\n")
        return gzip.compress(buf.getvalue().encode("utf-8"), mtime=0)

    def racecards_due_json(self, date: dt.date, race_ids: list[int]) -> bytes:
        """The fake card for the given races only; counts requests as the real one would."""
        import json

        full = json.loads(self._cards_json(date))
        wanted = {int(r) for r in race_ids}
        out: dict = {}
        for region, courses in full.items():
            for course, offs in courses.items():
                for off, card in offs.items():
                    if int(card["race_id"]) in wanted:
                        out.setdefault(region, {}).setdefault(course, {})[off] = card
        n = sum(len(o) for c in out.values() for o in c.values())
        self.last_requests = 1 + n
        return json.dumps(out).encode("utf-8")

    def racecards_json(self, date: dt.date, regions: list[str] | None = None) -> bytes:
        """The fake card, for the given countries only; counts requests as the real one would."""
        import json

        full = json.loads(self._cards_json(date))
        if regions is not None:
            keep = {r.upper() for r in regions}
            full = {k: v for k, v in full.items() if k.upper() in keep}
        self.last_requests = 1 + sum(len(o) for c in full.values() for o in c.values())
        return json.dumps(full).encode("utf-8")

    def _cards_json(self, date: dt.date) -> bytes:
        out: dict = {}
        for region in ("gb", "ire"):
            for race in _races_for(date, region):
                rf = _race_fields(race, date, region)
                runners = []
                for row in _simulate(race, date):
                    hg = row["hg"]
                    runners.append(
                        {
                            "name": row["horse"],
                            "horse_id": row["horse_id"],
                            "number": row["num"],
                            "draw": row["draw"] or None,
                            "age": row["age"],
                            "sex_code": row["sex"],
                            "lbs": row["lbs"],
                            "headgear": hg.rstrip("1") or None,
                            "headgear_first": hg.endswith("1"),
                            "ofr": row["or"] or None,
                            "jockey": row["jockey"],
                            "jockey_id": row["jockey_id"],
                            "jockey_allowance": 0,
                            "trainer": row["trainer"],
                            "trainer_id": row["trainer_id"],
                            "owner_id": row["owner_id"],
                            "sire": row["sire"],
                            "sire_id": row["sire_id"],
                            "dam_id": row["dam_id"],
                            "damsire_id": row["damsire_id"],
                            "non_runner": False,
                            "forecasted_odds": float(row["dec"]),
                        }
                    )
                card = {
                    "race_id": race["race_id"],
                    "date": rf["date"],
                    "off_time": rf["off"],
                    "course_id": race["course_id"],
                    "course": race["course"],
                    "region": rf["region"],
                    "race_name": rf["race_name"],
                    "race_type": race["rtype"],
                    "distance_f": race["furlongs"],
                    "distance_y": int(race["furlongs"] * 220),
                    "distance": rf["dist"],
                    "pattern": None,
                    "race_class": race["class"],
                    "age_band": "3yo+",
                    "rating_band": rf["rating_band"] or None,
                    "prizes": [{"1": int(5000 * (8 - (race["class"] or 4)))}],
                    "field_size": len(runners),
                    "handicap": race["handicap"],
                    "going": race["going"],
                    "surface": race["surface"],
                    "runners": runners,
                }
                out.setdefault(rf["region"], {}).setdefault(race["course"], {})[rf["off"]] = card
        return json.dumps(out).encode("utf-8")
