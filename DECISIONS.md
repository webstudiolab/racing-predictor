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
- **Prices from rpscrape cards.** At the pinned commit the racecard JSON has `forecasted_odds` (Racing Post's forecast SP, decimal), not live bookmaker odds. The `rpscrape_card` provider reads that field; it is the morning price and does not move during the day, so live refreshes add nothing unless The Racing API provides prices. This is stated on the dashboard banner as "forecast prices only".
- **CSV safety.** rpscrape writes CSV by joining with commas but strips commas from all text fields; any race with a row of the wrong width is dropped whole and logged.
- **Off times.** Results give `off` as HH:MM from `raceDatetime`; times with an hour below 10 are treated as pm (Racing Post 12 hour display). Unverified against live output because Probe A could not run.

## Storage and schema

- `date` columns are stored as timestamp (midnight) rather than a separate date type, so DuckDB, pandas and pyarrow agree.
- Canonical columns are defined once in `racepred/schema.py` (not in the spec layout) and every writer conforms to them.
- EUR prize money is converted at 0.85 GBP per EUR (spec 6.2), only when the scraped value carries a € sign.

## Workflows

- **workflow_dispatch passes `--force`** (owner's instruction): every workflow command adds `--force` when `github.event_name == 'workflow_dispatch'`, so manual runs skip the clock gate. `backfill-chunk` accepts `--force` (it has no gate) so the rule is uniform.
