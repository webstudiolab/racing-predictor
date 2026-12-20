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

## Phase 9 local acceptance run (2026-12-20)

**Live scraping did not run.** The first live Racing Post scrape (Probe A) was refused by this session's permission check, so Probes A and C and the real backfill have not run yet. The acceptance run below used the synthetic scraper (`RACEPRED_SOURCE=fake`, rpscrape's exact CSV and racecard formats) in a scratch data folder. Its log loss numbers say the pipeline works end to end; they say nothing about real racing.

- `backfill-range 2026-09-01..2026-11-30` (GB and IRE): 3,324 races, 31,820 runners, no failures, 17.7 s in total (synthetic, so the per day time of 0.18 s is not a scraping time). Plus 2026-12-01..19 for the prediction check.
- `retrain --provisional`: 22 s. Both codes chose the conditional logit over LightGBM on out of sample log loss.
  - flat: clogit 1.7746 vs gbm 1.8487; Stage B α 0.42, β 0.54; over 428 test races Stage B 1.7446 vs market 1.7571 vs model alone 1.7840.
  - jumps: clogit 1.7409 vs gbm 1.7660; Stage B α 0.41, β 0.63; over 270 test races Stage B 1.6975 vs market 1.7236 vs model alone 1.7482.
  - Health amber (provisional).
- `predict --date 2026-12-18`: 250 runners in 26 GB races; largest |Σ p_final − 1| = 1.2e-7; fair odds = 1/p_final; 32 value flags, all meeting every 9.5 rule. Paper bets settled: 7 won, 25 lost (prices on a past date are SP, so price and SP profit are equal). The provisional model's training window included this date, so it is a pipeline check, not a back test.
- Dashboard: `streamlit run app/Home.py` served all seven pages (HTTP 200), and Streamlit AppTest ran every page against this data with no exceptions.
- `daily --force --date X` twice: identical stored tables (`tests/test_end_to_end.py`).

**Expected full backfill time (estimate, not measured).** rpscrape waits 2.5 s plus 0 to 1.5 s jitter between requests; a GB plus IRE day needs about 2 listing pages and one page per race (about 40 to 55 races), so roughly 45 requests at about 3.75 s, or about 2.8 minutes per day. 2015-01-01 to 2026-11-30 is about 4,350 days, so about 200 hours of scraping. The backfill workflow runs back to back in 300 minute chunks, so expect about 8 to 9 days. Replace this with the measured figure after the first real `backfill-range`.
