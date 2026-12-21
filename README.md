# Racing Predictor

A personal system that collects UK and Irish horse racing results, works out each GB runner's chance of winning, compares it with the price, records value bets as paper bets, and shows it all on a private Streamlit dashboard.

- Specification: [SPEC.md](SPEC.md)
- One-off setup: [SETUP.md](SETUP.md)
- Build decisions and probe results: [DECISIONS.md](DECISIONS.md)

## Commands
`python -m racepred.cli <command>`: `probe`, `daily [--force] [--date]`, `refresh-prices [--force]`, `backfill-chunk`, `backfill-range --start --end`, `reparse --start --end`, `retrain [--full] [--force] [--provisional]`, `predict --date`, `price-timing [--start] [--end]`, `tick`, `status`.

## Development
```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest -q
```
Tests run in local storage mode with the synthetic scraper. They don't need credentials or network access.
