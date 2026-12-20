# Decisions

Choices made during the build where SPEC.md was silent or reality differed from it. One line of reasoning each.
Probe outcomes are recorded below; the block between the PROBES markers is rewritten by `python -m racepred.cli probe`.

## Data source

- **rpscrape repository replaced.** `github.com/joenano/rpscrape` returns 404 and the `joenano` account has 0 public repositories (checked 2026-12-20). The only maintained continuation is `github.com/Eatkin/rpscrape-community`, whose README says the original went offline and that Racing Post changed how it serves data. `config.yaml` now points there, pinned to commit `4d8cdd9efaa5697c50a92a3d6681f80acbf07d21` (2026-09-20). Reason: simplest option that keeps the spec's design; the alternative was writing a new Racing Post scraper.
- **Fork audit.** The ~2,700 lines were read before use. Network calls go only to racingpost.com, promo.betfair.com and api.github.com (update check). It uses `curl_cffi` with browser impersonation and 2 to 3 second pacing. The fork's own LICENSE says the original code had no licence (all rights reserved to joenano); the fork is cloned at run time into the git-ignored `rpscrape/` folder and never redistributed by this repository.
- **Auto update disabled.** rpscrape's `auto_update = true` runs `git pull` (and prompts on stdin), which would defeat the pin and hang unattended runs; `racepred` writes `settings/user_settings.toml` with `auto_update = false`.
- **Python version.** The fork declares Python >= 3.13 but compiles and imports on 3.12 (checked with `compileall`); the spec's 3.12 is kept.
- **rpscrape's built-in Betfair join is off** (`betfair_data = false`); BSP is filled by `racepred/sources/betfair_sp.py` instead so matching and failures are under our control.
- **Racecard profiles off** (`fetch_profiles = false`): profiles cost one extra Racing Post request per runner. Sex on the card comes from `sex_code` when present, otherwise the horse's last known sex from results.
- **Racecards only cover today and tomorrow.** For `daily --date` / `predict --date` on a past date, the card is rebuilt from stored results with result fields removed; morning price is set to SP for those dates (documented as a back-test convenience, not a live price).
- **Prices from rpscrape cards.** At the pinned commit the racecard JSON has `forecasted_odds` (Racing Post's forecast SP, decimal), not live bookmaker odds. The `rpscrape_card` provider reads that field; it is the morning price and does not move during the day, so live refreshes add nothing unless The Racing API provides prices. The dashboard banner says "No live price source: prices are the Racing Post forecast from the morning card".
- **Price provider order.** Because rpscrape cards only carry a forecast, The Racing API is preferred when Probe D shows it returns prices on the free plan and credentials exist; otherwise `rpscrape_card`; otherwise none (spec 11.4 says the order is settled by the probes).
- **CSV safety.** rpscrape writes CSV by joining with commas but strips commas from all text fields; any race with a row of the wrong width is dropped whole and logged.
- **Off times.** Results give `off` as HH:MM from `raceDatetime`; times with an hour below 10 are treated as pm (Racing Post 12 hour display). Unverified against live output because Probe A could not run.

## Storage and schema

- `date` columns are stored as timestamp (midnight) rather than a separate date type, so DuckDB, pandas and pyarrow agree.
- Canonical columns are defined once in `racepred/schema.py` (not in the spec layout) and every writer conforms to them.
- EUR prize money is converted at 0.85 GBP per EUR (spec 6.2), only when the scraped value carries a € sign.

## Workflows

- **workflow_dispatch passes `--force`** (owner's instruction): every workflow command adds `--force` when `github.event_name == 'workflow_dispatch'`, so manual runs skip the clock gate. `backfill-chunk` accepts `--force` (it has no gate) so the rule is uniform.

## Features

- **Which runs count.** Decay weighted features, `h_going_form_diff`, best RPR/TS in 365 days, `h_dist_wins` and `h_cd_winner` use the horse's last `horse_max_runs` (10) runs; decay features also require the run to be within `horse_max_days`. Counts such as `h_runs_total`, `h_course_runs` and `h_surface_runs` use the whole history. Reason: the spec gives the 10 run window for decay; counts are cheap to do exactly.
- **People statistics are per code** (flat and jumps separately), so the shrinkage prior is that code's strike rate over the same window, as 8.2 implies.
- **Lbs behind** is only defined for finishers; non finishers are skipped in `h_lbs_behind_decay` (their form score is 0, which already penalises them).
- **Within race rank** for `h_lbs_behind_decay` treats lower as better; all others treat higher as better.
- **Field size** for history is the number of runners in the result; for cards it is declared runners less non runners.
- **Leakage safety by construction.** All look backs use per horse lags masked to strictly earlier dates or cumulative sums looked up with `merge_asof(allow_exact_matches=False)`; `tests/test_features_leakage.py` scrambles every result on and after D and checks features for D do not move.
- **Unknown going values** give a null index; they are collected in `racepred.parse.going.UNKNOWN_SEEN`. None were seen in the synthetic run; the live probe will list any.

## Models

- **Training rows:** GB and IRE from `train_start`, races with exactly one winner and at least one finisher (dead heats for first dropped), non runners dropped.
- **Missing values:** median fill per code; a `{name}_missing` flag for features over 1% missing; features that are entirely missing or constant in training are dropped.
- **Conditional logit L2** is chosen on the last training year held out (the last quarter of dates when less than two years exist), then refitted on all training data.
- **LightGBM beta** is fitted on the held out year using a model trained without it; the final ranker is refitted on all data and keeps that beta. LightGBM needs OpenMP on macOS (`brew install libomp`, added to the Mac installer).
- **Half life and shrinkage k** are chosen once, on 2021 with the conditional logit, during the first full retrain with at least six years of history; stored in `state/feature_params.json` and reused. Until then the config defaults (180 days, k = 20) are used.
- **Stage B** is fitted on out of sample predictions from races where every runner had an SP; at prediction time a runner with no captured price uses its own p_model in place of q.
- **Provisional mode** (`retrain --provisional`, or automatically from `daily` once 24 months exist and no model does) uses one split: train on the first 75% of dates, test on the last 25%. Health is forced to amber.
- **Replacement rule** compares the new model's out of sample Stage B log loss with the current model card's figure; a provisional model is always replaced by a full one.
- **Dashboard "Model %"** shows p_final (the Stage B probability), consistent with fair odds and EV; Stage A's p_model is stored in predictions.

## Jobs and idempotency

- The morning run's `created_utc` and the morning price snapshot's `captured_utc` are the nominal run time (08:00 London on the race date), so re-running `daily --force --date X` writes identical tables (tested). Refresh runs use the real time.
- Daily runs for a past date are logged as job `daily-date`, so they never satisfy the gate for today's real daily run.
- After predicting, `daily` settles the target date too, so a past date replay settles its paper bets in the first run and the second run changes nothing.
- Probe F runs inside `daily` on GitHub Actions the first time it is started manually with `--force`, and writes to `state/sources.json` and `state/probe_f.md.gz`.

## Phase 9 acceptance run on real data (2026-12-20)

Run on this Mac in local storage mode (`./data`), after `racepred probe` reached Racing Post.

**Racing Post blocked the backfill after 7 days.** `backfill-range --start 2026-09-01 --end 2026-11-30` (GB and IRE) saved 1 to 7 September, then every request from part way through 8 September got HTTP 406 (`PersistentBlockError: blocked (status 406) for 4 attempts`). This was a refusal by Racing Post, not our three-failure rule. It was not retried or worked around. So the three month run covers 7 days, not 91, and every figure below is from those 7 days.

- Rows: 277 races (GB 222, IRE 55), 2,589 runners. Race types after the fix below: 127 flat turf, 87 flat all-weather, 40 hurdle, 18 chase, 5 bumpers. BSP matched for 100% of runners.
- **Time per scraped day: 135 s mean** (median 135 s, 49 to 178 s) for a GB plus IRE day, about 40 races. That is below the 2.8 minute estimate. Measured: about 4,350 days x 135 s = about 163 hours, about 7 days of back to back 300 minute chunks, if Racing Post allows it.
- **Block rate:** the block came after about 7 days, about 280 race pages in about 16 minutes of scraping (plus the probe before it). At rpscrape's 2.5 to 4 s pacing, a long backfill from this connection will not run straight through. The nightly chunk now stops at a block and resumes on the blocked day at its next run (see below). How long a block lasts, and whether GitHub runners get one, is not yet known.
- Off times are London time: the off times run from 13:25 to 20:30 (evening AW meetings), off_utc is one hour behind in September, and all BSP rows matched Betfair's UK-time `event_dt` by off time.
- `retrain --provisional --force`, 4 s. Held out: the last 25% of dates (22 flat races, 19 jumps races).
  - flat: clogit 2.2851 vs gbm 2.2945 (log loss per race, lower is better); chose clogit. Stage B 1.6689 vs market (SP) 1.7231. α = −0.16, β = 1.54.
  - jumps: gbm 1.9572 vs clogit 2.3930; chose gbm. Stage B 1.2578 vs market 1.2888. α ≈ 0, β = 1.28.
  - Read with care: both models are no better than uniform on 7 days of history, and α ≤ 0 says Stage B gives them no weight. Stage B beats the market only by sharpening SP (β > 1), and its two parameters are fitted and scored on the same held out races (spec 9.5 and 9.7 both use the out of sample predictions), which flatters it on 20 races. These numbers show the pipeline runs on real data. They show no edge.
- `predict --date 2026-09-07` (the latest day with results; it is in the training window, so in sample): 225 runners, 28 GB races, largest |Σ p_final − 1| = 1.2e-7, fair odds = 1/p_final, 10 value flags, all meeting every 9.5 rule. Log loss on that day: Stage B 1.369, market 1.396, model alone 1.754, uniform 1.990. Paper bets: 10 at £1 level stakes, 3 won and 7 lost, −£3.85 at the price taken (SP) and −£3.72 at BSP.

### Fixes made during this run
- **Race type (`rpscrape_parse.race_type_of`).** rpscrape knows Racing Post type codes F, H and C and labels every other race "NH Flat". All-weather flat races fall into that, so 87 AW flat races were coded as jumps. A race is now a bumper only when its name says so ("National Hunt Flat", "INH Flat", "NH Flat", "Bumper"); otherwise "NH Flat" becomes Flat. Racecards already gave AW races as Flat.
- **Stop on a block (rule 6).** `ingest_results` returns as soon as the source is marked blocked. `backfill-range` stops there, and `backfill-chunk` records the run as failed and keeps the blocked day as `resume_day`. Before this, the range run kept requesting all 84 remaining days, 4 attempts each.
- **`racepred reparse --start --end`** rebuilds the clean tables from stored raw CSVs with no network use and keeps matched BSP. Used here to apply the race type fix without asking Racing Post again.
- **GBM β transfer.** Spec 9.3 fits β on held out data, using a ranker trained without it; the stored ranker is then refitted on all data, and its scores can be on a very different scale. β is now carried over as β × within-race score spread on the held out races. On this data the calibration ranker for jumps made no splits (63 races, `min_data_in_leaf` 200), β hit its bound of 20, and the refitted ranker gave a winner p = 0.00003. Now jumps β is 0 (equal chances), which is the honest answer from 7 days.
- **Probe E.** The UK BSP file returned nothing once during the probe and worked minutes later. That single miss set `betfair_sp` to disabled, which would have stopped BSP for the whole backfill. The probe now retries once after 10 s and disables BSP only if both the UK and IRE files fail. Probe C now counts GB/IRE races only (the 28 included 12 Hong Kong and Japanese races).

### Earlier synthetic run (`RACEPRED_SOURCE=fake`)
Before live scraping was allowed, the same steps ran on synthetic data in rpscrape's formats: 3,324 races, 31,820 runners for 2026-09-01..11-30; both codes chose clogit; Stage B beat the market out of sample (flat 1.7446 vs 1.7571 over 428 races, jumps 1.6975 vs 1.7236 over 270); all prediction checks passed; the dashboard served all seven pages. This shows the pipeline works at three months' volume; it says nothing about real racing.

## Probe results (written by `racepred probe`)

<!-- PROBES:START -->
_Last probe run: 2026-12-20 18:31 UTC_

### Probe A, results (local, 2026-12-19, GB)
- Output path: `/Users/danielstone/Developer/racing-predictor/rpscrape/data/region/gb/all/2026_12_19.csv.gz`
- Header (55 columns): `date,region,course_id,course,course_detail,race_id,off,race_name,type,class,pattern,rating_band,age_band,sex_rest,dist,dist_f,dist_m,dist_y,going,surface,ran,num,pos,draw,ovr_btn,btn,horse_id,horse,age,sex,wgt,lbs,hg,time,secs,sp,dec,jockey_id,jockey,trainer_id,trainer,prize,or,rpr,ts,sire_id,sire,dam_id,dam,damsire_id,damsire,owner_id,owner,silk_url,comment`
- Rows: 331; races parsed: 38; runners parsed: 331
- Canonical columns with no data: bsp, pattern, age_band, rating_band
### Probe B, settings
- `settings/user_settings.toml` written with every field on, `auto_update = false`, gzip on.
- No Racing Post account fields exist in this rpscrape version; RP_EMAIL/RP_PASSWORD are not used.
### Probe C, racecards (2026-12-20)
- Output path: `/Users/danielstone/Developer/racing-predictor/rpscrape/racecards/2026-12-20.json`
- Race fields: `age_band,category,course,course_detail,course_id,course_info,date,distance,distance_f,distance_y,field_size,going,handicap,href,off_time,pattern,prize,prize_winner,prizes,race_class,race_id,race_name,race_type,rating_band,region,surface`
- Runner fields: `age,breeder,breeder_id,claim,colour,comment,dam,dam_id,dam_region,damsire,damsire_id,damsire_region,dob,draw,forecasted_odds,form,gelding_first_time,headgear,headgear_first,horse_id,jockey,jockey_allowance,jockey_id,last_run,lbs,medical,name,non_runner,number,ofr,owner,owner_id,prev_owners,prev_trainers,profile,quotes,region,reserve,rpr,sex,sex_code,silk_path,silk_url,sire,sire_id,sire_region,spotlight,stable_tour,stats,trainer,trainer_14_days,trainer_id,trainer_location,trainer_rtf,ts,wind_surgery_first,wind_surgery_second`
- Races 28, runners 314; forecasted_odds populated for 87%
### Probe D, The Racing API
- RACINGAPI_USER / RACINGAPI_PASS absent: provider marked unavailable.
### Probe E, Betfair SP files
- Directory listing: HTTP 404
- UK win file for 2026-12-18: 0 runners with BSP (named dwbfpricesukwin{DDMMYYYY}.csv, holds the previous day)
- IRE win file for 2026-12-18: 98 runners
<!-- PROBES:END -->

Notes on the 2026-12-20 probe run above: the UK BSP "0 runners" was a temporary miss (the same file downloaded with 320 runners minutes later, and the backfill matched BSP for every runner); "Races 28" included 12 Hong Kong and Japanese races, so GB/IRE was 16 races, 7 at Fakenham and 9 at Lingfield (AW). Both are fixed in the probe; see Phase 9.

