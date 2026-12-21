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
- **No local storage in GitHub Actions.** When `GITHUB_ACTIONS=true`, `get_storage` always returns R2. If `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` or `R2_BUCKET` is missing or empty, it raises an error naming each missing one. GitHub passes an unset secret as an empty string, so empty counts as missing. `STORAGE_BACKEND=local` is also refused there. The CLI runs this check in its startup hook, before any command, so a misconfigured job exits with code 1 and a `::error` annotation before any Racing Post request. Before, a missing secret silently stored everything on the runner's disk, and it was lost when the job ended. pytest removes `GITHUB_ACTIONS` from its environment so CI tests behave like local ones; the new tests set it themselves.
- **Tests never use real storage.** `tests/conftest.py` sets `STORAGE_BACKEND=local`, points `RACEPRED_DATA_DIR` at a new temporary folder (deleted at the end), takes the R2 keys out of the environment and sets `RACEPRED_NO_DOTENV=1`, which makes `load_dotenv` (CLI and dashboard) do nothing, whatever `.env` or the shell says. The R2 storage tests run only with `RUN_R2_TESTS=1`, using the keys kept aside from the shell or `.env`, under `pytest-racepred/<run>/` (`R2_TEST_PREFIX` to change), and delete everything under that folder afterwards. Added after a `.env` with R2 keys made the R2 tests run against the real bucket on 2026-12-21.

## Workflows

- **workflow_dispatch passes `--force`** (owner's instruction): every workflow has a boolean `force` input, default `true`, and adds `--force` when it is not false, so manual runs from the Actions tab skip the clock gate. The Cloudflare Worker also uses workflow_dispatch but sends `force: false`, so its runs keep the Python clock gates as a second check (owner's instruction for the Worker). `backfill-chunk --force` skips the 2 hour gap between backfill runs; it never lifts a block pause.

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
- **Half life and shrinkage k** are chosen once, on 2023 (the first test year since history was cut to 2021) with the conditional logit, during the first full retrain; stored in `state/feature_params.json` and reused. Until then the config defaults (180 days, k = 20) are used.
- **Stage B** is fitted on out of sample predictions from races where every runner had an SP; at prediction time a runner with no captured price uses its own p_model in place of q.
- **Provisional mode** (`retrain --provisional`, automatically from `daily` once 6 months exist and no model does, and at every weekly retrain until the backfill is done) uses one split: train on the first 75% of dates, test on the last 25%. Health is forced to amber.
- **Replacement rule** compares the new model's out of sample Stage B log loss with the current model card's figure; a provisional model is always replaced, by a full one or by a newer provisional one (see below).
- **Dashboard "Model %"** shows p_final (the Stage B probability), consistent with fair odds and EV; Stage A's p_model is stored in predictions.

## Jobs and idempotency

- The morning run's `created_utc` and the morning price snapshot's `captured_utc` are the nominal run time (08:00 London on the race date), so re-running `daily --force --date X` writes identical tables (tested). Refresh runs use the real time.
- Daily runs for a past date are logged as job `daily-date`, so they never satisfy the gate for today's real daily run.
- After predicting, `daily` settles the target date too, so a past date replay settles its paper bets in the first run and the second run changes nothing.
- Probe F runs inside `daily` on GitHub Actions the first time it is started manually with `--force`, and writes to `state/sources.json` and `state/probe_f.md.gz`.

## Lighter scraping plan (2026-12-21)

Racing Post blocked bulk scraping (HTTP 406 after 7 days of backfill, Phase 9 below), so the plan asks for less. SPEC.md and config.yaml are updated to match.

- **History** starts 2021-01-01 (was 2015) and training 2022-01-01 (was 2016). 2021 warms up the rolling features. The walk forward's first test quarter moves from 2021Q1 to 2023Q1, so half life and k are chosen on 2023 with one year of training before it.
- **Backfill: at most 2 days per run** (`backfill.days_per_run`), newest month first. A run that ends a month carries on into the previous one, so each run does 2 days. Mac mode's tick runs every 15 minutes, so a `min_hours_between_runs` gap of 2 hours (the backfill.yml schedule) keeps both modes at about 2 days every 2 hours. `--force` (workflow_dispatch) skips the gap. The run time limit is now 30 minutes and the workflow timeout 45.
  - Pace: 24 days a day, about 960 race pages a day in 12 bursts of about 80 requests (about 5 minutes each), against continuous scraping before. 2021-01-01 to 2026-11-30 is 2,160 days, so about 90 days with no pauses. Each pause adds a day. Predictions can start once 6 months exist, after about a week.
- **Block pause.** Any job that gets HTTP 406 or another block (403, 429, a challenge page, or three failures in a row) writes `paused_until_utc` = block time + 24 hours to `state/backfill.json`, with the reason and the blocked day. All backfill (chunks and `backfill-range`) refuses to start until then, even with `--force`, and the chunk resumes from the blocked day. A later block moves the end to 24 hours after it. Daily and price refreshes are not paused (spec 11.5: jobs keep trying), but a block in them still pauses the backfill. Backfill copies the stored pause fields whenever it saves state, so a pause written by another job during a run is kept.
- **No retry of a blocked request.** rpscrape retried a refused request up to 4 times in a run (`retries = 5`; its loop makes `retries - 1` attempts with backoff). racepred now writes `retries = 2`: one attempt per request, so a blocked request is next tried after the pause.
- **Price refresh: due races only.** rpscrape's racecards.py command line can only fetch a whole day, so every refresh fetched the meetings list plus every race worldwide (on 20 December, 28 races including 12 in Hong Kong and Japan), even though only GB races due in the next 35 minutes are used. rpscrape's functions do allow fewer: `sources/rp_due_cards.py` runs rpscrape's own `get_meetings` and `scrape_racecards` with the meeting list cut to the due races, so it keeps rpscrape's client, pacing and parser. Profiles and stats stay off. Each refresh now reports `rp_requests` in its run row. The refresh stays every 15 minutes, since fetching only due races is possible.
  - Requests per refresh, counted by running rpscrape's own racecard functions against a stub client that counts URLs (`tests/test_rp_due_cards.py`; nothing sent to Racing Post): before, 1 + every race worldwide = **29** on 20 December; after, 1 + due races = **2 to 4** (1 to 3 races due, mean 2.2).
  - Requests per day, replaying the prices.yml schedule over real off times: 20 December (16 GB races, 19 refreshes with races due) **551 before, 60 after**. Saturday 5 September (46 GB, 8 IRE, 30 refreshes) **at least 1,650 before** (counting GB and IRE races only, since that day's foreign races are not known), **135 after**. Each GB race is now fetched 2 or 3 times as it passes through the 35 minute window.
- **Morning card: GB and IRE meetings only.** The 8am card in `daily` ran racecards.py for the whole day, every country. It now goes through the same helper with `--regions gb,ire` (the `regions_collect` setting): one meetings request plus one page per GB or IRE race, with rpscrape's own client, pacing and parser. rpscrape's own `--region` takes one country only, so the filter is applied to the meeting list in `rp_due_cards.py`, as its `get_meetings` does. The card run reports `rp_requests` in its run row note (`cards {...}`) and in the `rpscrape_card` source status; Probe C prints it too.
  - Requests for the morning card, counted the same way (`tests/test_rp_due_cards.py`, stub client): 20 December **29 before, 17 after** (1 + 16 GB races; the 12 Hong Kong and Japan races are no longer fetched). On a busy Saturday like 5 September it is 1 + 46 GB + 8 IRE = **55** after; the day's foreign races are not known, so the before figure is at least 55.
- **Provisional model from 6 months** (was 24). `model.provisional_min_months: 6`. Until the backfill is done, every weekly retrain (and a forced one) trains a new provisional model on all the history so far; below 6 months the retrain is skipped and its run row says why. "Backfill done" means `done: true` in `state/backfill.json`, or results that reach back to within a month of `history_start` (so a history loaded with `backfill-range` also counts). A newer provisional model always replaces the current provisional one: the log losses come from different 25% hold-outs, so comparing them would say little, and the newer one has seen more history. The first retrain after the backfill is done runs as `--full` and replaces the provisional model. Health stays forced to amber while a model is provisional (model card, predictions, Today and Model health pages). Every dashboard page shows the amber banner "Provisional model trained on N months of history. Value flags are not reliable yet.", with N the longest training span among the provisional model cards (new card field `history_months`; older cards fall back to train_start and train_end).
- **Data status page** shows days collected out of the total, the next day to scrape, the last run, the pace and the days to finish, and a red notice with the pause end, the blocked day and the block message while a pause is in force.

## Live price refresh off (2026-12-21)

Racing Post's forecast prices barely change during the day, so the live refresh is stopped to cut Racing Post requests. It used up to 135 a day on a busy Saturday.

- **`price_refresh_enabled: false`** (top level of `config.yaml`). `run_refresh`, which the CLI and Mac mode's tick both use, checks it first. When it is false, it records a skipped run ("price refresh disabled (price_refresh_enabled: false)") and returns before any scraper or provider is built. This holds even with `--force`, since a forced run should not bring back the requests that were switched off. The morning card (daily, 17 to 55 requests) is unchanged and still supplies the forecast price.
- **Worker:** `PRICES_ENABLED = false` in `worker/src/schedule.js`, so `prices.yml` is not dispatched. The window logic stays and is still tested with prices on. The Worker can't read `config.yaml`, so the switch has to be changed in both places; SETUP.md section 4a says so. The deployed Worker keeps dispatching prices until `npx wrangler deploy` is run again. Until then each dispatched run only records a skipped row.
- **Price timing without paper bets:** the Value and paper bets page now shows its filters and the Price timing section when there are no paper bets, with a note in place of the totals. With no bets in the data, the date range defaults to the last 90 days.
- **"Racing Post forecast" labels.** Card prices are labelled as the Racing Post forecast wherever prices appear: Today and Race tables, paper bet totals and chart, the bets table and the Price timing morning price. A column is headed "Price (Racing Post forecast)" only when every price in it came from the card. Otherwise a "Price from" column names each source, so SP on dates rebuilt from results is never called a forecast. To support this, paper bets gain a `price_source` column, taken from the final prediction. Bets written before this have it empty, and old files are read without it.

## Price timing figures (2026-12-21)

- **One module, two views.** `racepred/predict/price_timing.py` computes the figures; the Value and paper bets page and `racepred price-timing [--start] [--end]` both call it.
- **Morning price** is the snapshot at the nominal daily time (08:00 London) with a card source. Cards rebuilt from results for past dates store SP as their morning price (source `results_sp`); they are left out, since comparing SP with SP says nothing.
- **Price path per runner:** the morning price, then every refresh snapshot captured before the off, ignoring non runners and prices of 1 or below. A change is any step where the price differs. The average change is the mean absolute relative step, over steps that changed. The move is last pre-off over morning, minus 1. Runners with no refresh before the off are not in these figures; the price refresh only covers GB races.
- **Profit comparison:** settled value flag paper bets only (void and pending are left out), at level 1 point stakes. The last pre-off price is the bet's own price; the paper bet comes from the last prediction before the off. The morning price comes from the runner's morning snapshot. Industry SP and Betfair SP come from settlement. BSP is before Betfair commission. Each row counts only bets that have that price, so the counts are shown; profit and ROI over the bets with all four prices are shown alongside for a like-for-like comparison.
- **Warning below 200 bets.** The figures are shown, with an amber warning that the comparison is mostly noise.
- **What to expect now:** the morning price and the refresh price both come from Racing Post's forecast SP on the racecard, which barely moves during the day (see Data source). Until a live price source exists, the price move figures will mostly show no change. On this Mac's local data the command reports 10 settled bets on 1 day and no morning card prices, because that day was rebuilt from results.

## Cloudflare Worker scheduler (2026-12-21)

GitHub's cron started scheduled jobs hours late, which made the 15 minute price refresh useless. `worker/` is a Cloudflare Worker that dispatches the workflows through the GitHub API.

- **One trigger, `7,22,37,52 * * * *`.** Cloudflare cron is UTC; the Worker converts each tick's scheduled time to Europe/London with `Intl`, so GMT and BST both work. The ticks are at :07, :22, :37 and :52 so that 08:07 is one of them.
- **What each tick dispatches:**
  - `daily` at 08:07 London.
  - `prices` on every tick between 10:00 and 22:30, so 50 ticks a day, 10:07 to 22:22. The window is copied from `racing_window_london`.
  - `backfill` at :37 past odd London hours. That is every 2 hours, 12 a day, and never at the same time as `daily`. Each GitHub run is a separate machine, so this keeps the morning card and a backfill from scraping at once.
  - `retrain` on Sunday at 22:07, with 23:07 as a retry. `is_retrain_due` allows one ok run a week.
- **force=false from the Worker** (see Workflows above), so `is_daily_due`, the racing window, the backfill gap and `is_retrain_due` all still apply.
- **Prices schedule removed; daily, backfill and retrain schedules kept** as a slow fallback. A late fallback run is turned away by the Python gate.
- **refresh-prices skips if an ok refresh started in the last 10 minutes** (`schedule.refresh_min_gap_minutes`), unless `--force`. Skipped runs do not count, so a refresh that found no races does not hold up the next one.
- **Backfill gap tolerance of 10 minutes** (`backfill.gap_tolerance_minutes`). A Worker dispatch exactly 2 hours after the last one can start a minute or two earlier than the last runner did, which would have read as 1 h 59 m and skipped every other run. Mac mode's 15 minute tick still waits the full 2 hours, because its 1 h 45 m tick is still too early.
- **Token:** the Worker secret `GITHUB_TOKEN`, never in the repository. Use a fine-grained personal access token limited to this repository, with **Actions: Read and write** and nothing else. A 204 response is success. Anything else is logged with `console.error`, with the status and the first 500 characters of GitHub's reply; the token is never logged. The repository and branch are plain variables in `wrangler.toml`.
- **Tests:** `worker/test/schedule.test.js`, run by Node's built-in test runner, needs no npm packages. It covers London time in winter and summer, one daily run at 08:07, 50 price ticks, 12 backfill ticks, retrain only on Sunday night, the request sent to GitHub, error logging, and that the token is never logged. CI runs it after pytest. `wrangler deploy --dry-run` builds it: 3.8 KiB.

## Phase 9 acceptance run on real data (2026-12-20)

Run on this Mac in local storage mode (`./data`), after `racepred probe` reached Racing Post.

**Racing Post blocked the backfill after 7 days.** `backfill-range --start 2026-09-01 --end 2026-11-30` (GB and IRE) saved 1 to 7 September, then every request from part way through 8 September got HTTP 406 (`PersistentBlockError: blocked (status 406) for 4 attempts`). This was a refusal by Racing Post, not our three-failure rule. It was not retried or worked around. So the three month run covers 7 days, not 91, and every figure below is from those 7 days.

- Rows: 277 races (GB 222, IRE 55), 2,589 runners. Race types after the fix below: 127 flat turf, 87 flat all-weather, 40 hurdle, 18 chase, 5 bumpers. BSP matched for 100% of runners.
- **Time per scraped day: 135 s mean** (median 135 s, 49 to 178 s) for a GB plus IRE day, about 40 races. That is below the 2.8 minute estimate. Measured: about 4,350 days x 135 s = about 163 hours, about 7 days of back to back 300 minute chunks, if Racing Post allows it. (Superseded: history now starts 2021 and backfill runs 2 days at a time; see "Lighter scraping plan".)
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

