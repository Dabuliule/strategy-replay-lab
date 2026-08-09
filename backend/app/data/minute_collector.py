from __future__ import annotations

import json
import logging
import os
import re
import threading
import time as time_module
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, time, timedelta, timezone
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.core.config import Settings

logger = logging.getLogger(__name__)

CHINA_TIMEZONE = timezone(timedelta(hours=8))
SYNC_AFTER_CLOSE = time(15, 10)
MAIN_BOARD_PREFIXES = ("000", "001", "002", "003", "600", "601", "603", "605")
MINUTE_SCHEMA_VERSION = 1
MAX_LIVE_WATCH_SYMBOLS = 20
MINUTE_COLUMNS = {
    "时间": "timestamp",
    "day": "timestamp",
    "开盘": "open",
    "最高": "high",
    "最低": "low",
    "收盘": "close",
    "成交量": "volume",
    "成交额": "amount",
    "均价": "provider_average_price",
}
MINUTE_STORAGE_COLUMNS = [
    "timestamp",
    "trade_date",
    "symbol",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "vwap",
    "source",
    "quality",
    "is_complete",
    "frequency",
    "schema_version",
]
MINUTE_ARROW_SCHEMA = pa.schema(
    [
        pa.field("timestamp", pa.timestamp("ns"), nullable=False),
        pa.field("trade_date", pa.string(), nullable=False),
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("open", pa.float64(), nullable=False),
        pa.field("high", pa.float64(), nullable=False),
        pa.field("low", pa.float64(), nullable=False),
        pa.field("close", pa.float64(), nullable=False),
        pa.field("volume", pa.int64(), nullable=False),
        pa.field("amount", pa.float64(), nullable=False),
        pa.field("vwap", pa.float64(), nullable=True),
        pa.field("source", pa.string(), nullable=False),
        pa.field("quality", pa.string(), nullable=False),
        pa.field("is_complete", pa.bool_(), nullable=False),
        pa.field("frequency", pa.string(), nullable=False),
        pa.field("schema_version", pa.int16(), nullable=False),
    ]
)


class MinuteCollector:
    """Incrementally archive free one-minute feeds exposed by AKShare.

    Sina is the primary feed because it returns complete OHLC bars for recent days.
    Eastmoney is used as a fallback; its older returned days can have a zero open.
    Only complete positive OHLC rows are persisted. A daily after-close run gradually
    builds a local archive without pretending the free endpoints have long history.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = settings.minute_root or (
            settings.project_root / "data/cache/akshare/minute/1m"
        )
        self.enabled = settings.minute_sync_enabled
        self.workers = settings.minute_sync_workers
        self.request_interval = settings.minute_sync_request_interval
        self.state_path = self.root / "_collector_state.json"
        self._stop_event = threading.Event()
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._next_request_at = 0.0
        self._provider_cooldown_until = 0.0
        self._consecutive_provider_failures = 0
        self._thread: threading.Thread | None = None
        self._live_thread: threading.Thread | None = None
        self._state = self._load_state()
        if self._state.get("status") == "running":
            self._state.update(
                status="interrupted",
                message="上一次采集随容器停止而中断，将自动续传",
            )
        self._state["watchedSymbols"] = [
            symbol
            for symbol in self._state.get("watchedSymbols", [])
            if isinstance(symbol, str) and re.fullmatch(r"\d{6}", symbol)
        ][-MAX_LIVE_WATCH_SYMBOLS:]
        self._migrate_existing_storage()
        self._inventory = self._scan_inventory()
        self._persist_state()

    def start(self) -> None:
        if not self.enabled or (self._thread and self._thread.is_alive()):
            return
        self.root.mkdir(parents=True, exist_ok=True)
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._scheduler_loop,
            name="minute-1m-collector",
            daemon=True,
        )
        self._thread.start()
        self._live_thread = threading.Thread(
            target=self._live_loop,
            name="minute-1m-live-watch",
            daemon=True,
        )
        self._live_thread.start()

    def shutdown(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)
        if self._live_thread and self._live_thread.is_alive():
            self._live_thread.join(timeout=5)

    def watch_symbol(self, symbol: str) -> None:
        code = str(symbol).strip().zfill(6)[-6:]
        if not re.fullmatch(r"\d{6}", code) or not code.startswith(MAIN_BOARD_PREFIXES):
            return
        with self._state_lock:
            watched = [item for item in self._state.get("watchedSymbols", []) if item != code]
            watched.append(code)
            self._state["watchedSymbols"] = watched[-MAX_LIVE_WATCH_SYMBOLS:]
            self._persist_state_locked()

    def status(self) -> dict[str, Any]:
        with self._state_lock:
            state = dict(self._state)
            inventory = dict(self._inventory)
        if not self.enabled:
            display_status = "disabled"
        elif state.get("status") == "running":
            display_status = "running"
        elif inventory["files"]:
            display_status = "ready"
        elif state.get("status") in {"failed", "interrupted"}:
            display_status = state["status"]
        else:
            display_status = "pending"
        return {
            "status": display_status,
            "enabled": self.enabled,
            "frequency": "1m",
            "schemaVersion": MINUTE_SCHEMA_VERSION,
            "schemaColumns": list(MINUTE_STORAGE_COLUMNS),
            "provider": "AKShare / 新浪免费分时（东方财富备用）",
            "scope": "沪深主板收盘全量 + 关注股票盘中每分钟",
            "securities": inventory["securities"],
            "files": inventory["files"],
            "rows": inventory["rows"],
            "sizeBytes": inventory["sizeBytes"],
            "latestDate": inventory["latestDate"],
            "runId": state.get("runId"),
            "startedAt": state.get("startedAt"),
            "finishedAt": state.get("finishedAt"),
            "nextRunAt": state.get("nextRunAt"),
            "totalSymbols": int(state.get("totalSymbols") or 0),
            "processedSymbols": int(state.get("processedSymbols") or 0),
            "succeededSymbols": int(state.get("succeededSymbols") or 0),
            "failedSymbols": int(state.get("failedSymbols") or 0),
            "emptySymbols": int(state.get("emptySymbols") or 0),
            "rowsAdded": int(state.get("rowsAdded") or 0),
            "message": state.get("message") or "等待首次自动采集",
            "failureSamples": list(state.get("failureSamples") or []),
            "watchedSymbols": list(state.get("watchedSymbols") or []),
            "liveStatus": state.get("liveStatus") or "waiting",
            "liveLastStartedAt": state.get("liveLastStartedAt"),
            "liveLastFinishedAt": state.get("liveLastFinishedAt"),
            "liveLastSuccessAt": state.get("liveLastSuccessAt"),
            "liveMessage": state.get("liveMessage") or "等待交易时段",
        }

    def run_once(self, *, resume: bool = False) -> None:
        if not self.enabled or not self._run_lock.acquire(blocking=False):
            return
        try:
            self._collect_all_symbols(resume=resume)
        finally:
            self._run_lock.release()

    def _scheduler_loop(self) -> None:
        now = datetime.now(CHINA_TIMEZONE)
        if self._should_sync_on_start(now):
            self.run_once(resume=True)
        while not self._stop_event.is_set():
            now = datetime.now(CHINA_TIMEZONE)
            next_run = self._next_close_run(now)
            retry = self._state.get("status") in {"failed", "interrupted"} or int(
                self._state.get("failedSymbols") or 0
            ) > 0
            if retry:
                next_run = min(next_run, now + timedelta(minutes=30))
            self._set_state(nextRunAt=next_run.isoformat(timespec="seconds"))
            wait_seconds = max(1.0, (next_run - now).total_seconds())
            if self._stop_event.wait(wait_seconds):
                break
            self.run_once(resume=retry)

    def _live_loop(self) -> None:
        while not self._stop_event.is_set():
            now = datetime.now(CHINA_TIMEZONE)
            if not self._is_live_sync_time(now):
                self._set_live_waiting("等待交易时段；盘中在每分钟结束后更新")
                if self._stop_event.wait(30):
                    break
                continue
            with self._state_lock:
                watched = list(self._state.get("watchedSymbols") or [])
            if not watched:
                self._set_live_waiting("尚无关注股票；打开股票或持仓后自动加入")
                if self._stop_event.wait(30):
                    break
                continue
            started_at = datetime.now(CHINA_TIMEZONE)
            self._set_state(
                liveStatus="running",
                liveLastStartedAt=started_at.isoformat(timespec="seconds"),
                liveMessage=f"正在更新 {len(watched)} 只关注股票的已完成分钟K",
            )
            succeeded = failed = 0
            closed_before = pd.Timestamp(started_at.replace(tzinfo=None)).floor("min")
            for symbol in watched:
                if self._stop_event.is_set():
                    break
                try:
                    self._collect_symbol(
                        symbol,
                        closed_before=closed_before,
                        attempts=1,
                        allow_fallback=False,
                    )
                except Exception as error:
                    failed += 1
                    logger.debug("live minute sync failed for %s: %s", symbol, error)
                else:
                    succeeded += 1
            finished_at = datetime.now(CHINA_TIMEZONE)
            live_status = "ready" if succeeded else "failed"
            self._set_state(
                liveStatus=live_status,
                liveLastFinishedAt=finished_at.isoformat(timespec="seconds"),
                liveLastSuccessAt=(
                    finished_at.isoformat(timespec="seconds") if succeeded else None
                ),
                liveMessage=f"盘中更新完成：成功 {succeeded} 只，失败 {failed} 只",
            )
            wait_seconds = self._seconds_until_next_minute(finished_at)
            if self._stop_event.wait(wait_seconds):
                break

    def _set_live_waiting(self, message: str) -> None:
        with self._state_lock:
            if (
                self._state.get("liveStatus") == "waiting"
                and self._state.get("liveMessage") == message
            ):
                return
        self._set_state(liveStatus="waiting", liveMessage=message)

    @staticmethod
    def _is_live_sync_time(now: datetime) -> bool:
        if now.weekday() >= 5:
            return False
        current = now.time()
        return time(9, 31) <= current <= time(11, 31) or time(13, 1) <= current <= time(15, 1)

    @staticmethod
    def _seconds_until_next_minute(now: datetime) -> float:
        next_minute = now.replace(second=5, microsecond=0)
        if next_minute <= now:
            next_minute += timedelta(minutes=1)
        return max(1.0, (next_minute - now).total_seconds())

    def _should_sync_on_start(self, now: datetime) -> bool:
        expected = self._latest_expected_trading_date(now)
        coverage_date = self._state.get("coverageDate")
        return coverage_date is None or coverage_date < expected.isoformat()

    @staticmethod
    def _latest_expected_trading_date(now: datetime):
        candidate = now.date()
        if now.weekday() >= 5 or now.time() < SYNC_AFTER_CLOSE:
            candidate -= timedelta(days=1)
        while candidate.weekday() >= 5:
            candidate -= timedelta(days=1)
        return candidate

    @staticmethod
    def _next_close_run(now: datetime) -> datetime:
        candidate = datetime.combine(now.date(), SYNC_AFTER_CLOSE, tzinfo=CHINA_TIMEZONE)
        if now >= candidate:
            candidate += timedelta(days=1)
        while candidate.weekday() >= 5:
            candidate += timedelta(days=1)
        return candidate

    def _collect_all_symbols(self, *, resume: bool) -> None:
        now = datetime.now(CHINA_TIMEZONE)
        expected_date = self._latest_expected_trading_date(now).isoformat()
        symbols = self._symbols()
        if resume:
            symbols = [
                symbol
                for symbol in symbols
                if not self._partition_is_complete(symbol, expected_date)
            ]
        started_at = datetime.now(CHINA_TIMEZONE)
        run_id = uuid.uuid4().hex
        self._set_state(
            status="running",
            runId=run_id,
            startedAt=started_at.isoformat(timespec="seconds"),
            finishedAt=None,
            totalSymbols=len(symbols),
            processedSymbols=0,
            succeededSymbols=0,
            failedSymbols=0,
            emptySymbols=0,
            rowsAdded=0,
            failureSamples=[],
            message=f"正在采集 {len(symbols)} 只沪深主板股票的1分钟线",
        )
        if not symbols:
            if resume:
                self._refresh_inventory()
                self._set_state(
                    status="completed",
                    finishedAt=datetime.now(CHINA_TIMEZONE).isoformat(timespec="seconds"),
                    coverageDate=expected_date,
                    message=f"{expected_date} 的分钟线已经完整，无需重复下载",
                )
                return
            self._set_state(
                status="failed",
                finishedAt=datetime.now(CHINA_TIMEZONE).isoformat(timespec="seconds"),
                message="没有找到可采集的沪深主板股票代码",
            )
            return

        processed = succeeded = failed = empty = rows_added = 0
        consecutive_symbol_failures = 0
        provider_paused = False
        failure_samples: list[dict[str, str]] = []
        closed_before = pd.Timestamp(now.replace(tzinfo=None)).floor("min")
        try:
            with ThreadPoolExecutor(
                max_workers=self.workers,
                thread_name_prefix="minute-fetch",
            ) as executor:
                futures = {
                    executor.submit(
                        self._collect_symbol,
                        symbol,
                        closed_before=closed_before,
                    ): symbol
                    for symbol in symbols
                }
                for future in as_completed(futures):
                    if self._stop_event.is_set():
                        for pending in futures:
                            pending.cancel()
                        break
                    symbol = futures[future]
                    processed += 1
                    try:
                        added = future.result()
                    except Exception as error:
                        failed += 1
                        consecutive_symbol_failures += 1
                        if len(failure_samples) < 10:
                            failure_samples.append(
                                {"symbol": symbol, "error": f"{type(error).__name__}: {error}"}
                            )
                            logger.warning("minute sync failed for %s: %s", symbol, error)
                    else:
                        consecutive_symbol_failures = 0
                        if added is None:
                            empty += 1
                        else:
                            succeeded += 1
                            rows_added += added
                    self._set_state(
                        processedSymbols=processed,
                        succeededSymbols=succeeded,
                        failedSymbols=failed,
                        emptySymbols=empty,
                        rowsAdded=rows_added,
                        failureSamples=failure_samples,
                        message=f"已处理 {processed}/{len(symbols)} 只股票",
                    )
                    if consecutive_symbol_failures >= 6:
                        provider_paused = True
                        for pending in futures:
                            pending.cancel()
                        break
        except Exception as error:
            self._set_state(
                status="failed",
                finishedAt=datetime.now(CHINA_TIMEZONE).isoformat(timespec="seconds"),
                message=f"分钟线采集异常: {type(error).__name__}: {error}",
                failureSamples=failure_samples,
            )
            return

        self._refresh_inventory()
        finished_at = datetime.now(CHINA_TIMEZONE).isoformat(timespec="seconds")
        if provider_paused:
            status = "failed"
            message = (
                f"免费源连续失败 {consecutive_symbol_failures} 只，本轮已暂停；"
                "30分钟后自动从缺口重试"
            )
        elif self._stop_event.is_set() and processed < len(symbols):
            status = "interrupted"
            message = f"容器停止，已保存 {processed}/{len(symbols)} 只股票，下次启动继续补齐"
        elif succeeded == 0 and failed > 0:
            status = "failed"
            message = f"本轮没有写入有效数据，{failed} 只股票请求失败"
        else:
            status = "completed"
            message = (
                f"本轮完成：成功 {succeeded} 只、无有效新数据 {empty} 只、"
                f"失败 {failed} 只，新增 {rows_added:,} 行"
            )
        self._set_state(
            status=status,
            finishedAt=finished_at,
            processedSymbols=processed,
            succeededSymbols=succeeded,
            failedSymbols=failed,
            emptySymbols=empty,
            rowsAdded=rows_added,
            failureSamples=failure_samples,
            message=message,
            coverageDate=(
                expected_date
                if status == "completed" and failed == 0
                else self._state.get("coverageDate")
            ),
        )

    def _symbols(self) -> list[str]:
        symbols = {
            path.name[:6]
            for path in self.settings.daily_root.glob("*.parquet")
            if re.fullmatch(r"\d{6}.*\.parquet", path.name)
            and path.name.startswith(MAIN_BOARD_PREFIXES)
        }
        if symbols:
            return self._prioritize_watched(sorted(symbols))
        candidates = sorted(self.settings.spot_root.glob("*_main_board.parquet"))
        if not candidates:
            return []
        try:
            frame = pd.read_parquet(candidates[-1], columns=["symbol"])
        except Exception:
            return []
        return self._prioritize_watched(sorted(
            {
                str(value).strip().zfill(6)[-6:]
                for value in frame["symbol"]
                if str(value).strip().zfill(6)[-6:].startswith(MAIN_BOARD_PREFIXES)
            }
        ))

    def _prioritize_watched(self, symbols: list[str]) -> list[str]:
        with self._state_lock:
            watched = list(reversed(self._state.get("watchedSymbols") or []))
        available = set(symbols)
        priority = [symbol for symbol in watched if symbol in available]
        selected = set(priority)
        return priority + [symbol for symbol in symbols if symbol not in selected]

    def _partition_is_complete(self, symbol: str, trading_date: str) -> bool:
        target = self.root / symbol / f"{trading_date}.parquet"
        if not target.exists():
            return False
        try:
            frame = pd.read_parquet(target, columns=["is_complete", "schema_version"])
        except Exception:
            return False
        return (
            not frame.empty
            and bool(frame["is_complete"].all())
            and int(frame["schema_version"].min()) == MINUTE_SCHEMA_VERSION
        )

    def _collect_symbol(
        self,
        symbol: str,
        *,
        closed_before: pd.Timestamp | None = None,
        attempts: int = 2,
        allow_fallback: bool = True,
    ) -> int | None:
        try:
            import akshare as ak
        except ImportError as error:
            raise RuntimeError("后端未安装akshare") from error

        last_error: Exception | None = None
        exchange = "sh" if symbol.startswith(("600", "601", "603", "605")) else "sz"
        sina_symbol = f"{exchange}{symbol}"
        for attempt in range(attempts):
            if self._stop_event.is_set():
                return None
            try:
                self._wait_for_request_slot()
                raw = ak.stock_zh_a_minute(symbol=sina_symbol, period="1", adjust="")
                frame = self._normalize(
                    raw,
                    symbol,
                    source="sina",
                    closed_before=closed_before,
                )
                self._record_provider_success()
                if frame.empty:
                    return None
                return self._persist_symbol(symbol, frame)
            except Exception as error:
                last_error = error
                self._record_provider_failure()
                if attempt < attempts - 1:
                    self._stop_event.wait(10)
        if not allow_fallback:
            assert last_error is not None
            raise last_error
        # Eastmoney is a last-resort free fallback. In some networks it is unavailable,
        # so it is attempted only after Sina retries are exhausted.
        try:
            self._wait_for_request_slot()
            raw = ak.stock_zh_a_hist_min_em(symbol=symbol, period="1", adjust="")
            frame = self._normalize(
                raw,
                symbol,
                source="eastmoney",
                closed_before=closed_before,
            )
            if not frame.empty:
                self._record_provider_success()
                return self._persist_symbol(symbol, frame)
        except Exception as eastmoney_error:
            last_error = eastmoney_error
            self._record_provider_failure()
        assert last_error is not None
        raise last_error

    def _wait_for_request_slot(self) -> None:
        with self._request_lock:
            now = time_module.monotonic()
            slot = max(now, self._next_request_at, self._provider_cooldown_until)
            wait_seconds = slot - now
            self._next_request_at = slot + self.request_interval
        if wait_seconds and self._stop_event.wait(wait_seconds):
            raise RuntimeError("采集任务已停止")

    def _record_provider_success(self) -> None:
        with self._request_lock:
            self._consecutive_provider_failures = 0

    def _record_provider_failure(self) -> None:
        with self._request_lock:
            self._consecutive_provider_failures += 1
            if self._consecutive_provider_failures >= 6:
                self._provider_cooldown_until = max(
                    self._provider_cooldown_until,
                    time_module.monotonic() + 60,
                )
                self._consecutive_provider_failures = 0

    @staticmethod
    def _normalize(
        raw: pd.DataFrame,
        symbol: str,
        *,
        source: str = "eastmoney",
        closed_before: pd.Timestamp | None = None,
    ) -> pd.DataFrame:
        frame = raw.rename(
            columns={key: value for key, value in MINUTE_COLUMNS.items() if key in raw}
        )
        required = {"timestamp", "open", "high", "low", "close", "volume", "amount"}
        if frame.empty or not required.issubset(frame.columns):
            return pd.DataFrame()
        selected_columns = [
            column for column in dict.fromkeys(MINUTE_COLUMNS.values()) if column in frame
        ]
        frame = frame[selected_columns].copy()
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
        numeric = [column for column in frame.columns if column != "timestamp"]
        for column in numeric:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
        frame = frame.dropna(subset=["timestamp", "open", "high", "low", "close"])
        if closed_before is not None:
            frame = frame[frame["timestamp"] < pd.Timestamp(closed_before)]
        valid_prices = (frame[["open", "high", "low", "close"]] > 0).all(axis=1)
        frame = frame[valid_prices].copy()
        if frame.empty:
            return frame
        # Eastmoney reports hands while Sina and the local repository use shares.
        volume_multiplier = 100 if source == "eastmoney" else 1
        frame["volume"] = frame["volume"].fillna(0) * volume_multiplier
        frame["amount"] = frame["amount"].fillna(0)
        frame["symbol"] = symbol
        frame["source"] = source
        frame["quality"] = "complete"
        frame["is_complete"] = True
        return MinuteCollector._ensure_storage_schema(frame)

    def _persist_symbol(self, symbol: str, frame: pd.DataFrame) -> int:
        added_rows = 0
        frame = self._ensure_storage_schema(frame)
        for trading_date, partition in frame.groupby("trade_date", sort=True):
            target = self.root / symbol / f"{trading_date}.parquet"
            target.parent.mkdir(parents=True, exist_ok=True)
            current = pd.read_parquet(target) if target.exists() else pd.DataFrame()
            current = self._ensure_storage_schema(current, default_symbol=symbol)
            before = len(current)
            merged = pd.concat([current, partition], ignore_index=True)
            merged = self._ensure_storage_schema(merged, default_symbol=symbol)
            merged["_quality_rank"] = merged["is_complete"].astype(int)
            merged = (
                merged.dropna(subset=["timestamp"])
                .sort_values(["timestamp", "_quality_rank"])
                .drop_duplicates("timestamp", keep="last")
                .drop(columns="_quality_rank")
                .reset_index(drop=True)
            )
            self._write_partition(merged, target)
            added_rows += max(0, len(merged) - before)
        return added_rows

    @staticmethod
    def _ensure_storage_schema(
        frame: pd.DataFrame,
        *,
        default_symbol: str = "",
    ) -> pd.DataFrame:
        if frame.empty:
            return pd.DataFrame(columns=MINUTE_STORAGE_COLUMNS)
        result = frame.copy()
        result["timestamp"] = pd.to_datetime(result.get("timestamp"), errors="coerce")
        result = result.dropna(subset=["timestamp"])
        result["trade_date"] = result["timestamp"].dt.strftime("%Y-%m-%d")
        result["symbol"] = result.get("symbol", default_symbol)
        result["symbol"] = result["symbol"].fillna(default_symbol).astype(str).str.zfill(6)
        for column in ("open", "high", "low", "close", "volume", "amount"):
            if column not in result:
                result[column] = 0
            result[column] = pd.to_numeric(result[column], errors="coerce").fillna(0)
        result["volume"] = result["volume"].round().astype("int64")
        calculated_vwap = result["amount"].where(result["volume"] > 0) / result["volume"].where(
            result["volume"] > 0
        )
        if "vwap" not in result:
            result["vwap"] = float("nan")
        existing_vwap = pd.to_numeric(result["vwap"], errors="coerce")
        result["vwap"] = existing_vwap.fillna(calculated_vwap)
        result["source"] = result.get("source", "unknown")
        result["source"] = result["source"].fillna("unknown").astype(str)
        result["quality"] = result.get("quality", "complete")
        result["quality"] = result["quality"].fillna("complete").astype(str)
        result["is_complete"] = result.get("is_complete", True)
        result["is_complete"] = result["is_complete"].fillna(True).astype(bool)
        result["frequency"] = "1m"
        result["schema_version"] = MINUTE_SCHEMA_VERSION
        return result[MINUTE_STORAGE_COLUMNS].sort_values("timestamp").reset_index(drop=True)

    @staticmethod
    def _write_partition(frame: pd.DataFrame, target) -> None:
        normalized = MinuteCollector._ensure_storage_schema(frame)
        table = pa.Table.from_pandas(
            normalized,
            schema=MINUTE_ARROW_SCHEMA,
            preserve_index=False,
            safe=False,
        )
        table = table.replace_schema_metadata(
            {
                b"dataset": b"strategy-replay-lab.minute-bars",
                b"frequency": b"1m",
                b"schema_version": str(MINUTE_SCHEMA_VERSION).encode(),
                b"volume_unit": b"shares",
                b"amount_unit": b"CNY",
                b"timezone": b"Asia/Shanghai",
            }
        )
        temporary = target.with_suffix(".parquet.tmp")
        pq.write_table(table, temporary, compression="zstd")
        os.replace(temporary, target)

    def _migrate_existing_storage(self) -> None:
        if not self.root.exists():
            return
        marker = self.root / "_schema.json"
        if marker.exists():
            try:
                payload = json.loads(marker.read_text(encoding="utf-8"))
                if int(payload.get("version", 0)) == MINUTE_SCHEMA_VERSION:
                    return
            except (OSError, ValueError, TypeError):
                pass
        files = list(self.root.glob("*/*.parquet"))
        for path in files:
            try:
                frame = pd.read_parquet(path)
                normalized = self._ensure_storage_schema(
                    frame,
                    default_symbol=path.parent.name,
                )
                self._write_partition(normalized, path)
            except Exception as error:
                logger.warning("minute schema migration failed for %s: %s", path, error)
        marker_payload = {
            "version": MINUTE_SCHEMA_VERSION,
            "frequency": "1m",
            "columns": MINUTE_STORAGE_COLUMNS,
            "volumeUnit": "shares",
            "amountUnit": "CNY",
            "timezone": "Asia/Shanghai",
            "updatedAt": datetime.now(CHINA_TIMEZONE).isoformat(timespec="seconds"),
        }
        temporary = marker.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(marker_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, marker)

    def _scan_inventory(self) -> dict[str, Any]:
        if not self.root.exists():
            return {"securities": 0, "files": 0, "rows": 0, "sizeBytes": 0, "latestDate": None}
        files = [path for path in self.root.glob("*/*.parquet") if path.stem[:4].isdigit()]
        symbols = {path.parent.name for path in files if path.parent.name.isdigit()}
        latest_date = max((path.stem for path in files), default=None)
        rows = 0
        size_bytes = 0
        for path in files:
            size_bytes += path.stat().st_size
            try:
                rows += int(pq.ParquetFile(path).metadata.num_rows)
            except Exception:
                continue
        return {
            "securities": len(symbols),
            "files": len(files),
            "rows": rows,
            "sizeBytes": size_bytes,
            "latestDate": latest_date,
        }

    def _refresh_inventory(self) -> None:
        inventory = self._scan_inventory()
        with self._state_lock:
            self._inventory = inventory

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {"status": "pending", "message": "等待首次自动采集"}
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {"status": "pending", "message": "采集状态文件损坏，已重新初始化"}

    def _set_state(self, **values: Any) -> None:
        with self._state_lock:
            self._state.update(values)
            self._persist_state_locked()

    def _persist_state(self) -> None:
        with self._state_lock:
            self._persist_state_locked()

    def _persist_state_locked(self) -> None:
        if not self.enabled and not self.root.exists():
            return
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(self._state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, self.state_path)
