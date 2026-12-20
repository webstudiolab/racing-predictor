"""Canonical column lists and dtypes (spec section 6)."""

from __future__ import annotations

import pandas as pd

RACE_COLS: dict[str, str] = {
    "race_id": "int64",
    "date": "datetime64[ns]",
    "off_time_london": "string",
    "off_utc": "datetime64[ns, UTC]",
    "region": "string",
    "course_id": "Int64",
    "course": "string",
    "race_name": "string",
    "race_type": "string",
    "code": "string",
    "surface": "string",
    "distance_yards": "Int32",
    "distance_f": "float32",
    "going_raw": "string",
    "going_index": "float32",
    "going_group": "string",
    "race_class": "Int8",
    "pattern": "string",
    "is_handicap": "bool",
    "age_band": "string",
    "rating_band": "string",
    "prize_gbp": "float32",
    "field_size": "Int16",
    "winning_time_s": "float32",
}

RUNNER_COLS: dict[str, str] = {
    "race_id": "int64",
    "horse_id": "int64",
    "horse": "string",
    "horse_norm": "string",
    "age": "Int8",
    "sex": "string",
    "draw": "Int16",
    "weight_lbs": "Int16",
    "claim_lbs": "Int8",
    "headgear": "string",
    "headgear_first_time": "bool",
    "or_rating": "Int16",
    "rpr": "Int16",
    "ts": "Int16",
    "jockey_id": "Int64",
    "jockey": "string",
    "trainer_id": "Int64",
    "trainer": "string",
    "owner_id": "Int64",
    "sire_id": "Int64",
    "dam_id": "Int64",
    "damsire_id": "Int64",
    "sire": "string",
    "position": "Int16",
    "status": "string",
    "dead_heat": "bool",
    "beaten_lengths": "float32",
    "sp_decimal": "float32",
    "sp_fav": "bool",
    "bsp": "float32",
    "comment": "string",
    "style_score": "float32",
    "won": "int8",
}

RUNNER_RESULT_FIELDS = [
    "position",
    "status",
    "beaten_lengths",
    "sp_decimal",
    "sp_fav",
    "bsp",
    "rpr",
    "ts",
    "comment",
    "won",
]

CARD_RACE_COLS: dict[str, str] = {
    **{k: v for k, v in RACE_COLS.items() if k not in ("winning_time_s", "field_size")},
    "declared_runners": "Int16",
}
CARD_RUNNER_COLS: dict[str, str] = {
    **{k: v for k, v in RUNNER_COLS.items() if k not in RUNNER_RESULT_FIELDS},
    "non_runner": "bool",
    "morning_price": "float32",
}

PRICE_COLS: dict[str, str] = {
    "race_id": "int64",
    "horse_id": "int64",
    "captured_utc": "datetime64[ns, UTC]",
    "source": "string",
    "price_decimal": "float32",
    "non_runner": "bool",
}


def conform(df: pd.DataFrame, cols: dict[str, str]) -> pd.DataFrame:
    """Return df with exactly `cols`, in order, cast to the given dtypes (missing columns are null)."""
    out = pd.DataFrame(index=df.index)
    for c, t in cols.items():
        s = df[c] if c in df.columns else pd.Series([None] * len(df), index=df.index, dtype="object")
        if t == "bool":
            s = s.astype("boolean").fillna(False).astype(bool)
        elif t.startswith("datetime64[ns, UTC]"):
            s = pd.to_datetime(s, utc=True)
        elif t.startswith("datetime64"):
            s = pd.to_datetime(s).astype("datetime64[ns]")
        elif t in ("Int8", "Int16", "Int32", "Int64"):
            s = pd.to_numeric(s, errors="coerce").round().astype(t)
        elif t in ("int8", "int64"):
            s = pd.to_numeric(s, errors="coerce").fillna(0).astype(t)
        elif t.startswith("float"):
            s = pd.to_numeric(s, errors="coerce").astype(t)
        elif t == "string":
            s = s.astype("string")
        out[c] = s
    return out.reset_index(drop=True)
