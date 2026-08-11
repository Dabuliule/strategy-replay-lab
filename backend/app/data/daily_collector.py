from __future__ import annotations

import json
import logging
import os
import re
import threading
import time as time_module
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.core.config import Settings

logger = logging.getLogger(__name__)

CHINA_TIMEZONE = timezone(timedelta(hours=8))
SYNC_AFTER_CLOSE = time(15, 30)
MAIN_BOARD_PREFIXES = ("000", "001", "002", "003", "600", "601", "603", "605")
DAILY_SCHEMA_VERSION = 1
EASTMONEY_FAILURE_THRESHOLD = 5
EASTMONEY_COOLDOWN_SECONDS = 10 * 60
DAILY_COLUMNS = {
    "日期": "date",
    "股票代码": "symbol",
    "代码": "symbol",
    "开盘": "open",
    "收盘": "close",
    "最高": "high",
    "最低": "low",
    "成交量": "volume",
    "成交额": "amount",
    "振幅": "amplitude",
    "涨跌幅": "change_pct",
    "涨跌额": "change",
    "换手率": "turnover_rate",
    "turnover": "turnover_rate",
}
SPOT_COLUMNS = {
    "代码": "symbol",
    "名称": "name",
    "最新价": "price",
    "涨跌幅": "change_pct",
    "涨跌额": "change",
    "成交量": "volume",
    "成交额": "amount",
    "换手率": "turnover_rate",
    "市盈率-动态": "pe",
    "市净率": "pb",
}
DAILY_STORAGE_COLUMNS = [
    "date",
    "symbol",
    "open",
    "close",
    "high",
    "low",
    "volume",
    "amount",
    "amplitude",
    "change_pct",
    "change",
    "turnover_rate",
]
PRICE_COLUMNS = ("open", "close", "high", "low", "change")
_AKSHARE_PROGRESS_LOCK = threading.RLock()
_AKSHARE_PROGRESS_DISABLE_DEPTH = 0
_AKSHARE_PROGRESS_ORIGINALS: list[tuple[dict[str, object], object]] = []


@dataclass(frozen=True)
class DailySymbolResult:
    rows_added: int
    response_rows: int
    response_latest_date: date
    verified: bool
    outcome: str
    source: str = "unknown"


@contextmanager
def _akshare_progress_disabled(akshare: Any):
    """Temporarily replace Tencent's tqdm factory without racing worker threads."""

    global _AKSHARE_PROGRESS_DISABLE_DEPTH, _AKSHARE_PROGRESS_ORIGINALS

    with _AKSHARE_PROGRESS_LOCK:
        if _AKSHARE_PROGRESS_DISABLE_DEPTH == 0:
            _AKSHARE_PROGRESS_ORIGINALS = []
            target = getattr(akshare, "stock_zh_a_hist_tx", None)
            globals_ = getattr(target, "__globals__", None)
            if isinstance(globals_, dict):
                original = globals_.get("get_tqdm")
                if original is not None:
                    _AKSHARE_PROGRESS_ORIGINALS.append((globals_, original))
                    globals_["get_tqdm"] = _disabled_tqdm_factory
        _AKSHARE_PROGRESS_DISABLE_DEPTH += 1

    try:
        yield
    finally:
        with _AKSHARE_PROGRESS_LOCK:
            _AKSHARE_PROGRESS_DISABLE_DEPTH -= 1
            if _AKSHARE_PROGRESS_DISABLE_DEPTH == 0:
                for globals_, original in _AKSHARE_PROGRESS_ORIGINALS:
                    globals_["get_tqdm"] = original
                _AKSHARE_PROGRESS_ORIGINALS = []


def _disabled_tqdm_factory(*_args: object, **_kwargs: object):
    return lambda iterable, *args, **kwargs: iterable


class DailyCollector:
    """Keep the local forward-adjusted daily cache current using AKShare's free feed.

    The existing archive contains overlapping per-symbol ranges. New rows are written to one
    atomic live partition per symbol. A calendar overlap is fetched on every run because qfq
    history can shift after a corporate action. If the oldest overlap has shifted consistently,
    the live partition is expanded to contain the adjusted older history as well.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = settings.daily_root
        self.enabled = settings.daily_sync_enabled
        self.workers = settings.daily_sync_workers
        self.request_interval = settings.daily_sync_request_interval
        self.overlap_days = settings.daily_sync_overlap_days
        state_root = settings.research_db.parent
        self.state_path = state_root / "daily_collector_state.json"
        self.calendar_path = state_root / "trade_calendar.json"
        self._stop_event = threading.Event()
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._provider_health_lock = threading.Lock()
        self._inventory_lock = threading.Lock()
        self._next_request_at = 0.0
        self._eastmoney_consecutive_failures = 0
        self._eastmoney_circuit_open_until = 0.0
        self._eastmoney_probe_in_flight = False
        self._thread: threading.Thread | None = None
        self._snapshot_trade_status: dict[str, bool | None] = {}
        self._trade_calendar_updated_date: date | None = None
        self._trade_dates = self._load_trade_calendar()
        self._state = self._load_state()
        if self._state.get("status") == "running":
            self._state.update(
                status="interrupted",
                message="上一次日线更新随容器停止而中断，将从未覆盖证券继续补漏",
            )
        self._inventory_signature_value: tuple[int, int, int] | None = None
        self._inventory: dict[str, Any] = {}
        self._latest_by_symbol: dict[str, date] = {}
        self._live_revisions: dict[str, str] = {}
        self._refresh_inventory(force=True)
        self._persist_state()

    def start(self) -> None:
        if not self.enabled or (self._thread and self._thread.is_alive()):
            return
        self.root.mkdir(parents=True, exist_ok=True)
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._scheduler_loop,
            name="daily-qfq-collector",
            daemon=True,
        )
        self._thread.start()

    def shutdown(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

    def status(self, *, now: datetime | None = None) -> dict[str, Any]:
        current = now or datetime.now(CHINA_TIMEZONE)
        expected = self._target_date(current)
        with self._state_lock:
            state = deepcopy(self._state)
        # Thousands of partitions are changing during a full run. Keep serving the last
        # coherent inventory snapshot until the collector publishes its final forced scan.
        if state.get("status") != "running":
            self._refresh_inventory()
        with self._inventory_lock:
            inventory = dict(self._inventory)
            inventory_latest = dict(self._latest_by_symbol)
            live_revisions = dict(self._live_revisions)

        active_symbols, universe_date = self._active_universe()
        if universe_date is None and not active_symbols:
            active_symbols = sorted(inventory_latest)
        universe_stale = universe_date is None or universe_date < expected
        verified_raw = state.get("verifiedThroughBySymbol") or {}
        verified_revisions = state.get("verifiedPartitionBySymbol") or {}
        verified_by_symbol = {
            str(symbol): self._normalized_verified_date(value)
            for symbol, value in verified_raw.items()
            if isinstance(symbol, str)
            and self._valid_date_value(value)
            and verified_revisions.get(symbol) == live_revisions.get(symbol)
        }
        latest_by_symbol = {symbol: inventory_latest.get(symbol) for symbol in active_symbols}
        available_latest = [value for value in latest_by_symbol.values() if value is not None]
        effective_coverage = {
            symbol: self._maximum_date(
                latest_by_symbol.get(symbol), verified_by_symbol.get(symbol)
            )
            if latest_by_symbol.get(symbol) is not None
            else None
            for symbol in active_symbols
        }
        total = len(active_symbols)
        covered = sum(
            value is not None and value >= expected for value in effective_coverage.values()
        )
        coverage_pct = round(covered / total * 100, 2) if total else 0.0
        available_coverage = [value for value in effective_coverage.values() if value is not None]
        coverage_date = (
            min(available_coverage) if len(available_coverage) == total and total else None
        )
        if coverage_date is not None and universe_date is not None:
            coverage_date = min(coverage_date, universe_date)
        elif universe_date is None:
            coverage_date = None
        latest_date = max(available_latest) if available_latest else None
        complete = bool(
            total
            and covered == total
            and not universe_stale
            and coverage_date
            and coverage_date >= expected
        )
        stale = not complete

        if state.get("status") == "running":
            display_status = "running"
        elif not total:
            display_status = "missing"
        elif complete:
            display_status = "ready"
        elif state.get("status") == "failed":
            display_status = "failed"
        elif covered:
            display_status = "partial"
        else:
            display_status = "stale"

        if state.get("status") == "running":
            message = state.get("message") or "正在更新前复权日线"
        elif complete:
            message = f"全市场日线已共同覆盖至 {coverage_date.isoformat()}"
        elif universe_stale:
            message = (
                f"证券主表仅更新至 {universe_date.isoformat() if universe_date else '未知'}，"
                f"早于目标 {expected.isoformat()}，不能宣称全市场完整"
            )
        elif total:
            message = (
                f"目标 {expected.isoformat()}：已覆盖 {covered}/{total} 只；"
                f"全市场共同覆盖至 {coverage_date.isoformat() if coverage_date else '未知'}"
            )
        else:
            message = "未发现可用日线文件"

        return {
            "status": display_status,
            "enabled": self.enabled,
            "frequency": "1d",
            "adjust": "qfq",
            "schemaVersion": DAILY_SCHEMA_VERSION,
            "schemaColumns": list(DAILY_STORAGE_COLUMNS),
            "provider": "AKShare / 东方财富、新浪、腾讯免费前复权日线",
            "scope": "沪深主板日线收盘后全量补漏",
            "securities": total,
            "files": int(inventory.get("files") or 0),
            "rows": int(inventory.get("rows") or 0),
            "sizeBytes": int(inventory.get("sizeBytes") or 0),
            "latestDate": latest_date.isoformat() if latest_date else None,
            "expectedLatestDate": expected.isoformat(),
            "universeDate": universe_date.isoformat() if universe_date else None,
            "universeStale": universe_stale,
            "coverageDate": coverage_date.isoformat() if coverage_date else None,
            "coveredSecurities": covered,
            "verifiedSecurities": sum(symbol in verified_by_symbol for symbol in active_symbols),
            "totalSecurities": total,
            "coveragePct": coverage_pct,
            "complete": complete,
            "stale": stale,
            "runId": state.get("runId"),
            "startedAt": state.get("startedAt"),
            "finishedAt": state.get("finishedAt"),
            "nextRunAt": state.get("nextRunAt"),
            "targetDate": state.get("targetDate"),
            "processedSymbols": int(state.get("processedSymbols") or 0),
            "succeededSymbols": int(state.get("succeededSymbols") or 0),
            "failedSymbols": int(state.get("failedSymbols") or 0),
            "emptySymbols": int(state.get("emptySymbols") or 0),
            "ambiguousSymbols": int(state.get("ambiguousSymbols") or 0),
            "rowsAdded": int(state.get("rowsAdded") or 0),
            "providerCounts": dict(state.get("providerCounts") or {}),
            "failureSamples": list(state.get("failureSamples") or []),
            "message": message,
        }

    def run_once(self, *, force: bool = False, resume: bool = True) -> dict[str, Any]:
        if not self._run_lock.acquire(blocking=False):
            raise RuntimeError("日线更新任务已在运行")
        try:
            self._collect_all_symbols(force=force, resume=resume)
            return self.status()
        finally:
            self._run_lock.release()

    @contextmanager
    def ranking_snapshot_guard(self):
        """Prevent a daily partition swap during one ranking calculation."""

        acquired = self._run_lock.acquire(blocking=False)
        if not acquired:
            raise RuntimeError("日线正在更新，暂时不能生成排名")
        try:
            yield
        finally:
            self._run_lock.release()

    def _scheduler_loop(self) -> None:
        now = datetime.now(CHINA_TIMEZONE)
        if self._should_sync_on_start(now):
            try:
                self.run_once(resume=True)
            except Exception as error:
                logger.exception("daily startup sync failed")
                self._set_state(status="failed", message=f"启动补漏失败: {error}")
        next_run = self._next_close_run(datetime.now(CHINA_TIMEZONE))
        while not self._stop_event.is_set():
            self._set_state(nextRunAt=next_run.isoformat(timespec="seconds"))
            wait_seconds = max(
                0.0, (next_run - datetime.now(CHINA_TIMEZONE)).total_seconds()
            )
            if self._stop_event.wait(min(wait_seconds, 60.0)):
                return
            if datetime.now(CHINA_TIMEZONE) < next_run:
                continue
            try:
                self.run_once(resume=True)
            except RuntimeError as error:
                if "已在运行" in str(error):
                    next_run = datetime.now(CHINA_TIMEZONE) + timedelta(minutes=1)
                    self._set_state(
                        nextRunAt=next_run.isoformat(timespec="seconds"),
                        message="排名正在读取日线，自动更新将在1分钟后重试",
                    )
                    continue
                logger.exception("daily scheduled sync failed")
                self._set_state(status="failed", message=f"收盘更新失败: {error}")
            except Exception as error:
                logger.exception("daily scheduled sync failed")
                self._set_state(status="failed", message=f"收盘更新失败: {error}")
            next_run = self._next_close_run(datetime.now(CHINA_TIMEZONE))

    def _should_sync_on_start(self, now: datetime) -> bool:
        payload = self.status(now=now)
        return payload["stale"] or self._state.get("status") in {"failed", "interrupted"}

    @staticmethod
    def _expected_latest_date(now: datetime) -> date:
        local = now.astimezone(CHINA_TIMEZONE)
        candidate = local.date()
        if local.weekday() < 5 and local.time() < SYNC_AFTER_CLOSE:
            candidate -= timedelta(days=1)
        while candidate.weekday() >= 5:
            candidate -= timedelta(days=1)
        return candidate

    def _target_date(self, now: datetime) -> date:
        fallback = self._expected_latest_date(now)
        local_date = now.astimezone(CHINA_TIMEZONE).date()
        calendar_fresh = self._trade_calendar_updated_date == local_date
        if not self._trade_dates or (
            max(self._trade_dates) < fallback and not calendar_fresh
        ):
            return fallback
        candidates = [value for value in self._trade_dates if value <= fallback]
        return max(candidates) if candidates else fallback

    def resolve_session_on_or_before(self, selected_date: date) -> date:
        """Resolve a requested calendar date without consulting possibly stale price bars."""

        if self._trade_dates:
            calendar_latest = max(self._trade_dates)
            calendar_fresh = self._trade_calendar_updated_date == datetime.now(
                CHINA_TIMEZONE
            ).date()
            if selected_date <= calendar_latest or calendar_fresh:
                candidates = [value for value in self._trade_dates if value <= selected_date]
                if candidates:
                    return max(candidates)
        candidate = selected_date
        while candidate.weekday() >= 5:
            candidate -= timedelta(days=1)
        return candidate

    def _normalized_verified_date(self, value: Any) -> date:
        parsed = pd.Timestamp(value).date()
        if not self._trade_dates:
            return parsed
        candidates = [trade_date for trade_date in self._trade_dates if trade_date <= parsed]
        return max(candidates) if candidates else parsed

    @staticmethod
    def _valid_date_value(value: Any) -> bool:
        try:
            return pd.notna(pd.Timestamp(value))
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _maximum_date(left: date | None, right: date | None) -> date | None:
        if left is None:
            return right
        if right is None:
            return left
        return max(left, right)

    @staticmethod
    def _next_close_run(now: datetime) -> datetime:
        local = now.astimezone(CHINA_TIMEZONE)
        candidate = datetime.combine(local.date(), SYNC_AFTER_CLOSE, tzinfo=CHINA_TIMEZONE)
        if local >= candidate:
            candidate += timedelta(days=1)
        while candidate.weekday() >= 5:
            candidate += timedelta(days=1)
        return candidate

    def _collect_all_symbols(self, *, force: bool, resume: bool) -> None:
        self._refresh_trade_calendar()
        target_date = self._target_date(datetime.now(CHINA_TIMEZONE))
        self._refresh_active_universe(target_date)
        self._load_snapshot_trade_status(target_date)
        symbols = self._symbols()
        self._refresh_inventory()
        with self._inventory_lock:
            latest_by_symbol = dict(self._latest_by_symbol)
            live_revisions = dict(self._live_revisions)
        with self._state_lock:
            verified_raw = dict(self._state.get("verifiedThroughBySymbol") or {})
            verified_revisions = dict(self._state.get("verifiedPartitionBySymbol") or {})
        verified_by_symbol = {
            symbol: self._normalized_verified_date(value)
            for symbol, value in verified_raw.items()
            if self._valid_date_value(value)
            and verified_revisions.get(symbol) == live_revisions.get(symbol)
        }
        pending = symbols
        if resume and not force:
            pending = []
            for symbol in symbols:
                verified_through = self._maximum_date(
                    latest_by_symbol.get(symbol), verified_by_symbol.get(symbol)
                )
                if verified_through is None or verified_through < target_date:
                    pending.append(symbol)

        run_id = str(uuid.uuid4())
        started_at = datetime.now(CHINA_TIMEZONE).isoformat(timespec="seconds")
        self._set_state(
            status="running",
            runId=run_id,
            startedAt=started_at,
            finishedAt=None,
            targetDate=target_date.isoformat(),
            totalSymbols=len(pending),
            processedSymbols=0,
            succeededSymbols=0,
            failedSymbols=0,
            emptySymbols=0,
            ambiguousSymbols=0,
            rowsAdded=0,
            providerCounts={},
            failureSamples=[],
            message=f"正在补齐 {len(pending)} 只股票至 {target_date.isoformat()}",
        )
        if not pending:
            self._set_state(
                status="completed",
                finishedAt=datetime.now(CHINA_TIMEZONE).isoformat(timespec="seconds"),
                message=f"无需补漏，日线已覆盖目标日期 {target_date.isoformat()}",
            )
            return

        processed = succeeded = failed = empty = ambiguous = rows_added = 0
        provider_counts: dict[str, int] = {}
        failure_samples: list[dict[str, str]] = []
        with ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="daily-qfq") as pool:
            futures = {
                pool.submit(self._collect_symbol, symbol, target_date): symbol for symbol in pending
            }
            for future in as_completed(futures):
                symbol = futures[future]
                processed += 1
                try:
                    result = future.result()
                    if not isinstance(result, DailySymbolResult):
                        raise TypeError("日线单股采集器返回了未知结果")
                    succeeded += 1
                    provider_counts[result.source] = provider_counts.get(result.source, 0) + 1
                    if result.verified:
                        revision = self._partition_revision(symbol)
                        if revision is None:
                            ambiguous += 1
                        else:
                            verified_raw[symbol] = target_date.isoformat()
                            verified_revisions[symbol] = revision
                    else:
                        ambiguous += 1
                    if result.outcome == "no_new_bar":
                        empty += 1
                    rows_added += result.rows_added
                except Exception as error:
                    failed += 1
                    if len(failure_samples) < 8:
                        failure_samples.append(
                            {"symbol": symbol, "error": f"{type(error).__name__}: {error}"}
                        )
                if processed == 1 or processed % 20 == 0 or processed == len(pending):
                    self._set_state(
                        processedSymbols=processed,
                        succeededSymbols=succeeded,
                        failedSymbols=failed,
                        emptySymbols=empty,
                        ambiguousSymbols=ambiguous,
                        rowsAdded=rows_added,
                        providerCounts=provider_counts,
                        failureSamples=failure_samples,
                        verifiedThroughBySymbol=verified_raw,
                        verifiedPartitionBySymbol=verified_revisions,
                        message=(
                            f"日线更新 {processed}/{len(pending)}：成功 {succeeded}，失败 {failed}"
                        ),
                    )
                if self._stop_event.is_set():
                    for queued in futures:
                        queued.cancel()
                    break

        self._refresh_inventory(force=True)
        finished_at = datetime.now(CHINA_TIMEZONE).isoformat(timespec="seconds")
        current_status = self.status()
        if self._stop_event.is_set() and processed < len(pending):
            final_status = "interrupted"
            message = f"容器停止，已保存 {processed}/{len(pending)} 只；下次启动继续补漏"
        elif failed or ambiguous:
            final_status = "failed" if succeeded == 0 else "partial"
            message = (
                f"日线更新未完整：成功 {succeeded} 只，失败 {failed} 只，"
                f"覆盖状态不明确 {ambiguous} 只"
            )
        elif not current_status["complete"]:
            final_status = "partial"
            message = (
                f"请求完成但全市场尚未完整覆盖 {target_date.isoformat()}，"
                f"实际覆盖 {current_status['coveredSecurities']}/"
                f"{current_status['totalSecurities']} 只"
            )
        else:
            final_status = "completed"
            message = f"日线已完整更新至 {target_date.isoformat()}"
        self._set_state(
            status=final_status,
            finishedAt=finished_at,
            processedSymbols=processed,
            succeededSymbols=succeeded,
            failedSymbols=failed,
            emptySymbols=empty,
            ambiguousSymbols=ambiguous,
            rowsAdded=rows_added,
            providerCounts=provider_counts,
            failureSamples=failure_samples,
            verifiedThroughBySymbol=verified_raw,
            verifiedPartitionBySymbol=verified_revisions,
            message=message,
        )

    def _symbols(self) -> list[str]:
        active, universe_date = self._active_universe()
        if universe_date is not None:
            return active
        return sorted(
            {
                path.name[:6]
                for path in self.root.glob("*.parquet")
                if re.fullmatch(r"\d{6}.*\.parquet", path.name)
                and path.name.startswith(MAIN_BOARD_PREFIXES)
            }
        )

    def active_symbols(self) -> list[str]:
        """Return a copy of the current eligible main-board universe."""

        return list(self._active_symbols())

    def _active_symbols(self) -> list[str]:
        """Return the current non-ST/non-delisting main-board universe when available."""

        return self._active_universe()[0]

    def _active_universe(self) -> tuple[list[str], date | None]:
        """Return eligible symbols and the snapshot date that defined the universe."""

        all_market = sorted(
            path
            for path in self.settings.spot_root.glob("*.parquet")
            if not path.stem.endswith("_main_board")
        )
        candidates = all_market or sorted(
            self.settings.spot_root.glob("*_main_board.parquet")
        )
        if not candidates:
            return [], None
        dated = [
            (self._snapshot_date(path), path)
            for path in candidates
            if self._snapshot_date(path) is not None
        ]
        universe_date, selected = (
            max(dated, key=lambda item: (item[0], item[1].name))
            if dated
            else (None, candidates[-1])
        )
        try:
            frame = pd.read_parquet(selected, columns=["symbol", "name"])
        except Exception:
            return [], universe_date
        symbol = frame["symbol"].astype(str).str.strip().str.zfill(6).str[-6:]
        name = frame["name"].fillna("").astype(str)
        eligible = symbol.str.startswith(MAIN_BOARD_PREFIXES) & ~name.str.contains(
            r"ST|退", regex=True, na=False
        )
        return sorted(set(symbol[eligible])), universe_date

    @staticmethod
    def _snapshot_date(path: Path) -> date | None:
        match = re.search(r"(20\d{2})[-_]?([01]\d)[-_]?([0-3]\d)", path.name)
        if match is None:
            return None
        try:
            return date(*(int(value) for value in match.groups()))
        except ValueError:
            return None

    def _refresh_active_universe(self, target_date: date) -> None:
        all_path = self.settings.spot_root / f"{target_date.isoformat()}.parquet"
        main_path = self.settings.spot_root / f"{target_date.isoformat()}_main_board.parquet"
        if all_path.exists() and main_path.exists():
            try:
                probe = pd.read_parquet(all_path, columns=["symbol", "name"])
            except Exception:
                probe = pd.DataFrame()
            if not probe.empty:
                self._set_state(
                    universeStatus="ready", universeDate=target_date.isoformat()
                )
                return
        try:
            import akshare as ak

            try:
                raw = ak.stock_zh_a_spot_em()
            except Exception:
                raw = ak.stock_zh_a_spot()
            renamed = {key: value for key, value in SPOT_COLUMNS.items() if key in raw}
            frame = raw.rename(columns=renamed).copy()
            if not {"symbol", "name"}.issubset(frame.columns):
                raise ValueError("行情提供方返回的证券主表缺少代码或名称")
            frame["symbol"] = (
                frame["symbol"].astype(str).str.strip().str.zfill(6).str[-6:]
            )
            frame["name"] = frame["name"].fillna("").astype(str)
            for column in (
                "price",
                "change_pct",
                "change",
                "volume",
                "amount",
                "turnover_rate",
                "pe",
                "pb",
            ):
                if column in frame:
                    frame[column] = pd.to_numeric(frame[column], errors="coerce")
            frame = frame.drop_duplicates("symbol", keep="last").reset_index(drop=True)
            if frame.empty:
                raise ValueError("行情提供方返回空证券主表")
            main = frame[
                frame["symbol"].str.startswith(MAIN_BOARD_PREFIXES)
                & ~frame["name"].str.contains(r"ST|退", regex=True, na=False)
            ].copy()
            self.settings.spot_root.mkdir(parents=True, exist_ok=True)
            self._write_frame_atomic(frame, all_path)
            self._write_frame_atomic(main, main_path)
            self._set_state(universeStatus="ready", universeDate=target_date.isoformat())
        except Exception as error:
            logger.warning("daily universe refresh failed: %s", error)
            self._set_state(
                universeStatus="failed",
                universeMessage=f"证券主表刷新失败: {type(error).__name__}: {error}",
            )

    @staticmethod
    def _write_frame_atomic(frame: pd.DataFrame, target: Path) -> None:
        temporary = target.with_suffix(target.suffix + ".tmp")
        frame.to_parquet(temporary, index=False)
        os.replace(temporary, target)

    def _load_snapshot_trade_status(self, target_date: date) -> None:
        path = self.settings.spot_root / f"{target_date.isoformat()}.parquet"
        try:
            frame = pd.read_parquet(path, columns=["symbol", "volume"])
        except Exception:
            self._snapshot_trade_status = {}
            return
        symbols = frame["symbol"].astype(str).str.strip().str.zfill(6).str[-6:]
        volumes = pd.to_numeric(frame["volume"], errors="coerce")
        self._snapshot_trade_status = {
            symbol: (None if pd.isna(volume) else bool(volume > 0))
            for symbol, volume in zip(symbols, volumes, strict=False)
        }

    def _collect_symbol(
        self, symbol: str, target_date: date, *, attempts: int = 3
    ) -> DailySymbolResult:
        try:
            import akshare as ak
        except ImportError as error:
            raise RuntimeError("后端未安装akshare") from error

        existing = self._load_existing(symbol)
        latest = pd.to_datetime(existing["date"], errors="coerce").max()
        if pd.notna(latest):
            start = pd.Timestamp(latest).date() - timedelta(days=self.overlap_days)
        else:
            start = target_date - timedelta(days=self.overlap_days)

        last_error: Exception | None = None
        for attempt in range(attempts):
            if self._stop_event.is_set():
                raise RuntimeError("日线采集任务已停止")
            try:
                normalized, source = self._fetch_from_free_sources(
                    ak,
                    symbol=symbol,
                    start_date=start,
                    target_date=target_date,
                )
                response_latest = pd.to_datetime(
                    normalized["date"], errors="coerce"
                ).max().date()
                traded_on_target = self._snapshot_trade_status.get(symbol)
                verified = response_latest >= target_date or traded_on_target is False
                persisted = self._load_live_partition(symbol)
                merged = self._merge_for_storage(existing, persisted, normalized)
                self._write_partition(merged, self._live_path(symbol))
                before_dates = set(pd.to_datetime(existing["date"], errors="coerce").dropna())
                after_dates = set(pd.to_datetime(normalized["date"], errors="coerce").dropna())
                rows_added = len(after_dates - before_dates)
                return DailySymbolResult(
                    rows_added=rows_added,
                    response_rows=len(normalized),
                    response_latest_date=response_latest,
                    verified=verified,
                    outcome="updated" if rows_added else "no_new_bar",
                    source=source,
                )
            except Exception as error:
                last_error = error
                if existing.empty and start > date(1990, 1, 1):
                    # A newly discovered security can still be in a long suspension. If every
                    # source rejected the overlap, retry the whole provider chain with history.
                    start = date(1990, 1, 1)
                if attempt < attempts - 1 and self._stop_event.wait(2 ** attempt * 2):
                    raise RuntimeError("日线采集任务已停止") from error
        assert last_error is not None
        raise last_error

    def _fetch_from_free_sources(
        self,
        akshare: Any,
        *,
        symbol: str,
        start_date: date,
        target_date: date,
    ) -> tuple[pd.DataFrame, str]:
        start = start_date.strftime("%Y%m%d")
        end = target_date.strftime("%Y%m%d")
        market_symbol = self._market_symbol(symbol)
        providers = (
            (
                "eastmoney",
                lambda: akshare.stock_zh_a_hist(
                    symbol=symbol,
                    period="daily",
                    start_date=start,
                    end_date=end,
                    adjust="qfq",
                    timeout=20,
                ),
            ),
            (
                "sina",
                lambda: akshare.stock_zh_a_daily(
                    symbol=market_symbol,
                    start_date=start,
                    end_date=end,
                    adjust="qfq",
                ),
            ),
            (
                "tencent",
                lambda: akshare.stock_zh_a_hist_tx(
                    symbol=market_symbol,
                    start_date=start,
                    end_date=end,
                    adjust="qfq",
                    timeout=20,
                ),
            ),
        )
        errors: list[str] = []
        for source, fetch in providers:
            if self._stop_event.is_set():
                raise RuntimeError("日线采集任务已停止")
            if source == "eastmoney" and not self._should_try_eastmoney():
                errors.append("eastmoney: circuit open")
                continue
            try:
                self._wait_for_request_slot()
                if source == "tencent":
                    with _akshare_progress_disabled(akshare):
                        raw = fetch()
                else:
                    raw = fetch()
                normalized = self._normalize(raw, symbol)
                if normalized.empty:
                    raise ValueError("返回空数据")
                response_latest = pd.to_datetime(
                    normalized["date"], errors="coerce"
                ).max().date()
                if (
                    response_latest < target_date
                    and self._snapshot_trade_status.get(symbol) is True
                ):
                    raise ValueError("证券主表显示当日有成交，但响应缺少目标交易日")
                if source == "eastmoney":
                    self._record_eastmoney_success()
                return normalized, source
            except Exception as error:
                if self._stop_event.is_set():
                    raise
                if source == "eastmoney":
                    self._record_eastmoney_failure()
                errors.append(f"{source}: {type(error).__name__}: {error}")
        raise RuntimeError("所有免费日线源均失败；" + " | ".join(errors))

    def _should_try_eastmoney(self) -> bool:
        with self._provider_health_lock:
            if self._eastmoney_circuit_open_until <= 0:
                return True
            if time_module.monotonic() < self._eastmoney_circuit_open_until:
                return False
            if self._eastmoney_probe_in_flight:
                return False
            self._eastmoney_probe_in_flight = True
            return True

    def _record_eastmoney_success(self) -> None:
        with self._provider_health_lock:
            self._eastmoney_consecutive_failures = 0
            self._eastmoney_circuit_open_until = 0.0
            self._eastmoney_probe_in_flight = False

    def _record_eastmoney_failure(self) -> None:
        with self._provider_health_lock:
            self._eastmoney_consecutive_failures += 1
            self._eastmoney_probe_in_flight = False
            if self._eastmoney_consecutive_failures >= EASTMONEY_FAILURE_THRESHOLD:
                self._eastmoney_circuit_open_until = (
                    time_module.monotonic() + EASTMONEY_COOLDOWN_SECONDS
                )

    @staticmethod
    def _market_symbol(symbol: str) -> str:
        code = str(symbol).strip().zfill(6)[-6:]
        return f"sh{code}" if code.startswith(("5", "6", "9")) else f"sz{code}"

    def _wait_for_request_slot(self) -> None:
        with self._request_lock:
            now = time_module.monotonic()
            slot = max(now, self._next_request_at)
            wait_seconds = slot - now
            self._next_request_at = slot + self.request_interval
        if wait_seconds and self._stop_event.wait(wait_seconds):
            raise RuntimeError("日线采集任务已停止")

    @staticmethod
    def _normalize(raw: pd.DataFrame, symbol: str) -> pd.DataFrame:
        is_share_volume_source = "turnover" in raw.columns and "换手率" not in raw.columns
        renamed = {key: value for key, value in DAILY_COLUMNS.items() if key in raw}
        frame = raw.rename(columns=renamed)
        required = {"date", "open", "close", "high", "low", "volume", "amount"}
        if frame.empty or not required.issubset(frame.columns):
            return pd.DataFrame(columns=DAILY_STORAGE_COLUMNS)
        result = frame.copy()
        result["date"] = pd.to_datetime(result["date"], errors="coerce")
        result["symbol"] = symbol
        for column in DAILY_STORAGE_COLUMNS[2:]:
            if column not in result:
                result[column] = pd.NA
            result[column] = pd.to_numeric(result[column], errors="coerce")
        if is_share_volume_source:
            # Sina and Tencent expose volume in shares and turnover as a decimal fraction.
            # The local archive stores volume in hands and turnover in percentage points.
            result = result.sort_values("date").copy()
            result["volume"] = result["volume"] / 100
            result["turnover_rate"] = result["turnover_rate"] * 100
            previous_close = result["close"].shift()
            result["change"] = result["close"] - previous_close
            result["change_pct"] = result["change"].div(previous_close).mul(100)
            result["amplitude"] = result["high"].sub(result["low"]).div(
                previous_close
            ).mul(100)
        result = result.dropna(subset=["date", "open", "close", "high", "low", "volume"])
        result = result[
            (result[["open", "close", "high", "low"]] > 0).all(axis=1)
            & result["volume"].ge(0)
        ]
        # AKShare stock_zh_a_hist uses hands for volume; keep that unit to match the archive.
        result["volume"] = result["volume"].round().astype("int64")
        result["date"] = result["date"].dt.strftime("%Y-%m-%d")
        return (
            result[DAILY_STORAGE_COLUMNS]
            .sort_values("date")
            .drop_duplicates("date", keep="last")
            .reset_index(drop=True)
        )

    @classmethod
    def _merge_for_storage(
        cls,
        existing: pd.DataFrame,
        persisted: pd.DataFrame,
        incoming: pd.DataFrame,
    ) -> pd.DataFrame:
        adjustment_ratio = cls._historical_adjustment_ratio(existing, incoming)
        if adjustment_ratio is not None:
            base = existing.copy()
            incoming_start = pd.to_datetime(incoming["date"], errors="coerce").min()
            old_dates = pd.to_datetime(base["date"], errors="coerce") < incoming_start
            for column in PRICE_COLUMNS:
                if column in base:
                    base.loc[old_dates, column] = (
                        pd.to_numeric(base.loc[old_dates, column], errors="coerce")
                        * adjustment_ratio
                    )
        else:
            base = persisted.copy()
        merged = pd.concat([base, incoming], ignore_index=True, sort=False)
        merged["date"] = pd.to_datetime(merged["date"], errors="coerce")
        merged = merged.dropna(subset=["date"]).sort_values("date").drop_duplicates(
            "date", keep="last"
        )
        merged["date"] = merged["date"].dt.strftime("%Y-%m-%d")
        return merged[DAILY_STORAGE_COLUMNS].reset_index(drop=True)

    @staticmethod
    def _historical_adjustment_ratio(
        existing: pd.DataFrame, incoming: pd.DataFrame
    ) -> float | None:
        if existing.empty or incoming.empty:
            return None
        old = existing[["date", "close"]].copy()
        new = incoming[["date", "close"]].copy()
        old["date"] = pd.to_datetime(old["date"], errors="coerce")
        new["date"] = pd.to_datetime(new["date"], errors="coerce")
        overlap = old.merge(new, on="date", suffixes=("_old", "_new")).sort_values("date")
        overlap = overlap[
            pd.to_numeric(overlap["close_old"], errors="coerce").gt(0)
            & pd.to_numeric(overlap["close_new"], errors="coerce").gt(0)
        ]
        if overlap.empty:
            return None
        # The oldest overlap is the boundary for data that was not re-fetched. Comparing a
        # handful of rows tolerates two-decimal provider rounding without mistaking noise for
        # an adjustment change.
        boundary = overlap.head(min(10, len(overlap))).copy()
        ratios = boundary["close_new"].astype(float) / boundary["close_old"].astype(float)
        median = float(ratios.median())
        if not (0.05 < median < 20) or abs(median - 1.0) <= 0.0005:
            return None
        relative_deviation = ((ratios / median) - 1).abs().median()
        return median if float(relative_deviation) <= 0.005 else None

    def _load_existing(self, symbol: str) -> pd.DataFrame:
        frames: list[pd.DataFrame] = []
        paths = sorted(self.root.glob(f"{symbol}*.parquet"), key=self._path_order)
        for precedence, path in enumerate(paths):
            try:
                frame = pd.read_parquet(path)
            except Exception:
                continue
            if not set(DAILY_STORAGE_COLUMNS).issubset(frame.columns):
                continue
            selected = frame[DAILY_STORAGE_COLUMNS].copy()
            selected["_precedence"] = precedence
            frames.append(selected)
        if not frames:
            return pd.DataFrame(columns=DAILY_STORAGE_COLUMNS)
        merged = pd.concat(frames, ignore_index=True)
        merged["date"] = pd.to_datetime(merged["date"], errors="coerce")
        merged = merged.dropna(subset=["date"]).sort_values(["date", "_precedence"])
        merged = merged.drop_duplicates("date", keep="last").drop(columns="_precedence")
        merged["date"] = merged["date"].dt.strftime("%Y-%m-%d")
        return merged.reset_index(drop=True)

    def _load_live_partition(self, symbol: str) -> pd.DataFrame:
        path = self._live_path(symbol)
        if not path.exists():
            return pd.DataFrame(columns=DAILY_STORAGE_COLUMNS)
        try:
            frame = pd.read_parquet(path)
        except Exception:
            return pd.DataFrame(columns=DAILY_STORAGE_COLUMNS)
        if not set(DAILY_STORAGE_COLUMNS).issubset(frame.columns):
            return pd.DataFrame(columns=DAILY_STORAGE_COLUMNS)
        return frame[DAILY_STORAGE_COLUMNS].copy()

    def _live_path(self, symbol: str) -> Path:
        return self.root / f"{symbol}_live_qfq.parquet"

    def _partition_revision(self, symbol: str) -> str | None:
        path = self._live_path(symbol)
        try:
            parquet = pq.ParquetFile(path)
            if parquet.metadata.num_rows <= 0:
                return None
            stat = path.stat()
        except Exception:
            return None
        return f"{stat.st_mtime_ns}:{stat.st_size}"

    @staticmethod
    def _path_order(path: Path) -> tuple[int, int, str]:
        live_priority = 1 if path.stem.endswith("_live_qfq") else 0
        try:
            return live_priority, path.stat().st_mtime_ns, path.name
        except FileNotFoundError:
            return live_priority, 0, path.name

    @staticmethod
    def _write_partition(frame: pd.DataFrame, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        table = pa.Table.from_pandas(frame[DAILY_STORAGE_COLUMNS], preserve_index=False)
        table = table.replace_schema_metadata(
            {
                b"dataset": b"strategy-replay-lab.daily-bars",
                b"frequency": b"1d",
                b"adjust": b"qfq",
                b"schema_version": str(DAILY_SCHEMA_VERSION).encode(),
                b"volume_unit": b"hands",
                b"amount_unit": b"CNY",
            }
        )
        temporary = target.with_suffix(target.suffix + ".tmp")
        pq.write_table(table, temporary, compression="zstd")
        os.replace(temporary, target)

    def _refresh_inventory(self, *, force: bool = False) -> None:
        files = list(self.root.glob("*.parquet")) if self.root.exists() else []
        signature = self._inventory_signature(files)
        with self._inventory_lock:
            if not force and signature == self._inventory_signature_value:
                return
        latest_by_symbol: dict[str, date] = {}
        live_revisions: dict[str, str] = {}
        rows = size_bytes = 0
        valid_files = 0
        for path in files:
            symbol = path.name[:6]
            if not re.fullmatch(r"\d{6}", symbol):
                continue
            try:
                parquet = pq.ParquetFile(path)
                rows += int(parquet.metadata.num_rows)
                stat = path.stat()
                size_bytes += stat.st_size
                latest = self._latest_date_from_parquet(parquet, path)
            except Exception:
                continue
            valid_files += 1
            if path.stem.endswith("_live_qfq") and parquet.metadata.num_rows > 0:
                live_revisions[symbol] = f"{stat.st_mtime_ns}:{stat.st_size}"
            if latest is not None:
                latest_by_symbol[symbol] = max(latest_by_symbol.get(symbol, latest), latest)
        with self._inventory_lock:
            self._inventory_signature_value = signature
            self._latest_by_symbol = latest_by_symbol
            self._live_revisions = live_revisions
            self._inventory = {
                "files": valid_files,
                "rows": rows,
                "sizeBytes": size_bytes,
            }

    @staticmethod
    def _inventory_signature(files: list[Path]) -> tuple[int, int, int]:
        count = max_mtime = total_size = 0
        for path in files:
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            count += 1
            max_mtime = max(max_mtime, stat.st_mtime_ns)
            total_size += stat.st_size
        return count, max_mtime, total_size

    @staticmethod
    def _latest_date_from_parquet(parquet: pq.ParquetFile, path: Path) -> date | None:
        candidates: list[Any] = []
        for group_index in range(parquet.metadata.num_row_groups):
            group = parquet.metadata.row_group(group_index)
            for column_index in range(group.num_columns):
                column = group.column(column_index)
                if column.path_in_schema != "date" or column.statistics is None:
                    continue
                if column.statistics.has_min_max:
                    candidates.append(column.statistics.max)
        parsed = pd.to_datetime(pd.Series(candidates), errors="coerce").dropna()
        if parsed.empty:
            values = pd.read_parquet(path, columns=["date"])
            parsed = pd.to_datetime(values["date"], errors="coerce").dropna()
        if parsed.empty:
            return None
        return pd.Timestamp(parsed.max()).date()

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {"status": "pending", "message": "等待首次日线更新"}
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {"status": "pending", "message": "等待首次日线更新"}

    def _load_trade_calendar(self) -> set[date]:
        if not self.calendar_path.exists():
            return set()
        try:
            payload = json.loads(self.calendar_path.read_text(encoding="utf-8"))
            values = payload.get("tradeDates", []) if isinstance(payload, dict) else []
            updated_at = payload.get("updatedAt") if isinstance(payload, dict) else None
            if self._valid_date_value(updated_at):
                self._trade_calendar_updated_date = pd.Timestamp(updated_at).date()
            parsed = pd.to_datetime(pd.Series(values), errors="coerce").dropna()
            return {pd.Timestamp(value).date() for value in parsed}
        except (OSError, ValueError, TypeError):
            return set()

    def _refresh_trade_calendar(self) -> None:
        try:
            import akshare as ak

            raw = ak.tool_trade_date_hist_sina()
            column = "trade_date" if "trade_date" in raw else raw.columns[0]
            parsed = pd.to_datetime(raw[column], errors="coerce").dropna()
            dates = {pd.Timestamp(value).date() for value in parsed}
            if not dates:
                return
            self._trade_dates = dates
            self._trade_calendar_updated_date = datetime.now(CHINA_TIMEZONE).date()
            payload = {
                "source": "AKShare / 新浪交易日历",
                "updatedAt": datetime.now(CHINA_TIMEZONE).isoformat(timespec="seconds"),
                "tradeDates": sorted(value.isoformat() for value in dates),
            }
            temporary = self.calendar_path.with_suffix(".json.tmp")
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8"
            )
            os.replace(temporary, self.calendar_path)
            self._set_state(tradeCalendarLatestDate=max(dates).isoformat())
        except Exception as error:
            # Calendar refresh must not hide locally usable data. The cached calendar (or the
            # weekday fallback) remains in force and the daily run still reports its own result.
            logger.warning("trade calendar refresh failed: %s", error)

    def _set_state(self, **values: Any) -> None:
        with self._state_lock:
            # Progress dictionaries keep changing while worker futures finish. Store a detached
            # snapshot so status readers never observe counters from two different checkpoints.
            self._state.update(deepcopy(values))
            self._persist_state_locked()

    def _persist_state(self) -> None:
        with self._state_lock:
            self._persist_state_locked()

    def _persist_state_locked(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(self._state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, self.state_path)
