# Racing Predictor: full technical specification

Version 1.0, 20 December 2026. Owner: Daniel Stone, Web Studio Lab.

This document is written for an AI coding agent. It holds every decision needed to build the system. **Do not ask the owner any questions.** Where something can only be settled by running code (for example which columns a scraper returns), this document gives a probe to run and a rule for what to do with each result. Record every such outcome in `DECISIONS.md` at the repository root.

## 1. Purpose

A personal system that:

1. Builds a database of UK and Irish horse racing results from 1 January 2021 to today.
2. Adds each day's results and racecards automatically, with no manual steps.
3. Calculates, for every runner in every GB race each day, the probability that it wins.
4. Compares that probability with the current betting price and flags runners where the model's chance is clearly higher than the price implies ("value").
5. Records every value flag as a paper bet and tracks profit and loss.
6. Shows all of this on a private web dashboard.

Success is measured by **log loss against the market** and **paper trade profit**, not by how many winners the model picks.

## 2. Fixed decisions

| Area | Decision |
|---|---|
| Language | Python 3.12 |
| Package name | `racepred` (repository name `racing-predictor`) |
| Code hosting | GitHub, **public** repository. Standard runners are free and unlimited on public repositories. A private repository only gets 2,000 included minutes a month, which the 15 minute price refresh would exhaust. No data, models or secrets are ever committed. |
| Data storage | Cloudflare R2 bucket `racepred` (S3 compatible, private). Free tier is 10 GB storage, 1 million Class A and 10 million Class B operations a month, no egress fees. |
| File format | Parquet (pyarrow), queried with DuckDB and pandas |
| Scheduler | GitHub Actions cron (primary). macOS launchd on the owner's Mac (fallback, section 11) |
| Dashboard | Streamlit, deployed on Streamlit Community Cloud as the account's one private app, viewer limited to the owner's email |
| Main data source | rpscrape (github.com/joenano/rpscrape), which scrapes Racing Post results and racecards |
| Optional sources | The Racing API free endpoints (fallback for today's cards and results). Betfair SP daily CSV files at promo.betfair.com (BSP enrichment) |
| Regions collected | GB and IRE |
| Regions predicted | GB only |
| History start | 2021-01-01. 2021 is used only to warm up rolling features. Training starts 2022-01-01. (Cut from 2015 after Racing Post blocked bulk scraping; see DECISIONS.md.) |
| Models | Two separate model sets: `flat` (Flat turf and all weather) and `jumps` (Hurdle, Chase, NH Flat) |
| Daily run | 08:00 Europe/London |
| Price refresh | **Off for now** (`price_refresh_enabled: false`): Racing Post's forecast prices barely move, so refreshing them only costs requests. When on: every 15 minutes during racing hours (started by a Cloudflare Worker, 11.6), refreshing races that start within the next 35 minutes. Each refresh asks Racing Post only for those races: one meetings request plus one racecard page per due race |
| Retrain | Weekly, Sunday night |
| Staking display | Level stakes (1 point) and quarter Kelly on a notional £1,000 bank, capped at 2% of bank per bet. Paper only. |
| Timezone handling | All timestamps stored in UTC. All scheduling logic uses Europe/London via `zoneinfo`. |
| Spelling in UI text | UK English |

## 3. Rules for the agent

1. Never ask the owner a question. Follow this document. Where it is silent, choose the simplest option consistent with it and write the choice in `DECISIONS.md` with one line of reasoning.
2. Never commit data, model files, `.env` files or credentials. `.gitignore` must exclude `data/`, `models/`, `.env`, `*.parquet`, `*.pkl`, `rpscrape/`.
3. Every job must be idempotent. Running it twice for the same date produces the same stored result. All writes are upserts on the keys given in section 6.
4. No feature may use information from the race day or later (section 8.1). Tests enforce this.
5. Credentials are only read from environment variables. If R2 credentials are absent, use the local storage backend (`STORAGE_BACKEND=local`, root `./data`). The whole build and test suite must pass in local mode with no credentials.
6. Use a polite scraping rate. Never run more than one scraper process at a time against Racing Post.
7. Keep code typed (type hints), formatted with `ruff format`, linted with `ruff check`. Tests with `pytest`.

## 4. Repository layout

```
racing-predictor/
  pyproject.toml
  requirements.txt
  README.md
  SETUP.md                  # owner's one-off setup steps (section 14)
  DECISIONS.md              # probe outcomes and choices made during build
  config.yaml               # all tunable values (section 5)
  .gitignore
  .streamlit/config.toml    # theme (section 10.1)
  app/
    Home.py                 # Streamlit entry point: Today page
    pages/
      1_Race.py
      2_Value_and_paper_bets.py
      3_Horses_jockeys_trainers.py
      4_Factor_explorer.py
      5_Model_health.py
      6_Data_status.py
    ui.py                   # shared styling and helpers
  racepred/
    __init__.py
    cli.py                  # Typer CLI, section 12
    config.py
    clock.py                # Europe/London helpers, racing hours, gates
    storage/
      base.py               # Storage interface
      local.py
      r2.py
    sources/
      rpscrape_runner.py    # clones, pins and runs rpscrape
      rpscrape_parse.py     # maps rpscrape output to canonical schema
      racingapi.py          # optional fallback
      betfair_sp.py         # optional BSP enrichment
      prices.py             # PriceProvider interface and providers
    parse/
      odds.py
      distance.py
      weight.py
      going.py
      lengths.py
      comments.py           # running style from in running comments
      names.py              # name normalisation for matching
    pipeline/
      ingest_results.py
      ingest_cards.py
      backfill.py
      refresh_prices.py
      settle.py
    features/
      build.py              # orchestrates all feature groups
      horse.py
      opposition.py
      people.py             # jockey and trainer
      context.py            # race context, draw bias, pace
      pedigree.py
      within_race.py        # z scores and ranks inside each race
    model/
      clogit.py             # conditional logit
      gbm.py                # LightGBM ranker plus softmax calibration
      stage_b.py            # combination with market
      walkforward.py
      evaluate.py
      registry.py           # save, load, current pointer, model card
    predict/
      predict.py
      value.py              # EV, flags, Kelly
    status.py               # runs log and health checks
  tests/
    fixtures/               # small hand made sample files
    test_parse_*.py
    test_features_leakage.py
    test_clogit.py
    test_value.py
    test_storage.py
    test_clock.py
    test_pipeline_local.py
  .github/workflows/
    daily.yml
    prices.yml
    backfill.yml
    retrain.yml
    ci.yml
  mac/
    uk.co.webstudiolab.racepred.tick.plist
    install_mac_mode.sh
```

## 5. Configuration (`config.yaml`)

All tunable numbers live here. Code reads them through `racepred/config.py`. Values:

```yaml
history_start: "2021-01-01"   # 2021 only warms up rolling features
train_start: "2022-01-01"
regions_collect: ["gb", "ire"]
regions_predict: ["gb"]
timezone: "Europe/London"

price_refresh_enabled: false   # live price refresh off; refresh-prices records a skipped run and exits

schedule:
  daily_hour_london: 8
  racing_window_london: ["10:00", "22:30"]
  refresh_lookahead_minutes: 35
  refresh_min_gap_minutes: 10
  retrain_weekday: 6          # Sunday, Monday is 0

backfill:
  order: "newest_first"       # newest month first, days in date order within a month
  days_per_run: 2             # at most 2 racing dates (GB and IRE) per run
  min_hours_between_runs: 2   # matches the backfill.yml schedule; also limits Mac mode's 15 minute tick
  gap_tolerance_minutes: 10   # a run up to 10 minutes early still counts as 2 hours on (runner start-up varies)
  block_pause_hours: 24       # after any block (HTTP 406 or other), all backfill waits this long
  max_runtime_minutes: 30

scrape:
  rpscrape_repo: "https://github.com/joenano/rpscrape.git"
  rpscrape_commit: ""         # filled in by the agent at build time with the commit tested
  consecutive_failures_for_block: 3

features:
  horse_max_runs: 10
  horse_max_days: 540
  decay_half_life_days_options: [90, 180, 365]
  decay_half_life_days_default: 180
  people_windows_days: [14, 30, 90, 365]
  shrinkage_k: 20
  shrinkage_k_options: [10, 20, 50]
  beaten_lengths_cap: 30
  lbs_behind_cap: 30
  collateral_window_lengths: 5
  collateral_last_races: 3
  long_break_days: 60

model:
  codes: ["flat", "jumps"]
  clogit_l2_options: [0.1, 1.0, 10.0]
  gbm:
    n_estimators: 600
    learning_rate: 0.03
    num_leaves: 31
    min_data_in_leaf: 200
    feature_fraction: 0.8
    bagging_fraction: 0.8
    bagging_freq: 1
  walkforward_first_test_quarter: "2023Q1"   # first year after one year of training data
  health_window_months: 12
  provisional_min_months: 6   # history needed before the first (provisional) model; provisional until the backfill is done

value:
  min_ev: 0.05
  min_price: 1.5
  max_price: 41.0
  min_model_prob: 0.02
  min_field_size: 3
  bank: 1000
  kelly_fraction: 0.25
  max_stake_fraction: 0.02

storage:
  bucket: "racepred"
  size_warning_gb: 8
```

## 6. Data model

All tables are Parquet. Column types are given as pandas or pyarrow types. Keys are the upsert keys.

### 6.1 Storage layout (keys inside the bucket or under `./data`)

```
raw/results/YYYY/MM/YYYY-MM-DD_{region}.csv.gz       # untouched rpscrape output
raw/racecards/YYYY-MM-DD.json.gz                    # untouched rpscrape racecards output
raw/prices/YYYY-MM-DD/HHMMSS_{source}.json.gz
clean/races/year=YYYY/month=MM/data.parquet
clean/runners/year=YYYY/month=MM/data.parquet
cards/date=YYYY-MM-DD/races.parquet
cards/date=YYYY-MM-DD/runners.parquet
prices/date=YYYY-MM-DD/snap_HHMMSS.parquet
features/hist/year=YYYY/data.parquet                 # features for every historic runner
features/day/date=YYYY-MM-DD/data.parquet            # features for today's runners
models/{code}/{version}/model.pkl
models/{code}/{version}/model_card.json
models/{code}/current.json                           # {"version": "..."}
predictions/date=YYYY-MM-DD/pred_HHMMSS.parquet
predictions/date=YYYY-MM-DD/latest.parquet
eval/{code}/oos_predictions.parquet                  # walk forward out of sample predictions
paper/bets.parquet
state/backfill.json
state/sources.json
state/runs.parquet
```

### 6.2 `races` (key: `race_id`)

| Column | Type | Notes |
|---|---|---|
| race_id | int64 | Racing Post race id |
| date | date | Local race date |
| off_time_london | string `HH:MM` | |
| off_utc | timestamp[UTC] | |
| region | string | `GB` or `IRE` |
| course_id | int64 | |
| course | string | |
| race_name | string | |
| race_type | string | One of `Flat`, `Hurdle`, `Chase`, `NH Flat` |
| code | string | `flat` if race_type is Flat, else `jumps` |
| surface | string | `Turf` or `AW` |
| distance_yards | int32 | Parsed, section 7 |
| distance_f | float32 | distance_yards / 220 |
| going_raw | string | |
| going_index | float32 | Section 7.4 |
| going_group | string | `firm_good`, `soft_heavy`, `aw` |
| race_class | int8 | 1 to 7, null if not given (Ireland) |
| pattern | string | Group, Grade or Listed text, nullable |
| is_handicap | bool | True if race name or rating band indicates a handicap |
| age_band | string | |
| rating_band | string | |
| prize_gbp | float32 | Winner's prize, converted from EUR at 0.85 if the scraped value is in euro. Log the rate in DECISIONS.md. |
| field_size | int16 | Runners that started |
| winning_time_s | float32 | nullable |

### 6.3 `runners` (key: `race_id`, `horse_id`)

| Column | Type | Notes |
|---|---|---|
| race_id | int64 | |
| horse_id | int64 | |
| horse | string | |
| horse_norm | string | Normalised name, section 7.7 |
| age | int8 | |
| sex | string | `c`, `f`, `g`, `h`, `m`, `r` |
| draw | int16 | nullable |
| weight_lbs | int16 | Parsed from `st-lb` |
| claim_lbs | int8 | Jockey allowance, 0 if none |
| headgear | string | nullable |
| headgear_first_time | bool | |
| or_rating | int16 | Official rating carried in this race, nullable |
| rpr | int16 | Post race Racing Post Rating, nullable |
| ts | int16 | Post race Topspeed, nullable |
| jockey_id | int64 | |
| jockey | string | |
| trainer_id | int64 | |
| trainer | string | |
| owner_id | int64 | nullable |
| sire_id, dam_id, damsire_id | int64 | nullable |
| sire | string | nullable |
| position | int16 | Finishing position, null if not finished |
| status | string | `finished`, `PU`, `F`, `UR`, `BD`, `RO`, `SU`, `RR`, `DSQ`, `other` |
| dead_heat | bool | |
| beaten_lengths | float32 | Total lengths behind winner, 0 for winner, capped by config |
| sp_decimal | float32 | Industry SP as decimal |
| sp_fav | bool | |
| bsp | float32 | nullable |
| comment | string | In running comment |
| style_score | float32 | Section 7.6, nullable |
| won | int8 | 1 if position == 1 (dead heat winners also 1) |

### 6.4 `cards` (today's declarations)

`cards/.../races.parquet` has the same columns as `races` except result fields (`winning_time_s`, final `field_size` replaced by `declared_runners`).

`cards/.../runners.parquet` has the same columns as `runners` except result fields (`position`, `status`, `beaten_lengths`, `sp_decimal`, `sp_fav`, `bsp`, `rpr`, `ts`, `comment`, `won`), plus `non_runner` bool and `morning_price` float32 nullable.

### 6.5 `prices` (key: `race_id`, `horse_id`, `captured_utc`, `source`)

| Column | Type |
|---|---|
| race_id | int64 |
| horse_id | int64 |
| captured_utc | timestamp[UTC] |
| source | string (`rpscrape_card`, `racingapi`, `betfair_exchange`) |
| price_decimal | float32 (best available back price) |
| non_runner | bool |

### 6.6 `predictions` (key: `race_id`, `horse_id`, `created_utc`)

| Column | Type | Notes |
|---|---|---|
| race_id, horse_id | int64 | |
| created_utc | timestamp[UTC] | |
| run_kind | string | `morning` or `refresh` |
| code | string | |
| model_version | string | |
| p_model | float32 | Stage A probability |
| p_market | float32 | Market probability with overround removed |
| p_final | float32 | Stage B probability |
| fair_odds | float32 | 1 / p_final |
| price | float32 | Price used |
| price_source | string | |
| price_captured_utc | timestamp[UTC] | |
| overround | float32 | Sum of 1/price across the race |
| ev | float32 | p_final × price − 1 |
| value_flag | bool | Section 9.5 |
| stake_level | float32 | 1.0 if flagged else 0 |
| stake_kelly | float32 | Section 9.6 |
| health | string | `green` or `amber`, copied from the model card |

`latest.parquet` for a date holds, per runner, the most recent prediction.

### 6.7 `paper_bets` (key: `race_id`, `horse_id`)

One row per runner whose **final** prediction before the off (the last prediction with `created_utc` earlier than `off_utc`) has `value_flag` true.

| Column | Type |
|---|---|
| race_id, horse_id, date, course, off_time_london, horse | |
| p_final, price, ev, stake_level, stake_kelly | float32 |
| price_source | string: where `price` came from (`rpscrape_card` = Racing Post forecast, `results_sp`, `racingapi`, ...) |
| result | string: `pending`, `won`, `lost`, `void` (non runner) |
| sp_decimal, bsp | float32 |
| pnl_level_price, pnl_kelly_price | float32: settled at the captured price |
| pnl_level_sp, pnl_level_bsp | float32: settled at SP and BSP for comparison |
| settled_utc | timestamp[UTC] |

### 6.8 `state` files

`state/backfill.json`: `{"next_month": "YYYY-MM", "start_month": "YYYY-MM", "resume_day": "YYYY-MM-DD" or null, "done": false, "completed_months": [...], "failures": {}, "last_run_utc": ..., "paused_until_utc": ..., "paused_at_utc": ..., "pause_reason": "...", "blocked_day": "YYYY-MM-DD"}`. The pause fields are written only by a block (11.5).

`state/sources.json`: per source, `last_ok_utc`, `consecutive_failures`, `blocked` (bool), `last_error`.

`state/runs.parquet`: `job`, `started_utc`, `finished_utc`, `status` (`ok`, `skipped`, `failed`), `rows_written`, `message`. Append only.

## 7. Parsing rules

Each parser lives in `racepred/parse/` with unit tests covering every case listed here.

### 7.1 Odds (`odds.py`)
- Fractional `a/b` gives `1 + a/b`. Examples: `11/4` gives 3.75, `1/2` gives 1.5.
- `evs`, `evens`, `EVS`, `Evens` give 2.0.
- Trailing markers such as `F`, `J`, `JF`, `CF` (favourite marks) are stripped and set `sp_fav`.
- Decimal strings are parsed directly.
- Anything else gives null.

### 7.2 Distance (`distance.py`)
- Pattern of miles `m`, furlongs `f`, yards `y`. One mile is 1,760 yards, one furlong is 220 yards.
- `½f` means 110 yards. Examples: `1m2f110y` gives 2,310; `2m½f` gives 3,630; `5f` gives 1,100.
- If rpscrape gives a numeric yards or furlongs column, use it and skip parsing.

### 7.3 Weight (`weight.py`)
- `st-lb` format: `9-7` gives 9 × 14 + 7 = 133 lb.

### 7.4 Going (`going.py`)
Normalise case and whitespace, map to `going_index`:

| Going | Index |
|---|---|
| Hard | 1 |
| Firm | 2 |
| Good To Firm | 3 |
| Good | 4 |
| Good To Yielding | 4.5 |
| Good To Soft, Yielding | 5 |
| Yielding To Soft | 5.5 |
| Soft | 6 |
| Soft To Heavy | 7 |
| Heavy | 8 |

All weather (surface `AW`): Fast 1, Standard To Fast 2, Standard 3, Standard To Slow 4, Slow 5. `going_group` is `aw` for all weather, `firm_good` for index 4.5 or below, `soft_heavy` above 4.5. A going with "(…in places)" uses the main description before the bracket. Unknown values give null and are logged once per value to DECISIONS.md.

### 7.5 Beaten distances (`lengths.py`)
If rpscrape provides a numeric cumulative beaten distance column, use it. Otherwise parse and sum per runner: `nse` 0.05, `shd` 0.1, `hd` 0.2, `snk` 0.25, `nk` 0.3, `dht` 0, `dist` equals the cap, fractions `½` 0.5, `¼` 0.25, `¾` 0.75, combined forms such as `1½` 1.5. Cap at `beaten_lengths_cap`.

**Pounds per length** for converting to lbs behind the winner. This is a starting table, tuned later only if a backtest shows a better one:

| Code | Distance | lb per length |
|---|---|---|
| flat | up to 6f | 3.0 |
| flat | over 6f to 8f | 2.5 |
| flat | over 8f to 10f | 2.0 |
| flat | over 10f to 12f | 1.75 |
| flat | over 12f | 1.5 |
| jumps | up to 20f | 1.5 |
| jumps | over 20f | 1.25 |

### 7.6 Running style (`comments.py`)
Search the lower cased comment for the first matching phrase, in this order:

| Score | Phrases |
|---|---|
| 1 | `made all`, `made most`, `led`, `set pace`, `soon led` |
| 2 | `prominent`, `tracked leader`, `tracked leaders`, `chased leader`, `pressed leader`, `with leader` |
| 3 | `midfield`, `mid-division`, `in touch`, `tracked` |
| 4 | `held up`, `towards rear`, `in rear`, `behind` |
| 5 | `slowly away`, `dwelt`, `missed break`, `last` at the start of the comment |

No match gives null.

### 7.7 Names (`names.py`)
Lower case, strip country suffix in brackets such as `(IRE)` or `(GB)`, remove apostrophes and punctuation, collapse spaces. Used only when IDs are missing (Betfair files, Racing API fallback).

## 8. Features

### 8.1 Leakage rule
For a race on date D, every feature uses only rows with `date < D`. Rolling people statistics use data up to and including D minus 1 day. Annual snapshot features (draw bias, sire statistics) for a race in year Y use only races before 1 January Y. Today's card fields (weight, draw, OR, jockey, headgear) are allowed because they are known before the race.

`tests/test_features_leakage.py` must prove this: build features for a fixture, then change every result on or after D (positions, ratings, SP, comments) and assert the features for races on D are unchanged.

### 8.2 Helpers
- **Decay weight** of a past run: `w = 0.5 ** (days_ago / half_life)`, using the last `horse_max_runs` runs within `horse_max_days`.
- **Shrunk strike rate**: `(wins + k × prior) / (runs + k)`, where `prior` is the strike rate for that code over the same window across all people.
- **Shrunk A/E**: `(wins + k) / (expected + k)`, where `expected` is the sum of market probabilities (SP implied, overround removed within each race).
- **Form score** of one run: `1 − (position − 1) / (field_size − 1)` for finishers, 0 for non finishers, 1 when field_size is 1.
- **lbs behind** of one run: `beaten_lengths × lb_per_length`, capped at `lbs_behind_cap`.

### 8.3 Horse features (`horse.py`)

| Feature | Definition |
|---|---|
| h_runs_total | All previous runs |
| h_runs_365 | Runs in last 365 days |
| h_wins_365 | Wins in last 365 days |
| h_first_time_out | 1 if no previous runs |
| h_days_since_run | Days since last run, null if first time out |
| h_long_break | 1 if days since run ≥ `long_break_days` |
| h_form_decay | Decay weighted mean form score |
| h_lbs_behind_decay | Decay weighted mean lbs behind |
| h_nonfinish_rate_5 | Share of last 5 runs not finished |
| h_rpr_last, h_rpr_best_365, h_rpr_mean_last3, h_rpr_decay | From past post race RPR |
| h_ts_last, h_ts_best_365, h_ts_decay | From past Topspeed |
| h_or | Today's OR from the card |
| h_or_change_last | Today's OR minus OR carried last run |
| h_or_vs_last_win_or | Today's OR minus OR carried when it last won, null if never won off a rating |
| h_rpr_best_minus_or | h_rpr_best_365 minus h_or |
| h_class_move | Last run's class minus today's class (positive means stepping up in class) |
| h_dist_change_f | Today's distance minus last run's distance, in furlongs |
| h_course_runs, h_course_wins | At this course |
| h_dist_wins | Wins within 1 furlong of today's distance |
| h_cd_winner | 1 if won at this course and within 1 furlong of this distance |
| h_going_form_diff | Mean form score on going index within 1 of today's, minus overall mean form score, null if fewer than 2 such runs |
| h_surface_runs | Runs on today's surface |
| h_code_switch | 1 if last run was a different race_type |
| h_age, h_sex | From card (sex one hot encoded) |
| h_weight_lbs | Today's weight |
| h_headgear_first_time | From card |
| h_headgear_any | 1 if any headgear today |
| h_season_runs | Runs since 1 January (flat) or 1 May (jumps) of the current season |
| h_beaten_fav_last | 1 if favourite last time and did not win |
| h_sp_logprob_last | Log of SP implied probability last run |
| h_style_mean4 | Mean style score over last 4 runs with a score |

### 8.4 Opposition features (`opposition.py`)

| Feature | Definition |
|---|---|
| o_last_race_strength | Mean of the top 3 OR carried in the horse's last race |
| o_race_strength_decay | Decay weighted mean of race strength over past runs |
| o_collateral_rate | Over the horse's last `collateral_last_races` races: take rivals that finished within `collateral_window_lengths` lengths of the horse. For each, take its next run after that race and before D. Rate is `(wins + 0.1 × 5) / (next runs + 5)`. |
| o_collateral_runs | Number of next runs counted |

### 8.5 Jockey and trainer features (`people.py`)

For each window in `people_windows_days`:
- `j_sr_{w}`, `t_sr_{w}`: shrunk strike rate
- `j_ae_{w}`, `t_ae_{w}`: shrunk A/E
- `j_rides_{w}`, `t_runs_{w}`: counts

Plus:

| Feature | Definition |
|---|---|
| t_place_rate_14 | Share of runs in 14 days finishing in the first 3 |
| t_cold | 1 if 0 wins from 10 or more runs in 21 days |
| j_course_sr, t_course_sr | Shrunk strike rate at this course over 730 days |
| jt_combo_sr | Shrunk strike rate of this jockey and trainer together over 730 days |
| t_first_time_out_sr | Shrunk strike rate of the trainer's first time out runners over 1,095 days |
| t_after_break_sr | Shrunk strike rate after a break of `long_break_days` or more, over 1,095 days |
| t_hcap_debut_sr | Shrunk strike rate on handicap debuts over 1,095 days |
| j_claim_lbs | From card |
| j_upgrade | Today's jockey 365 day strike rate minus the 365 day strike rate of the jockey who rode the horse last time |

Implementation: aggregate per person per date (runs, wins, expected), then time based rolling sums with `closed="left"` so the race day is excluded.

### 8.6 Race context, draw and pace (`context.py`)

| Feature | Definition |
|---|---|
| r_field_size | Declared runners minus non runners |
| r_class, r_is_handicap, r_distance_f, r_going_index, r_surface_aw | From card |
| r_race_type | One hot (jumps model only) |
| r_prize_log | log(1 + prize_gbp) |
| r_pace_pressure | Count of runners in the race with h_style_mean4 ≤ 1.5 |
| h_style_x_pace | h_style_mean4 × r_pace_pressure |
| d_draw_bias | Flat only. Bucket by course × distance band (≤6f, >6f to 8f, >8f to 12f, >12f) × field size band (≤8, 9 to 12, 13+) × going_group. Over the 5 years before 1 January of the race year, compute the shrunk win rate (k = 50) for each draw third (low, middle, high by draw ÷ field size). Feature is the runner's third's rate divided by the bucket's overall rate. Null for jumps and when the bucket has fewer than 200 runners. |

### 8.7 Pedigree (`pedigree.py`)
Only for horses with fewer than 3 previous runs, null otherwise. Annual snapshot as in 8.1.

| Feature | Definition |
|---|---|
| p_sire_going_ae | Shrunk A/E of the sire's progeny in the same going_group |
| p_sire_dist_ae | Shrunk A/E of the sire's progeny in the same distance band |
| p_sire_ftout_sr | Shrunk strike rate of the sire's progeny on debut |

### 8.8 Within race features (`within_race.py`)
For these features: `h_form_decay`, `h_rpr_decay`, `h_rpr_best_365`, `h_ts_decay`, `h_or`, `h_weight_lbs`, `o_race_strength_decay`, `j_sr_90`, `t_sr_30`, `h_lbs_behind_decay`, add:
- `{name}_z`: z score inside the race (null when the race standard deviation is 0)
- `{name}_rank`: rank inside the race scaled to 0 to 1 (1 is best)

### 8.9 Missing values
For each feature with more than 1% missing in training data: add `{name}_missing` (0 or 1) and fill the value with the training median for that code. Medians are stored in the model file and reused at prediction time.

### 8.10 Market is excluded from Stage A
No price or SP derived value for **today's** race enters Stage A. Past race SP (h_sp_logprob_last, A/E features) is allowed.

## 9. Modelling

### 9.1 Training data
- One row per runner that started. Drop non runners.
- Drop races with dead heats for first, voids, and races with no finishers.
- Separate datasets for `flat` and `jumps`.
- Only GB and IRE races from `train_start`. GB only in evaluation reports. IRE races train the model too.

### 9.2 Stage A, conditional logit (`clogit.py`)
For race r with runners j, utility `u_j = x_j · θ`. Probability `p_j = exp(u_j) / Σ_k exp(u_k)`. Fit θ by minimising

`L(θ) = −Σ_r [u_winner(r) − log Σ_{j in r} exp(u_j)] + λ Σ θ²`

with `scipy.optimize.minimize(method="L-BFGS-B")` and the analytic gradient. Features are standardised using training means and standard deviations, stored with the model. Use numpy segment sums (sort by race, `np.add.reduceat`), and subtract the race maximum utility before exponentiating. λ is chosen from `clogit_l2_options` on the last training year held out.

`tests/test_clogit.py`: check the gradient against finite differences, check race probabilities sum to 1, and check recovery of known θ on simulated data within a tolerance of 0.1.

### 9.3 Stage A alternative, LightGBM (`gbm.py`)
`LGBMRanker` with objective `lambdarank`, query groups by race, labels: winner 3, second 2, third 1, others 0, parameters from config. Convert raw scores to probabilities with a race softmax `exp(β s_j) / Σ exp(β s_k)`, where β is fitted by maximum likelihood on the held out year.

**Selection.** For each code, keep whichever of 9.2 and 9.3 has lower out of sample log loss in the walk forward (9.4). Record the result in the model card.

### 9.4 Walk forward evaluation (`walkforward.py`)
- Test periods are calendar quarters from `walkforward_first_test_quarter` to the last complete quarter.
- For each test quarter, train on all data before it, predict the quarter.
- The decay half life (from `decay_half_life_days_options`) and shrinkage k (from `shrinkage_k_options`) are chosen once, on the first test year (2023), and then fixed. Record the result.
- Save all out of sample predictions to `eval/{code}/oos_predictions.parquet` with `race_id`, `horse_id`, `p_model`, `p_market_sp`, `won`.

### 9.5 Stage B, combination with the market (`stage_b.py`)
Market probability: `q_j = (1 / price_j) / Σ_k (1 / price_k)` over the runners in the race (proportional removal of the overround).

Final probability: `p_final_j = exp(α log p_model_j + β log q_j)` divided by the sum of the same expression over the race. 

Fit α and β per code by conditional logit on the walk forward out of sample predictions with SP as the price. At prediction time use the latest captured price.

**Value flag** is true when all of these hold:
- `ev = p_final × price − 1 ≥ min_ev`
- `min_price ≤ price ≤ max_price`
- `p_final ≥ min_model_prob`
- `r_field_size ≥ min_field_size`
- the race is in GB

### 9.6 Staking (`value.py`)
Quarter Kelly fraction: `f = kelly_fraction × (p_final × price − 1) / (price − 1)`, floored at 0, capped at `max_stake_fraction`. Stake in pounds is `f × bank`. `tests/test_value.py` must include: p 0.25, price 5.0 gives full Kelly 0.0625, quarter Kelly 0.015625, stake £15.63 to 2 decimal places.

### 9.7 Health
Over the last `health_window_months` of out of sample predictions (GB races only), compute mean log loss per race (minus log of the winner's probability) for Stage B and for the market alone.
- `green` when Stage B log loss is lower than the market's.
- `amber` otherwise.

The model card stores both numbers, the number of races, the calibration table (10 bins of p_final with predicted and actual win rates), and paper trade results by month at SP over the out of sample period for flagged runners.

### 9.8 Registry (`registry.py`)
Version string: `{code}-{YYYYMMDD}-{short git sha}`. Save `model.pkl` with joblib, containing the fitted model, feature list, standardisation values, medians, chosen hyperparameters, and Stage B α and β. `current.json` points to the version in use. A new model only replaces the current one if its out of sample Stage B log loss over the health window is no worse than the current model's by more than 0.001. Otherwise keep the old one and log it. A provisional current model is always replaced, by a newer provisional one or by a full one, since provisional log losses come from different test periods and the newer model has more history.

## 10. Dashboard (Streamlit)

### 10.1 Theme and look
`.streamlit/config.toml`:

```toml
[theme]
base = "light"
primaryColor = "#c8a24a"
backgroundColor = "#ffffff"
secondaryBackgroundColor = "#f4f6f9"
textColor = "#1e2a3a"
font = "sans serif"
```

`app/ui.py` injects CSS for a navy (`#0f1b2d`) top bar with the label "WEB STUDIO LAB" in gold small capitals and the page title in white. Section labels use gold uppercase small text above a navy heading, matching Web Studio Lab documents. Value flags use a gold left border on the row. All text is UK English.

### 10.2 Data access
The app reads from R2 using a **read only** token in Streamlit secrets. Use boto3 to fetch Parquet into memory and DuckDB to query pandas frames. Cache reads with `st.cache_data(ttl=300)`.

### 10.3 Pages

**Every page**: while any current model is provisional, an amber banner under the page title says "Provisional model trained on N months of history. Value flags are not reliable yet." N is the longest training span among the provisional model cards (`history_months`), in whole months.

**Price labels (every page)**: prices from the racecard are Racing Post's forecast SP, not live odds. A price column is headed "Price (Racing Post forecast)" when every price in it came from the card; otherwise it is "Price" with a "Price from" column naming each source. Paper bet totals and the profit chart say "at Racing Post forecast" when every settled bet's price came from the card, and "at bet price" otherwise. The Price timing morning price is "Morning price (Racing Post forecast)".

**Today (`Home.py`)**
- Banner states: last daily run time, last price refresh time (or, while `price_refresh_enabled` is false, "Live price refresh: off. Prices are the Racing Post forecast from the morning card."), model health per code (green or amber, with the plain English meaning), and a red banner if the last successful daily run is older than 26 hours or a source is marked blocked.
- Date picker (default today, London).
- One expandable block per GB race in off time order: off time, course, race name, class, distance, going, runners.
- Runner table columns: horse, jockey, trainer, draw, weight, OR, model %, market %, fair odds, price, price age (minutes), EV %, value flag, level stake, quarter Kelly stake (£). Sorted by model % descending.

**Race (`1_Race.py`)**
- Choose a race. Show the runner table and, per runner, the top 5 features pushing its probability up and down. For the conditional logit this is coefficient × standardised value. For LightGBM use SHAP values from `pred_contrib=True`.
- If the race has finished, show the result beside the predictions.

**Value and paper bets (`2_Value_and_paper_bets.py`)**
- Table of paper bets with filters by date range and code.
- Totals: bets, winners, strike rate, profit at captured price (level and Kelly), profit at SP, profit at BSP, ROI.
- Cumulative profit line chart (level stakes at captured price, at SP, at BSP).
- **Price timing** section, shown even when there are no paper bets yet (same filters; figures from `predict/price_timing.py`, shared with the `price-timing` command):
  1. Per runner with a real morning card price and at least one refresh before the off: number of price changes along morning → refreshes → last pre-off price, average size of a change (%), and the move from morning to last pre-off (%). Summary: share of runners whose price changed, changes per runner, average change, average move. Snapshots at or after the off are ignored. Cards rebuilt from results (source `results_sp`) have no real morning price and are left out.
  2. Settled (won or lost) value flag paper bets at level 1 point stakes: bets, winners, profit and ROI at the morning price, the last pre-off price (the bet's price), industry SP and Betfair SP (before commission). Each price counts only the bets that have it, so the bet counts can differ. Profit and ROI on the bets that have all four prices are shown alongside.
  3. How many runners, races and days the price figures cover, and how many bets, races and days the profit figures cover. An amber warning when there are fewer than 200 settled value flag bets.

**Horses, jockeys, trainers (`3_Horses_jockeys_trainers.py`)**
- Search box. Horse: full run history with form score, lbs behind, RPR, TS, OR, going, distance, class, SP. Jockey and trainer: strike rate and A/E for each window, monthly trend chart, course table.

**Factor explorer (`4_Factor_explorer.py`)**
- Choose code, date range, feature. Numeric features are split into 5 quantile bins, categorical features by value.
- Table per bin: runners, winners, strike rate, A/E (against SP), Impact Value, ROI at SP to level stakes.
- Impact Value = (winners in bin ÷ all winners) ÷ (runners in bin ÷ all runners).
- Optional second feature to cross tabulate.

**Model health (`5_Model_health.py`)**
- Per code: chosen algorithm, version, training range, log loss of Stage B against market over time (monthly), calibration chart, Stage B α and β, coefficient or importance chart.

**Data status (`6_Data_status.py`)**
- Backfill progress (days collected out of the days from `history_start`, next day to scrape, last run, pace and expected days to finish), a red notice while a block pause is in force (until when, the blocked day, and the block message), row counts by year, source status, last 50 rows of `state/runs.parquet`, bucket size against the 10 GB free tier.

### 10.4 Access
Deploy as the Streamlit Community Cloud account's single private app, with sharing set to "Only specific people can view this app" and the owner's email added. The owner does this step (SETUP.md).

## 11. Scheduling and automation

### 11.1 The clock gate (`clock.py`)
GitHub cron runs in UTC. To handle GMT and BST, workflows fire at both possible UTC times and the code decides whether to proceed:
- `is_daily_due(now)`: true if the London hour equals `daily_hour_london` and there is no `ok` daily run for today's London date in `state/runs.parquet`.
- `races_due_for_refresh(now)`: today's GB races with `off_utc` in `(now, now + refresh_lookahead_minutes]`.
- `is_retrain_due(now)`: true if the London weekday equals `retrain_weekday`, the London hour is 22 or later, and there is no `ok` retrain for this ISO week.

A run that is not due records a `skipped` row and exits 0.

### 11.2 Workflows
All workflows: `runs-on: ubuntu-latest`, Python 3.12 via `actions/setup-python@v5` with pip cache, `actions/checkout@v4`, secrets passed as environment variables, `timeout-minutes` set.

`daily.yml`
```yaml
name: daily
on:
  schedule:
    - cron: "7 7,8 * * *"
  workflow_dispatch: {}
concurrency:
  group: racepred-live
  cancel-in-progress: false
jobs:
  run:
    runs-on: ubuntu-latest
    timeout-minutes: 90
    env:
      STORAGE_BACKEND: r2
      R2_ACCOUNT_ID: ${{ secrets.R2_ACCOUNT_ID }}
      R2_ACCESS_KEY_ID: ${{ secrets.R2_ACCESS_KEY_ID }}
      R2_SECRET_ACCESS_KEY: ${{ secrets.R2_SECRET_ACCESS_KEY }}
      R2_BUCKET: ${{ secrets.R2_BUCKET }}
      RACINGAPI_USER: ${{ secrets.RACINGAPI_USER }}
      RACINGAPI_PASS: ${{ secrets.RACINGAPI_PASS }}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12", cache: "pip" }
      - run: pip install -r requirements.txt
      - run: python -m racepred.cli daily
```

`prices.yml`: same structure but **no GitHub schedule** (GitHub's cron started jobs hours late); the Cloudflare Worker (11.6) dispatches it. Concurrency group `racepred-live`, timeout 15, command `python -m racepred.cli refresh-prices`.

Every workflow has a `workflow_dispatch` boolean input `force`, default `true`: a manual run from the Actions tab adds `--force` and runs straight away. The Worker dispatches with `force: false`, so its runs pass through the Python clock gates. The GitHub schedules of `daily`, `backfill` and `retrain` stay as a slow fallback.

`backfill.yml`: cron `"23 */2 * * *"`, concurrency group `racepred-backfill`, timeout 45, command `python -m racepred.cli backfill-chunk`. Exits 0 immediately when `state/backfill.json` has `done: true` or a block pause is in force.

`retrain.yml`: cron `"41 21,22 * * 0"`, concurrency group `racepred-live`, timeout 240, command `python -m racepred.cli retrain`. After a successful retrain it commits `status/heartbeat.json` (timestamp and model versions only, no data) to the repository using the default `GITHUB_TOKEN` with `permissions: contents: write`. This keeps the repository active, because GitHub disables scheduled workflows in a public repository after 60 days without repository activity.

`ci.yml`: on push and pull request, run `ruff check`, `ruff format --check`, `pytest` in local storage mode.

### 11.3 What each command does

**`daily`** (only when `is_daily_due`):
1. Ingest results for the last 3 London dates (covers late corrections and missed days) for GB and IRE. Upsert.
2. Settle paper bets for those dates (section 6.7).
3. Ingest today's racecards for the `regions_collect` countries only (GB and IRE): one meetings request plus one page per GB or IRE race, through `sources/rp_due_cards.py --regions gb,ire`, so foreign races are never fetched. Record the request count. Store morning prices from the card if present.
4. Build today's features.
5. Predict with the current models. Write predictions with `run_kind = morning`.
6. Append a run row. On any source failure update `state/sources.json`.

**`refresh-prices`**:
0. If `price_refresh_enabled` is false, record a skipped run ("price refresh disabled") and exit before any request, even with `--force`.
1. Without `--force`, if an `ok` refresh started in the last `refresh_min_gap_minutes` (10), record skipped and exit. If no races are due, record skipped and exit.
2. Fetch prices from the active PriceProvider (11.4) for due races only. Store a snapshot. Record the number of Racing Post requests in the run row.
3. Re-run prediction for those races only (features are already built), `run_kind = refresh`. Update `latest.parquet`.

**`backfill-chunk`**:
1. Read `state/backfill.json`. On first ever run, set `next_month` to the month before the month of the first daily run.
2. If a block pause is in force (11.5), record skipped and exit; `--force` does not lift it. Without `--force`, also skip when the last run was less than `min_hours_between_runs` ago.
3. Scrape at most `days_per_run` days for GB and IRE, day by day, raw then clean, in date order within `next_month`. Stop early once `max_runtime_minutes` is reached. Save progress after each day so the next run resumes on the next day.
4. When a month is complete, move `next_month` back one month and carry on with the next day if the run has days left. When the month before `history_start` is reached, set `done: true`.
5. On a block, stop at once, keep the blocked day as the resume day, and record the run as failed. The pause (11.5) starts.
6. When done, trigger a full feature build and the first retrain (`retrain --full`).

`backfill-range` (manual) also refuses to start during a pause and stops at the first block.

**`retrain`** (only when due, or with `--full`):
1. Build `features/hist` for all races (incremental: rebuild only years affected by new data plus the current year).
2. Run the walk forward (full on `--full` or the first ever run, otherwise only the most recent quarter added).
3. Fit Stage A on all data, fit Stage B, write the model card, apply the replacement rule (9.8).

**Interim model before backfill finishes**: once at least `provisional_min_months` (6) months of history exist, `daily` trains a provisional model if none exists. Until the backfill is done (`done: true` in the backfill state, or results reaching back to `history_start`), every weekly `retrain` (and a forced one) trains a new provisional model on all history so far, so it improves as history arrives; below 6 months it is skipped and logged. Provisional models use one split (last 25% of dates held out), have health forced to `amber` and are marked `provisional: true` with `history_months` on the card. The first retrain after the backfill is done is a full one (`--full`), which replaces the provisional model.

### 11.4 Price providers (`sources/prices.py`)
Interface: `get_prices(race_ids) -> DataFrame` matching 6.5.

Order of preference, settled by the probe in 13.1:
1. `rpscrape_card`: fetch today's racecards for the due races only and read the odds fields. rpscrape's racecards.py command line can only fetch a whole day (every race worldwide), so `sources/rp_due_cards.py` calls rpscrape's own `get_meetings` and `scrape_racecards` functions with the meeting list cut to the due races: one meetings request plus one page per due race, with rpscrape's client and pacing. Use the best (highest) decimal price across bookmakers if several are given.
2. `racingapi`: The Racing API free racecards endpoint, if it returns prices on the free plan and credentials exist.
3. `none`: no live prices. Predictions still run using the morning price if one exists. The dashboard shows "No live price source" in the banner.

A Betfair Exchange provider is out of scope for this build. The interface must allow adding one later.

### 11.5 Source blocking and Mac mode
If rpscrape fails `consecutive_failures_for_block` times in a row on dates that have racing (HTTP 403, 429, empty output, or a Cloudflare challenge page), set `blocked: true` for that source. The dashboard shows a red banner: "Racing Post is blocking the cloud runner. Switch to Mac mode (see SETUP.md)." Jobs keep trying, and the flag clears on the next success.

**Block pause.** Any job that gets an HTTP 406 or any other block from Racing Post (403, 429, a challenge page, or the consecutive failure rule above) pauses all backfill for `block_pause_hours` (24), stored in `state/backfill.json`. A later block moves the end of the pause to 24 hours after that block. Backfill (scheduled chunks and manual ranges) does not run during the pause, even with `--force`, and then resumes from the blocked day. rpscrape's network setting `retries = 2` makes one attempt per request, so a blocked request is never retried within the same run either. Daily and price refresh jobs keep running as before.

**Mac mode** runs the same CLI on the owner's Mac:
- `mac/uk.co.webstudiolab.racepred.tick.plist`: launchd agent with `StartInterval` 900 seconds, running `python -m racepred.cli tick`, logs to `~/Library/Logs/racepred/`.
- `tick` runs, in order and only if due: `daily`, `refresh-prices`, `retrain`, then one `backfill-chunk` limited to 10 minutes. It takes a file lock (`~/.racepred.lock`) so runs never overlap.
- The Mac's timezone does not matter, because all gates use Europe/London.
- The repository lives on the owner's Mac at `~/Developer/racing-predictor`. Mac mode scripts work out the repository folder from their own location, never from a hard coded path.
- `mac/install_mac_mode.sh` creates a virtual environment in `<repo>/.venv`, installs requirements, writes the repository's absolute path into the plist, copies the plist to `~/Library/LaunchAgents/`, loads it with `launchctl bootstrap gui/$(id -u)`, and prints the steps for adding R2 credentials to `<repo>/.env`.
- When Mac mode is used, the owner disables the matching GitHub workflows from the Actions tab (SETUP.md explains).


### 11.6 Cloudflare Worker scheduler (`worker/`)
GitHub's cron starts scheduled jobs hours late, so a Cloudflare Worker starts them through the GitHub `workflow_dispatch` API (`POST /repos/{repo}/actions/workflows/{file}/dispatches`, body `{"ref": "main", "inputs": {"force": "false"}}`).
- One cron trigger, every 15 minutes: `7,22,37,52 * * * *` (UTC). Each tick works out the Europe/London time and dispatches:
  - `daily.yml` at 08:07;
  - `prices.yml` on every tick from 10:00 to 22:30 (`racing_window_london`), but only when `PRICES_ENABLED` in `worker/src/schedule.js` is true. It is false while `price_refresh_enabled` is false, so prices are not dispatched;
  - `backfill.yml` at :37 past every odd hour (every 2 hours, never with `daily`);
  - `retrain.yml` on Sunday at 22:07, and 23:07 as a retry.
- The Python clock gates (11.1) stay and check again when each job starts. The backfill gap allows `backfill.gap_tolerance_minutes` (10) of runner start-up jitter.
- The GitHub token is the Worker secret `GITHUB_TOKEN` (a fine-grained token for this repository only, with Actions read and write), never stored in the repository. The repository and branch are plain Worker variables in `worker/wrangler.toml`.
- Each dispatch is logged as one JSON line (`event: dispatch`); a GitHub API error, network error or missing token is logged with `console.error` (`event: github_error`, status and the first 500 characters of the response). Workers Logs are enabled (`[observability]`).
- Tests: `node --test worker/test/*.test.js` (also run in `ci.yml`).

## 12. CLI (`racepred/cli.py`, Typer)

| Command | Purpose |
|---|---|
| `probe` | Run the build probes in 13.1 and write results to DECISIONS.md and `state/sources.json` |
| `daily [--force] [--date YYYY-MM-DD]` | Section 11.3 |
| `refresh-prices [--force]` | Section 11.3 |
| `backfill-chunk` | Section 11.3 |
| `backfill-range --start YYYY-MM-DD --end YYYY-MM-DD` | Manual backfill of a date range |
| `retrain [--full] [--force]` | Section 11.3 |
| `predict --date YYYY-MM-DD` | Predict a past or present date with the current models |
| `tick` | Mac mode |
| `price-timing [--start] [--end]` | Print the Price timing figures (10.3, Value and paper bets) |
| `status` | Print source status, last runs, backfill progress, bucket size |

`--force` skips the clock gate.

## 13. Build plan

Build in this order. Each phase ends with its tests passing.

### 13.1 Phase 0: scaffold and probes
1. Create the layout, `pyproject.toml`, `requirements.txt` with pinned versions of: pandas, pyarrow, duckdb, boto3, numpy, scipy, scikit-learn, lightgbm, joblib, typer, pyyaml, streamlit, plotly, requests, plus rpscrape's own requirements (read them from its repository at the pinned commit).
2. Clone rpscrape to `./rpscrape` (ignored by git). Record the latest commit SHA in `config.yaml` as `rpscrape_commit`. Read its README and settings files.
3. **Probe A, results.** Scrape GB results for one recent date with racing. Record the exact output path and the full column header in DECISIONS.md. Write `rpscrape_parse.py` to map those columns to the canonical schema in 6.2 and 6.3. Likely column names to look for (confirm against the real header, do not assume): `date, region, course_id, course, race_id, off, race_name, type, class, pattern, rating_band, age_band, dist, dist_y, dist_f, going, ran, num, pos, draw, ovr_btn, btn, horse_id, horse, age, sex, lbs, hg, time, secs, dec, jockey_id, jockey, trainer_id, trainer, prize, or, rpr, ts, sire_id, sire, dam_id, dam, damsire_id, damsire, owner_id, owner, comment, bsp`. Any canonical column with no source column is filled with null and listed in DECISIONS.md.
4. **Probe B, settings.** If rpscrape has a settings file that switches fields on or off, enable every field listed in 6.2 and 6.3. If it needs Racing Post account credentials for any field, read them from `RP_EMAIL` and `RP_PASSWORD` environment variables, and if they are absent run without those fields and note it in DECISIONS.md and SETUP.md.
5. **Probe C, racecards.** Run the racecard script for today. Record the output path and field names. Map to 6.4. Record whether odds fields exist and are populated. This decides the price provider order in 11.4.
6. **Probe D, Racing API.** If `RACINGAPI_USER` and `RACINGAPI_PASS` exist, call the free racecards and free results endpoints and record which fields are returned. If credentials are absent, mark the provider unavailable.
7. **Probe E, Betfair SP files.** Request `https://promo.betfair.com/betfairsp/prices/`. If a listing or daily UK win CSV files are reachable, record the file naming pattern and columns, and enable `betfair_sp.py` to fill `bsp` where rpscrape does not, matching on date, course, off time and normalised horse name. If unreachable, disable it.
8. **Probe F, runner location** (runs in GitHub Actions on first deploy, as part of `daily --force` from `workflow_dispatch`): attempts Probe A from the runner and records the outcome in `state/sources.json`.

### 13.2 Phase 1: parsing and storage
Parsers (section 7) with tests. Storage interface with `read_parquet`, `write_parquet`, `upsert_parquet(key, df, keys)`, `exists`, `list`, `read_json`, `write_json`, `size_bytes`. Local and R2 backends. Both must pass the same test suite (R2 tests skip when credentials are absent).

### 13.3 Phase 2: ingestion
`ingest_results`, `ingest_cards`, `refresh_prices`, `settle`, with fixtures copied from real probe output (trimmed to a few races, stored in `tests/fixtures/`).

### 13.4 Phase 3: backfill engine
`backfill-chunk` with resumable state. Test with fixtures and a fake scraper.

### 13.5 Phase 4: features
All feature groups and the leakage test.

### 13.6 Phase 5: models
Conditional logit, LightGBM ranker, walk forward, Stage B, registry, model card, health.

### 13.7 Phase 6: prediction and value
Prediction for a date, EV, flags, Kelly, paper bets and settlement.

### 13.8 Phase 7: dashboard
All pages, running against local storage with the sample data.

### 13.9 Phase 8: automation
Workflows, clock gates with tests (including the last Sunday in March and October, when UK clocks change), Mac mode files.

### 13.10 Phase 9: local acceptance run
1. `backfill-range` for the 3 most recent complete months, GB and IRE, in local mode.
2. Train a provisional model on that data.
3. `predict` a date from the last week with known results and check the outputs.
4. Start the dashboard locally and check each page loads without errors.
5. Write the results (row counts, runtime per scraped day, log loss figures) into DECISIONS.md. Use measured runtime per day to state the expected full backfill time.

## 14. SETUP.md (write this file for the owner)

Plain English, numbered steps, for a Mac. Contents:
1. Create a free GitHub account if needed, create the public repository `racing-predictor`, push the code.
2. Create a free Cloudflare account, create an R2 bucket named `racepred`, create two R2 API tokens: one **Object Read and Write** scoped to the bucket (for GitHub), one **Object Read only** (for the dashboard). Note the account ID.
3. In GitHub, Settings, Secrets and variables, Actions, add `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`. Optionally `RACINGAPI_USER`, `RACINGAPI_PASS`, `RP_EMAIL`, `RP_PASSWORD`.
4. In the Actions tab, enable workflows, then run `daily` manually once (Run workflow). Check the Data status page after step 5.
5. Create a Streamlit Community Cloud account with GitHub, deploy `app/Home.py` from the repository, add the read only R2 keys in the app's Secrets, set Sharing to "Only specific people can view this app" and add your email.
6. What to expect: the backfill fills history newest first, 2 days per run every 2 hours (about 24 racing days a day, so about 3 months for 2021 onwards if there are no pauses; DECISIONS.md has the figures). Predictions start as soon as 6 months exist, marked provisional, and the provisional model is retrained every week until the backfill is done.
7. If the dashboard shows the Racing Post blocking banner: switch to Mac mode (run `mac/install_mac_mode.sh`, add the `.env`, set the Mac to stay awake on power during racing hours in System Settings, disable the `daily`, `prices` and `backfill` workflows in GitHub).
8. GitHub emails the repository owner when a workflow fails, if notifications are on in GitHub settings.

## 15. Acceptance criteria

The build is complete when all of these are true:
1. `pytest` passes in local mode, including the leakage, clogit, value and clock tests.
2. `ruff check` and `ruff format --check` pass.
3. Phase 9 acceptance run completes and its results are in DECISIONS.md.
4. For a test date, every GB race's `p_final` sums to 1 within 0.0001, `fair_odds` equals `1 / p_final`, and every value flag meets all the rules in 9.5.
5. Re-running `daily --force --date X` twice produces identical stored tables (idempotency test).
6. The dashboard runs locally with `streamlit run app/Home.py` against local data with no errors on any page.
7. All five workflows are valid YAML and pass `actionlint` if it is available, otherwise a YAML parse check.
8. SETUP.md and DECISIONS.md exist and are complete.
9. No data, secrets or model files are tracked by git (`git ls-files` check in CI).

## 16. Out of scope for this build
- Placing real bets or connecting to any betting account.
- Betfair Exchange live prices (interface ready for later).
- Place and each way markets.
- Non GB predictions.
- Mobile app. The Streamlit dashboard works in a phone browser.
