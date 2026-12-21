"""Top level jobs: daily, retrain, predict, tick (spec 11.3, 11.5)."""

from __future__ import annotations

import datetime as dt
import fcntl
import itertools
import os
from pathlib import Path

import numpy as np
import pandas as pd

from racepred.clock import is_daily_due, is_retrain_due, london_date, now_utc
from racepred.config import cfg
from racepred.data import history_complete, history_span_months
from racepred.features.store import build_day_features, build_hist_features, load_hist_features
from racepred.model.evaluate import health_summary
from racepred.model.prep import training_rows
from racepred.model.registry import current_version, load_card, make_version, promote, save_model
from racepred.model.walkforward import choose_and_combine, fit_stage_a, walk_forward
from racepred.pipeline.ingest_cards import ingest_cards
from racepred.pipeline.ingest_results import ingest_results
from racepred.pipeline.settle import settle
from racepred.predict.predict import predict_day
from racepred.sources.rpscrape_runner import ScrapeError, Scraper, get_scraper
from racepred.status import append_run, recorded_run, utcnow
from racepred.storage import Storage


# ----------------------------------------------------------------------------- training
def select_feature_params(storage: Storage) -> dict:
    """Choose decay half life and shrinkage k once, on the first test year (walkforward_first_test_quarter's
    year, 2023), with the conditional logit."""
    best, best_ll = None, np.inf
    year = int(str(cfg("model", "walkforward_first_test_quarter"))[:4])
    for hl, k in itertools.product(
        cfg("features", "decay_half_life_days_options"), cfg("features", "shrinkage_k_options")
    ):
        feats = build_hist_features(storage, years=[], half_life=hl, k=k)
        lls = []
        for code in cfg("model", "codes"):
            data = training_rows(feats, code)
            data = data[data["date"] < pd.Timestamp(f"{year + 1}-01-01")]
            oos = walk_forward(data, code, algos=("clogit",))
            if len(oos):
                oos = oos[oos["date"].dt.year == year]
                lls.append(float(-np.log(np.clip(oos.loc[oos["won"] == 1, "p_clogit"], 1e-12, 1)).mean()))
        if lls and np.mean(lls) < best_ll:
            best, best_ll = {"half_life": hl, "k": k}, float(np.mean(lls))
    params = best or {
        "half_life": cfg("features", "decay_half_life_days_default"),
        "k": cfg("features", "shrinkage_k"),
    }
    params["selected_on"] = year
    params["logloss"] = best_ll if best else None
    storage.write_json("state/feature_params.json", params)
    return params


def feature_params(storage: Storage) -> dict:
    return storage.read_json("state/feature_params.json") or {
        "half_life": cfg("features", "decay_half_life_days_default"),
        "k": cfg("features", "shrinkage_k"),
        "selected_on": None,
    }


def train_models(storage: Storage, full: bool = False, provisional: bool = False) -> dict:
    params = feature_params(storage)
    if full and not provisional and not storage.exists("state/feature_params.json"):
        races_span = history_span_months(storage)
        if races_span >= 12 * 6:
            params = select_feature_params(storage)
    this_year = london_date().year
    years = None if full else [this_year - 1, this_year]
    build_hist_features(storage, years=years, half_life=params["half_life"], k=params["k"])
    feats = load_hist_features(storage)
    results = {}
    for code in cfg("model", "codes"):
        data = training_rows(feats, code)
        if data["race_id"].nunique() < 30:
            results[code] = "skipped: not enough races"
            continue
        oos_key = f"eval/{code}/oos_predictions.parquet"
        first = current_version(storage, code) is None or not storage.exists(oos_key)
        if full or first or provisional:
            oos = walk_forward(data, code, provisional=provisional)
        else:
            new = walk_forward(data, code, only_last=True)
            old = storage.read_parquet(oos_key)
            if len(new):
                old = old[pd.to_datetime(old["fold_start"]) != new["fold_start"].iloc[0]]
            oos = pd.concat([x for x in (old, new) if len(x)], ignore_index=True)
        if oos.empty:
            oos = walk_forward(data, code, provisional=True)
            provisional = True
        algo, lls, alpha, beta, oos_final = choose_and_combine(oos)
        storage.write_parquet(oos_key, oos_final.sort_values(["race_id", "horse_id"]).reset_index(drop=True))
        health = health_summary(oos_final)
        stage_a = fit_stage_a(data, code, algo)
        version = make_version(code, london_date())
        importance = _importance(stage_a)
        card = {
            "version": version,
            "code": code,
            "algo": algo,
            "algo_logloss": lls,
            "alpha": alpha,
            "beta": beta,
            "provisional": bool(provisional),
            **{k: v for k, v in health.items()},
            "health": "amber" if provisional else health["health"],
            "train_start": str(data["date"].min().date()),
            "train_end": str(data["date"].max().date()),
            "train_races": int(data["race_id"].nunique()),
            "history_months": int(round((data["date"].max() - data["date"].min()).days / 30.44)),
            "hyper": stage_a.hyper,
            "feature_params": params,
            "features": stage_a.features,
            "importance": importance,
            "created_utc": utcnow().isoformat(),
        }
        bundle = {
            "stage_a": stage_a,
            "alpha": alpha,
            "beta": beta,
            "version": version,
            "code": code,
            "feature_params": params,
            "provisional": bool(provisional),
        }
        save_model(storage, code, version, bundle, card)
        promoted, msg = promote(storage, code, version, card)
        results[code] = {
            "version": version,
            "algo": algo,
            "health": card["health"],
            "logloss_stage_b": card["logloss_stage_b"],
            "logloss_market": card["logloss_market"],
            "promoted": promoted,
            "message": msg,
        }
    return results


def _importance(stage_a) -> list[dict]:
    est = stage_a.estimator
    if stage_a.algo == "clogit":
        vals = est.theta
    else:
        vals = est.model.booster_.feature_importance(importance_type="gain")
    return sorted(
        ({"feature": f, "value": float(v)} for f, v in zip(stage_a.features, vals, strict=False)),
        key=lambda r: -abs(r["value"]),
    )


def write_heartbeat(storage: Storage) -> None:
    import json

    from racepred.config import ROOT

    hb = {
        "utc": utcnow().isoformat(),
        "models": {c: current_version(storage, c) for c in cfg("model", "codes")},
    }
    path = Path(ROOT, "status", "heartbeat.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(hb, indent=2) + "\n")


# ----------------------------------------------------------------------------- jobs
def run_retrain(
    storage: Storage,
    full: bool = False,
    force: bool = False,
    provisional: bool = False,
    now: dt.datetime | None = None,
) -> dict:
    """Weekly retrain. Until the backfill is done every retrain trains a provisional model on the
    history so far (once provisional_min_months exist), so it improves as history arrives. The first
    retrain after the backfill is done is a full one, which replaces the provisional model."""
    if not (full or force or provisional) and not is_retrain_due(now or now_utc(), storage):
        append_run(storage, "retrain", utcnow(), "skipped", 0, "not due")
        return {"status": "skipped"}
    if not provisional and not history_complete(storage):
        months = history_span_months(storage)
        need = float(cfg("model", "provisional_min_months"))
        if months < need:
            note = f"backfill not done; {months:.1f} months of history, a provisional model needs {need:g}"
            append_run(storage, "retrain", utcnow(), "skipped", 0, note)
            return {"status": "skipped", "message": note}
        provisional, full = True, False
    elif not provisional and any(
        (load_card(storage, c) or {}).get("provisional") for c in cfg("model", "codes")
    ):
        full = True
    with recorded_run(storage, "retrain") as rec:
        if provisional:
            rec.note("provisional: backfill not done")
        res = train_models(storage, full=full, provisional=provisional)
        rec.note(str({c: (r if isinstance(r, str) else r.get("message")) for c, r in res.items()}))
    write_heartbeat(storage)
    return {"status": "ok", "models": res}


def _maybe_provisional(storage: Storage) -> str | None:
    """Interim model: once provisional_min_months of history exist and no model exists, train a provisional one."""
    if any(current_version(storage, c) for c in cfg("model", "codes")):
        return None
    if history_span_months(storage) < float(cfg("model", "provisional_min_months")):
        return None
    train_models(storage, provisional=True)
    return "provisional model trained"


def run_daily(
    storage: Storage,
    force: bool = False,
    date: dt.date | None = None,
    scraper: Scraper | None = None,
    now: dt.datetime | None = None,
) -> dict:
    now = now or now_utc()
    today = london_date(now)
    day = date or today
    job = "daily" if day == today else "daily-date"
    if not force and not is_daily_due(now, storage):
        append_run(storage, job, utcnow(), "skipped", 0, "not due")
        return {"status": "skipped"}
    scraper = scraper or get_scraper()
    if os.environ.get("GITHUB_ACTIONS") and force and not storage.exists("state/probe_f.md.gz"):
        from racepred.sources.probe import probe_f

        probe_f(storage)
    with recorded_run(storage, job) as rec:
        days = (
            [day - dt.timedelta(days=i) for i in (3, 2, 1)]
            if day == today
            else [day - dt.timedelta(days=i) for i in (2, 1, 0)]
        )
        res = ingest_results(storage, days, scraper)
        rec.note(f"results {res['races']} races, failures {res['failures']}")
        settle(storage, days)
        try:
            cards = ingest_cards(storage, day, scraper)
            rec.note(f"cards {cards}")
        except ScrapeError as e:
            rec.status = "failed"
            rec.note(f"cards failed: {e}")
            return {"status": "failed", "message": str(e)}
        note = _maybe_provisional(storage)
        if note:
            rec.note(note)
        build_day_features(
            storage, day, **{k: v for k, v in feature_params(storage).items() if k in ("half_life", "k")}
        )
        preds = predict_day(storage, day, run_kind="morning")
        settle(storage, [day])
        rec.rows = len(preds)
        rec.note(f"predictions {len(preds)}")
    return {"status": "ok", "date": day.isoformat(), "predictions": len(preds), "results": res}


def run_predict_date(storage: Storage, day: dt.date, scraper: Scraper | None = None) -> dict:
    from racepred.predict.predict import check_predictions

    scraper = scraper or get_scraper()
    ingest_cards(storage, day, scraper)
    build_day_features(
        storage, day, **{k: v for k, v in feature_params(storage).items() if k in ("half_life", "k")}
    )
    preds = predict_day(storage, day, run_kind="morning")
    settle(storage, [day])
    out = {
        "date": day.isoformat(),
        "predictions": len(preds),
        "checks": check_predictions(preds) if len(preds) else {},
    }
    for code in cfg("model", "codes"):
        card = load_card(storage, code)
        if card:
            out[f"{code}_version"] = card["version"]
    return out


LOCK = Path(os.environ.get("RACEPRED_TICK_LOCK", str(Path.home() / ".racepred.lock")))


def run_tick(storage: Storage, now: dt.datetime | None = None) -> dict:
    """Mac mode: daily, refresh-prices, retrain, then one 10 minute backfill chunk, each only if due."""
    from racepred.pipeline.backfill import run_backfill_chunk
    from racepred.pipeline.refresh_prices import run_refresh

    now = now or now_utc()
    with open(LOCK, "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"status": "skipped", "message": "another tick is running"}
        out = {}
        for name, fn in (
            ("daily", lambda: run_daily(storage, now=now)),
            ("refresh-prices", lambda: run_refresh(storage, now=now)),
            ("retrain", lambda: run_retrain(storage, now=now)),
            ("backfill-chunk", lambda: run_backfill_chunk(storage, max_minutes=10)),
        ):
            try:
                out[name] = fn().get("status")
            except Exception as e:  # noqa: BLE001
                out[name] = f"failed: {e!r}"[:300]
        return out
