from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Annotated

import pandas as pd
import typer
from rich.console import Console

from main_wave_selector.data.cache import ParquetCache
from main_wave_selector.data.provider import AkShareProvider
from main_wave_selector.data.repository import MarketDataRepository

app = typer.Typer(help="A-share main-wave selector toolkit.")
fetch_app = typer.Typer(help="Fetch A-share market data.")
app.add_typer(fetch_app, name="fetch")
console = Console()


@fetch_app.command("spot")
def fetch_spot(
    output_dir: Annotated[Path, typer.Option("--output-dir")] = Path("data/raw"),
    refresh_cache: Annotated[bool, typer.Option("--refresh-cache")] = False,
    no_cache: Annotated[bool, typer.Option("--no-cache")] = False,
    no_proxy: Annotated[bool, typer.Option("--no-proxy")] = False,
) -> None:
    """Fetch current A-share spot quotes."""
    today = date.today()
    repository = _repository(refresh_cache=refresh_cache, no_cache=no_cache, no_proxy=no_proxy)
    frame = repository.get_a_share_spot(today)
    output_path = output_dir / "spot" / f"{today.isoformat()}.parquet"
    _write_parquet(output_path, frame)
    console.print(f"Fetched {len(frame)} spot rows -> {output_path}")


@fetch_app.command("daily")
def fetch_daily(
    symbols: Annotated[list[str], typer.Option("--symbol", "-s", help="A-share code, e.g. 600519")] = [],
    start: Annotated[str | None, typer.Option("--start", help="YYYYMMDD")] = None,
    end: Annotated[str | None, typer.Option("--end", help="YYYYMMDD")] = None,
    adjust: Annotated[str, typer.Option("--adjust", help="qfq, hfq, or none")] = "qfq",
    output_dir: Annotated[Path, typer.Option("--output-dir")] = Path("data/raw"),
    refresh_cache: Annotated[bool, typer.Option("--refresh-cache")] = False,
    no_cache: Annotated[bool, typer.Option("--no-cache")] = False,
    no_proxy: Annotated[bool, typer.Option("--no-proxy")] = False,
) -> None:
    """Fetch daily bars for one or more A-share symbols."""
    if not symbols:
        raise typer.BadParameter("At least one --symbol is required.")
    end_date = end or date.today().strftime("%Y%m%d")
    start_date = start or (date.today() - timedelta(days=365)).strftime("%Y%m%d")
    if adjust not in {"qfq", "hfq", "none"}:
        raise typer.BadParameter("--adjust must be one of: qfq, hfq, none")

    repository = _repository(refresh_cache=refresh_cache, no_cache=no_cache, no_proxy=no_proxy)
    frames = [repository.get_daily_bars(symbol, start_date, end_date, adjust) for symbol in symbols]
    frame = pd.concat(frames, ignore_index=True)
    output_path = output_dir / "daily" / adjust / f"{start_date}_{end_date}.parquet"
    _write_parquet(output_path, frame)
    console.print(f"Fetched {len(frame)} daily rows for {len(symbols)} symbols -> {output_path}")


def _repository(refresh_cache: bool, no_cache: bool, no_proxy: bool) -> MarketDataRepository:
    return MarketDataRepository(
        provider=AkShareProvider(use_env_proxy=not no_proxy),
        cache=ParquetCache(),
        cache_enabled=not no_cache,
        refresh_cache=refresh_cache,
    )


def _write_parquet(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)


if __name__ == "__main__":
    app()
