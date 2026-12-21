"""Command line interface (spec section 12). `--force` skips the clock gate."""

from __future__ import annotations

import datetime as dt
import json
from typing import Annotated

import typer

from racepred.config import load_dotenv

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Racing Predictor")


def _storage():
    from racepred.storage import get_storage

    return get_storage()


def _date(s: str | None) -> dt.date | None:
    return dt.date.fromisoformat(s) if s else None


@app.callback()
def _main() -> None:
    load_dotenv()
    from racepred.storage import StorageConfigError, require_r2_in_actions

    # Before any job runs, so a run with a missing secret makes no Racing Post request.
    try:
        require_r2_in_actions()
    except StorageConfigError as e:
        typer.echo(f"::error title=R2 storage::{e}", err=True)
        raise typer.Exit(code=1) from None


@app.command()
def probe() -> None:
    """Run the build probes (13.1) and write results to DECISIONS.md and state/sources.json."""
    from racepred.sources.probe import run_probes

    for line in run_probes(_storage()):
        typer.echo(line)


@app.command()
def daily(
    force: Annotated[bool, typer.Option("--force", help="Skip the clock gate")] = False,
    date: Annotated[str | None, typer.Option("--date", help="YYYY-MM-DD")] = None,
) -> None:
    """Ingest results, settle, ingest cards, build features, predict (11.3)."""
    from racepred.pipeline.jobs import run_daily

    typer.echo(json.dumps(run_daily(_storage(), force=force, date=_date(date)), default=str))


@app.command("refresh-prices")
def refresh_prices(force: Annotated[bool, typer.Option("--force")] = False) -> None:
    """Fetch prices for races starting soon and re-predict them."""
    from racepred.pipeline.refresh_prices import run_refresh

    typer.echo(json.dumps(run_refresh(_storage(), force=force), default=str))


@app.command("backfill-chunk")
def backfill_chunk(
    force: Annotated[
        bool,
        typer.Option(
            "--force", help="Skip the gap between runs (workflow_dispatch); never lifts a block pause"
        ),
    ] = False,
    max_minutes: Annotated[float | None, typer.Option("--max-minutes")] = None,
) -> None:
    """Scrape the next days of history (at most backfill.days_per_run, newest month first), resumable.

    --force skips the gap between runs, never a block pause."""
    from racepred.pipeline.backfill import run_backfill_chunk

    typer.echo(json.dumps(run_backfill_chunk(_storage(), max_minutes=max_minutes, force=force), default=str))


@app.command("reparse")
def reparse(
    start: Annotated[str, typer.Option("--start")],
    end: Annotated[str, typer.Option("--end")],
) -> None:
    """Rebuild clean tables from stored raw results after a parser fix (no network)."""
    import datetime as dt

    from racepred.pipeline.ingest_results import reparse_results

    typer.echo(
        json.dumps(reparse_results(_storage(), dt.date.fromisoformat(start), dt.date.fromisoformat(end)))
    )


@app.command("backfill-range")
def backfill_range(
    start: Annotated[str, typer.Option("--start")],
    end: Annotated[str, typer.Option("--end")],
) -> None:
    """Manual backfill of a date range (inclusive)."""
    from racepred.pipeline.backfill import run_backfill_range

    typer.echo(
        json.dumps(
            run_backfill_range(_storage(), dt.date.fromisoformat(start), dt.date.fromisoformat(end)),
            default=str,
        )
    )


@app.command()
def retrain(
    full: Annotated[bool, typer.Option("--full")] = False,
    force: Annotated[bool, typer.Option("--force")] = False,
    provisional: Annotated[
        bool, typer.Option("--provisional", help="Train a provisional model on the history available")
    ] = False,
) -> None:
    """Rebuild features, walk forward, fit Stage A and B, apply the replacement rule."""
    from racepred.pipeline.jobs import run_retrain

    typer.echo(
        json.dumps(run_retrain(_storage(), full=full, force=force, provisional=provisional), default=str)
    )


@app.command()
def predict(date: Annotated[str, typer.Option("--date")]) -> None:
    """Predict a past or present date with the current models."""
    from racepred.pipeline.jobs import run_predict_date

    typer.echo(json.dumps(run_predict_date(_storage(), dt.date.fromisoformat(date)), default=str))


@app.command()
def tick() -> None:
    """Mac mode: daily, refresh-prices, retrain, then one 10 minute backfill chunk, each only if due."""
    from racepred.pipeline.jobs import run_tick

    typer.echo(json.dumps(run_tick(_storage()), default=str))


@app.command("price-timing")
def price_timing(
    start: Annotated[str | None, typer.Option("--start", help="YYYY-MM-DD")] = None,
    end: Annotated[str | None, typer.Option("--end", help="YYYY-MM-DD")] = None,
) -> None:
    """Price moves from the morning card to the off, and value flag profit at each price."""
    from racepred.predict.price_timing import format_report, price_timing_report

    for line in format_report(price_timing_report(_storage(), _date(start), _date(end))):
        typer.echo(line)


@app.command()
def status() -> None:
    """Print source status, last runs, backfill progress and bucket size."""
    from racepred.status import status_summary

    typer.echo(json.dumps(status_summary(_storage()), indent=2, default=str))


if __name__ == "__main__":
    app()
