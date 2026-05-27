from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated

import pandas as pd
import typer
from rich.console import Console
from rich.table import Table

from main_wave_selector.data.cache import ParquetCache
from main_wave_selector.data.provider import AkShareProvider
from main_wave_selector.data.repository import MarketDataRepository
from main_wave_selector.selection.backtest import ShortTermBacktestConfig, backtest_short_term
from main_wave_selector.selection.main_wave import MainWaveConfig, select_main_wave
from main_wave_selector.selection.short_term import ShortTermConfig, select_short_term
from main_wave_selector.selection.universe import filter_main_board

app = typer.Typer(help="A-share main-wave selector toolkit.")
fetch_app = typer.Typer(help="Fetch A-share market data.")
select_app = typer.Typer(help="Select A-share candidates.")
backtest_app = typer.Typer(help="Backtest trading strategies.")
app.add_typer(fetch_app, name="fetch")
app.add_typer(select_app, name="select")
app.add_typer(backtest_app, name="backtest")
console = Console()
DEFAULT_FETCH_WORKERS = min(8, os.cpu_count() or 4)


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
    workers: Annotated[int, typer.Option("--workers", "-w", help="Concurrent daily fetch workers")] = DEFAULT_FETCH_WORKERS,
) -> None:
    """Fetch daily bars for one or more A-share symbols."""
    if not symbols:
        raise typer.BadParameter("At least one --symbol is required.")
    end_date = end or date.today().strftime("%Y%m%d")
    start_date = start or (date.today() - timedelta(days=365)).strftime("%Y%m%d")
    if adjust not in {"qfq", "hfq", "none"}:
        raise typer.BadParameter("--adjust must be one of: qfq, hfq, none")

    repository = _repository(refresh_cache=refresh_cache, no_cache=no_cache, no_proxy=no_proxy)
    frames, failures = _fetch_daily_frames(
        repository=repository,
        symbols=symbols,
        start_date=start_date,
        end_date=end_date,
        adjust=adjust,
        workers=workers,
    )
    if failures:
        failed_symbols = ", ".join(symbol for symbol, _ in failures)
        raise RuntimeError(f"Failed to fetch daily bars for: {failed_symbols}")
    frame = pd.concat(frames, ignore_index=True)
    output_path = output_dir / "daily" / adjust / f"{start_date}_{end_date}.parquet"
    _write_parquet(output_path, frame)
    console.print(f"Fetched {len(frame)} daily rows for {len(symbols)} symbols with {min(workers, len(symbols))} workers -> {output_path}")


@fetch_app.command("main-board-daily")
def fetch_main_board_daily(
    start: Annotated[str | None, typer.Option("--start", help="YYYYMMDD")] = None,
    end: Annotated[str | None, typer.Option("--end", help="YYYYMMDD")] = None,
    adjust: Annotated[str, typer.Option("--adjust", help="qfq, hfq, or none")] = "qfq",
    output_dir: Annotated[Path, typer.Option("--output-dir")] = Path("data/raw"),
    spot_file: Annotated[Path | None, typer.Option("--spot-file")] = None,
    limit: Annotated[int | None, typer.Option("--limit", help="Fetch first N symbols for smoke tests")] = None,
    refresh_cache: Annotated[bool, typer.Option("--refresh-cache")] = False,
    no_cache: Annotated[bool, typer.Option("--no-cache")] = False,
    no_proxy: Annotated[bool, typer.Option("--no-proxy")] = False,
    workers: Annotated[int, typer.Option("--workers", "-w", help="Concurrent daily fetch workers")] = DEFAULT_FETCH_WORKERS,
) -> None:
    """Fetch daily bars for all currently listed main-board A-share stocks."""
    end_date = end or date.today().strftime("%Y%m%d")
    start_date = start or (date.today() - timedelta(days=365)).strftime("%Y%m%d")
    if adjust not in {"qfq", "hfq", "none"}:
        raise typer.BadParameter("--adjust must be one of: qfq, hfq, none")

    repository = _repository(refresh_cache=refresh_cache, no_cache=no_cache, no_proxy=no_proxy)
    spot = pd.read_parquet(spot_file) if spot_file else repository.get_a_share_spot(date.today())
    main_board = filter_main_board(spot).sort_values("symbol").reset_index(drop=True)
    if limit is not None:
        main_board = main_board.head(limit)
    symbols = main_board["symbol"].tolist()
    if not symbols:
        raise typer.BadParameter("No main-board symbols found from spot data.")

    names_by_symbol = dict(zip(main_board["symbol"], main_board["name"], strict=False)) if "name" in main_board.columns else None
    resolved_workers = _resolve_workers(workers, len(symbols))
    with console.status(f"Fetching daily bars for {len(symbols)} main-board symbols with {resolved_workers} workers..."):
        frames, failures = _fetch_daily_frames(
            repository=repository,
            symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            adjust=adjust,
            workers=workers,
            names_by_symbol=names_by_symbol,
            progress_every=100,
        )

    if not frames:
        raise RuntimeError("No daily data was fetched.")

    frame = pd.concat(frames, ignore_index=True)
    output_path = output_dir / "daily" / adjust / f"main_board_{start_date}_{end_date}.parquet"
    _write_parquet(output_path, frame)
    spot_output_path = output_dir / "spot" / f"{date.today().isoformat()}_main_board.parquet"
    _write_parquet(spot_output_path, main_board)
    console.print(f"Fetched {len(frame)} daily rows for {len(frames)} symbols with {resolved_workers} workers -> {output_path}")
    console.print(f"Main-board universe: {len(main_board)} symbols -> {spot_output_path}")
    if failures:
        failure_path = output_dir / "daily" / adjust / f"main_board_{start_date}_{end_date}_failures.csv"
        pd.DataFrame(failures, columns=["symbol", "error"]).to_csv(failure_path, index=False)
        console.print(f"[yellow]Failed {len(failures)} symbols[/yellow] -> {failure_path}")


@select_app.command("main-wave")
def select_main_wave_command(
    daily_file: Annotated[Path | None, typer.Option("--daily-file")] = None,
    spot_file: Annotated[Path | None, typer.Option("--spot-file")] = None,
    output: Annotated[Path, typer.Option("--output")] = Path("reports/candidates/main_wave.csv"),
    top: Annotated[int, typer.Option("--top")] = 50,
    min_return_20d: Annotated[float, typer.Option("--min-return-20d")] = 10.0,
    min_return_60d: Annotated[float, typer.Option("--min-return-60d")] = 15.0,
    min_close_to_high_120: Annotated[float, typer.Option("--min-close-to-high-120")] = 0.9,
    min_avg_amount_20d: Annotated[float, typer.Option("--min-avg-amount-20d")] = 0.0,
) -> None:
    """Select main-board stocks that look like main-wave candidates."""
    daily_path = daily_file or _latest_file("data/raw/daily/**/*.parquet")
    daily = pd.read_parquet(daily_path)
    spot = None
    if spot_file is not None:
        spot = pd.read_parquet(spot_file)
    else:
        try:
            spot = pd.read_parquet(_latest_file("data/raw/spot/*.parquet"))
        except FileNotFoundError:
            spot = None

    config = MainWaveConfig(
        min_return_20d=min_return_20d,
        min_return_60d=min_return_60d,
        min_close_to_high_120=min_close_to_high_120,
        min_avg_amount_20d=min_avg_amount_20d,
    )
    candidates = select_main_wave(daily, spot=spot, config=config).head(top)
    output.parent.mkdir(parents=True, exist_ok=True)
    candidates.to_csv(output, index=False)

    console.print(f"Daily data: {daily_path}")
    console.print(f"Selected {len(candidates)} candidates -> {output}")
    _print_candidates(candidates)


@select_app.command("short-term")
def select_short_term_command(
    daily_file: Annotated[Path | None, typer.Option("--daily-file")] = None,
    spot_file: Annotated[Path | None, typer.Option("--spot-file")] = None,
    output: Annotated[Path, typer.Option("--output")] = Path("reports/candidates/short_term.csv"),
    top: Annotated[int, typer.Option("--top")] = 3,
    min_return_20d: Annotated[float, typer.Option("--min-return-20d")] = 10.0,
    max_return_20d: Annotated[float, typer.Option("--max-return-20d")] = 30.0,
    min_return_60d: Annotated[float, typer.Option("--min-return-60d")] = 15.0,
    max_signal_day_return: Annotated[float, typer.Option("--max-signal-day-return")] = 5.0,
    min_close_to_high_120: Annotated[float, typer.Option("--min-close-to-high-120")] = 0.9,
    min_avg_amount_20d: Annotated[float, typer.Option("--min-avg-amount-20d")] = 0.0,
) -> None:
    """Select high-win-rate short-term candidates for next-day small red-open execution."""
    daily_path = daily_file or _latest_file("data/raw/daily/**/*.parquet")
    daily = pd.read_parquet(daily_path)
    spot = None
    if spot_file is not None:
        spot = pd.read_parquet(spot_file)
    else:
        try:
            spot = pd.read_parquet(_latest_file("data/raw/spot/*.parquet"))
        except FileNotFoundError:
            spot = None

    config = ShortTermConfig(
        min_return_20d=min_return_20d,
        max_return_20d=max_return_20d,
        min_return_60d=min_return_60d,
        max_signal_day_return=max_signal_day_return,
        min_close_to_high_120=min_close_to_high_120,
        min_avg_amount_20d=min_avg_amount_20d,
    )
    candidates = select_short_term(daily, spot=spot, config=config).head(top)
    output.parent.mkdir(parents=True, exist_ok=True)
    candidates.to_csv(output, index=False)

    console.print(f"Daily data: {daily_path}")
    console.print(f"Selected {len(candidates)} short-term candidates -> {output}")
    console.print(
        "执行规则：次日仅在 0% < 开盘涨幅 <= 0.5% 时买入；"
        "T+2 开盘若盈利则卖出，否则 T+4 收盘卖出。"
    )
    _print_candidates(candidates)


@backtest_app.command("short-term")
def backtest_short_term_command(
    daily_file: Annotated[Path | None, typer.Option("--daily-file")] = None,
    spot_file: Annotated[Path | None, typer.Option("--spot-file")] = None,
    output: Annotated[Path, typer.Option("--output")] = Path("reports/backtests/short_term_trades.csv"),
    top: Annotated[int, typer.Option("--top")] = 3,
    max_open_gap: Annotated[float, typer.Option("--max-open-gap")] = 0.5,
    min_return_20d: Annotated[float, typer.Option("--min-return-20d")] = 10.0,
    max_return_20d: Annotated[float, typer.Option("--max-return-20d")] = 30.0,
    min_return_60d: Annotated[float, typer.Option("--min-return-60d")] = 15.0,
    max_signal_day_return: Annotated[float, typer.Option("--max-signal-day-return")] = 5.0,
    min_close_to_high_120: Annotated[float, typer.Option("--min-close-to-high-120")] = 0.9,
    min_avg_amount_20d: Annotated[float, typer.Option("--min-avg-amount-20d")] = 0.0,
) -> None:
    """Backtest the short-term strategy using next-day tiny red-open entries."""
    daily_path = daily_file or _latest_file("data/raw/daily/**/*.parquet")
    daily = pd.read_parquet(daily_path)
    spot = None
    if spot_file is not None:
        spot = pd.read_parquet(spot_file)
    else:
        try:
            spot = pd.read_parquet(_latest_file("data/raw/spot/*.parquet"))
        except FileNotFoundError:
            spot = None

    trades, summary = backtest_short_term(
        daily,
        spot=spot,
        strategy_config=ShortTermConfig(
            min_return_20d=min_return_20d,
            max_return_20d=max_return_20d,
            min_return_60d=min_return_60d,
            max_signal_day_return=max_signal_day_return,
            min_close_to_high_120=min_close_to_high_120,
            min_avg_amount_20d=min_avg_amount_20d,
        ),
        backtest_config=ShortTermBacktestConfig(max_open_gap=max_open_gap, top=top),
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    trades.to_csv(output, index=False)

    console.print(f"日线数据：{daily_path}")
    console.print(f"回测交易明细：{output}")
    _print_summary(summary)


def _repository(refresh_cache: bool, no_cache: bool, no_proxy: bool) -> MarketDataRepository:
    return MarketDataRepository(
        provider=AkShareProvider(use_env_proxy=not no_proxy),
        cache=ParquetCache(),
        cache_enabled=not no_cache,
        refresh_cache=refresh_cache,
    )


def _fetch_daily_frames(
    repository: MarketDataRepository,
    symbols: list[str],
    start_date: str,
    end_date: str,
    adjust: str,
    workers: int,
    names_by_symbol: dict[str, str] | None = None,
    progress_every: int | None = None,
) -> tuple[list[pd.DataFrame], list[tuple[str, str]]]:
    resolved_workers = _resolve_workers(workers, len(symbols))
    results: dict[str, pd.DataFrame] = {}
    failures: list[tuple[str, str]] = []

    if resolved_workers == 1:
        for index, symbol in enumerate(symbols, start=1):
            try:
                results[symbol] = _fetch_one_daily(repository, symbol, start_date, end_date, adjust, names_by_symbol)
            except Exception as exc:
                failures.append((symbol, str(exc)))
            _print_fetch_progress(index, len(symbols), len(failures), progress_every)
    else:
        with ThreadPoolExecutor(max_workers=resolved_workers) as executor:
            futures = {
                executor.submit(_fetch_one_daily, repository, symbol, start_date, end_date, adjust, names_by_symbol): symbol
                for symbol in symbols
            }
            for index, future in enumerate(as_completed(futures), start=1):
                symbol = futures[future]
                try:
                    results[symbol] = future.result()
                except Exception as exc:
                    failures.append((symbol, str(exc)))
                _print_fetch_progress(index, len(symbols), len(failures), progress_every)

    frames = [results[symbol] for symbol in symbols if symbol in results]
    return frames, failures


def _fetch_one_daily(
    repository: MarketDataRepository,
    symbol: str,
    start_date: str,
    end_date: str,
    adjust: str,
    names_by_symbol: dict[str, str] | None,
) -> pd.DataFrame:
    bars = repository.get_daily_bars(symbol, start_date, end_date, adjust)
    if names_by_symbol is not None and "name" not in bars.columns and symbol in names_by_symbol:
        bars["name"] = names_by_symbol[symbol]
    return bars


def _resolve_workers(workers: int, item_count: int) -> int:
    if workers < 1:
        raise typer.BadParameter("--workers must be at least 1")
    return max(1, min(workers, item_count))


def _print_fetch_progress(index: int, total: int, failure_count: int, progress_every: int | None) -> None:
    if progress_every is not None and (index % progress_every == 0 or index == total):
        console.print(f"Fetched {index}/{total} symbols, failures={failure_count}")


def _write_parquet(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)


def _latest_file(pattern: str) -> Path:
    files = sorted(Path().glob(pattern), key=lambda path: path.stat().st_mtime, reverse=True)
    if not files:
        raise FileNotFoundError(f"No files found for pattern: {pattern}")
    return files[0]


def _print_candidates(candidates: pd.DataFrame) -> None:
    table = Table(show_header=True, header_style="bold")
    for column in [
        "symbol",
        "name",
        "close",
        "score",
        "signal_day_return",
        "return_20d",
        "return_60d",
        "close_to_high_120",
    ]:
        if column not in candidates.columns and column == "signal_day_return":
            continue
        table.add_column(column)
    for _, row in candidates.head(20).iterrows():
        values = [
            str(row.get("symbol", "")),
            str(row.get("name", "")) if pd.notna(row.get("name", "")) else "",
            _fmt(row.get("close")),
            _fmt(row.get("score")),
        ]
        if "signal_day_return" in candidates.columns:
            values.append(_fmt(row.get("signal_day_return")))
        values.extend(
            [
                _fmt(row.get("return_20d")),
                _fmt(row.get("return_60d")),
                _fmt(row.get("close_to_high_120")),
            ]
        )
        table.add_row(*values)
    console.print(table)


def _print_summary(summary: pd.Series) -> None:
    labels = {
        "trades": "交易笔数",
        "signal_days": "有交易的信号日",
        "win_rate_pct": "单笔胜率(%)",
        "avg_return_pct": "单笔平均收益(%)",
        "median_return_pct": "单笔收益中位数(%)",
        "basket_win_rate_pct": "日篮子胜率(%)",
        "basket_avg_return_pct": "日篮子平均收益(%)",
        "worst_return_pct": "最大单笔亏损(%)",
        "best_return_pct": "最大单笔收益(%)",
    }
    table = Table(show_header=True, header_style="bold")
    table.add_column("指标")
    table.add_column("数值")
    for metric, value in summary.items():
        table.add_row(labels.get(str(metric), str(metric)), _fmt(value))
    console.print(table)


def _fmt(value: object) -> str:
    if pd.isna(value):
        return ""
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


if __name__ == "__main__":
    app()
