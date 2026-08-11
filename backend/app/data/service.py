from __future__ import annotations

import os
import re
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from app.core.config import Settings
from app.data.daily_collector import DailyCollector
from app.data.minute_collector import MinuteCollector
from app.research.repository import ResearchRepository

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
MAIN_BOARD_PREFIXES = ("000", "001", "002", "003", "600", "601", "603", "605")


class DataService:
    """Web-facing data inventory and honest asynchronous refresh jobs."""

    def __init__(self, settings: Settings, repository: ResearchRepository) -> None:
        self.settings = settings
        self.repository = repository
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="data-refresh")
        self._submit_lock = threading.Lock()
        self.daily_collector = DailyCollector(settings)
        self.minute_collector = MinuteCollector(settings)

    def start_background_tasks(self) -> None:
        self.daily_collector.start()
        self.minute_collector.start()

    def shutdown(self) -> None:
        self.daily_collector.shutdown()
        self.minute_collector.shutdown()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def watch_minute_symbol(self, symbol: str) -> None:
        self.minute_collector.watch_symbol(symbol)

    def status(self) -> dict[str, Any]:
        valuation_files = list(self.settings.valuation_root.glob("*.parquet"))
        valuation_symbols = {path.name[:6] for path in valuation_files if path.name[:6].isdigit()}
        spot_files = list(self.settings.spot_root.glob("*.parquet"))
        spot_dates = [self._date_from_name(path.name) for path in spot_files]
        latest_spot_date = max((item for item in spot_dates if item), default=None)
        latest_spot = self._latest_file_for_date(spot_files, latest_spot_date)
        spot_securities = self._row_count(latest_spot)
        return {
            "datasets": {
                "daily": self.daily_collector.status(),
                "valuation": {
                    "status": "ready" if valuation_files else "missing",
                    "securities": len(valuation_symbols),
                    "files": len(valuation_files),
                    "latestDate": self._latest_parquet_date(valuation_files),
                },
                "spot": {
                    "status": "ready" if spot_files else "missing",
                    "snapshots": len({item for item in spot_dates if item}),
                    "securities": spot_securities,
                    "latestDate": latest_spot_date,
                },
                "minute1m": self.minute_collector.status(),
            },
            "journal": self._journal_status(),
            "research": self._research_status(),
        }

    @staticmethod
    def _date_from_name(name: str) -> str | None:
        matches = re.findall(r"(20\d{2})[-_]?([01]\d)[-_]?([0-3]\d)", name)
        if not matches:
            return None
        year, month, day = matches[-1]
        return f"{year}-{month}-{day}"

    @staticmethod
    def _latest_file_for_date(files: list[Path], date_value: str | None) -> Path | None:
        if not files or date_value is None:
            return None
        matching = [path for path in files if date_value in path.name]
        if not matching:
            matching = files
        return max(matching, key=lambda path: path.stat().st_mtime)

    @staticmethod
    def _row_count(path: Path | None) -> int:
        if path is None:
            return 0
        try:
            import pyarrow.parquet as pq

            return int(pq.ParquetFile(path).metadata.num_rows)
        except Exception:
            return 0

    @staticmethod
    def _latest_parquet_date(files: list[Path]) -> str | None:
        if not files:
            return None
        # Valuation files are refreshed as a cohort. The newest file is a cheap, truthful probe.
        path = max(files, key=lambda item: item.stat().st_mtime)
        try:
            values = pd.read_parquet(path, columns=["date"])
            latest = pd.to_datetime(values["date"], errors="coerce").max()
            return latest.date().isoformat() if pd.notna(latest) else None
        except Exception:
            return None

    def _journal_status(self) -> dict[str, Any]:
        path = self.settings.journal_db
        result = {
            "exists": path.exists(),
            "trades": 0,
            "totalTrades": 0,
            "voidedTrades": 0,
            "lastTradeDate": None,
            "sizeBytes": path.stat().st_size if path.exists() else 0,
        }
        if not path.exists():
            return result
        try:
            with sqlite3.connect(path) as connection:
                row = connection.execute(
                    """
                    SELECT
                        SUM(CASE WHEN status='active' THEN 1 ELSE 0 END),
                        COUNT(*),
                        SUM(CASE WHEN status='voided' THEN 1 ELSE 0 END),
                        MAX(CASE WHEN status='active' THEN trade_date END)
                    FROM trades
                    """
                ).fetchone()
            result.update(
                {
                    "trades": int(row[0] or 0),
                    "totalTrades": int(row[1] or 0),
                    "voidedTrades": int(row[2] or 0),
                    "lastTradeDate": row[3],
                }
            )
        except sqlite3.Error:
            pass
        return result

    def _research_status(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        with self.repository._connect() as connection:
            for key, table in (
                ("backtestRuns", "backtest_runs"),
                ("trainingSessions", "training_sessions"),
                ("decisions", "training_decisions"),
            ):
                counts[key] = int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        return counts

    def refresh(self, dataset: str, force: bool = False) -> dict[str, Any]:
        if dataset not in {"spot", "daily"}:
            raise ValueError("当前Web刷新只支持spot实时快照或daily日线")
        job = self.repository.create_data_job(dataset)
        with self._submit_lock:
            self._executor.submit(self._run_job, job["jobId"], dataset, force)
        return job

    def _run_job(self, job_id: str, dataset: str, force: bool) -> None:
        initial_message = "正在更新前复权日线" if dataset == "daily" else "正在获取A股行情"
        self.repository.update_data_job(job_id, status="running", message=initial_message)
        try:
            if dataset == "daily":
                result = self.daily_collector.run_once(force=force, resume=not force)
            else:
                result = self._refresh_spot(force)
        except Exception as error:  # network/provider failures must remain visible to the UI
            self.repository.update_data_job(
                job_id,
                status="failed",
                message=f"数据刷新失败: {type(error).__name__}: {error}",
            )
            return
        if dataset == "daily":
            job_status = "completed" if result.get("complete") else "failed"
            message = result.get("message") or "日线更新任务已结束"
        else:
            job_status = "completed"
            message = "行情快照已更新"
        self.repository.update_data_job(
            job_id, status=job_status, message=message, result=result
        )

    def _refresh_spot(self, force: bool) -> dict[str, Any]:
        snapshot_date = date.today().isoformat()
        all_path = self.settings.spot_root / f"{snapshot_date}.parquet"
        main_path = self.settings.spot_root / f"{snapshot_date}_main_board.parquet"
        if all_path.exists() and main_path.exists() and not force:
            return {
                "date": snapshot_date,
                "cached": True,
                "securities": self._row_count(all_path),
                "mainBoardSecurities": self._row_count(main_path),
            }
        try:
            import akshare as ak
        except ImportError as error:
            raise RuntimeError("后端未安装akshare，无法刷新行情") from error
        try:
            raw = ak.stock_zh_a_spot_em()
        except Exception:
            raw = ak.stock_zh_a_spot()
        frame = raw.rename(
            columns={key: value for key, value in SPOT_COLUMNS.items() if key in raw}
        )
        if not {"symbol", "name"}.issubset(frame.columns):
            raise ValueError("行情提供方返回字段不完整，缺少代码或名称")
        frame = frame.copy()
        frame["symbol"] = frame["symbol"].astype(str).str.strip().str.zfill(6).str[-6:]
        frame["name"] = frame["name"].fillna("").astype(str)
        numeric_columns = (
            "price",
            "change_pct",
            "change",
            "volume",
            "amount",
            "turnover_rate",
            "pe",
            "pb",
        )
        for column in numeric_columns:
            if column in frame:
                frame[column] = pd.to_numeric(frame[column], errors="coerce")
        frame = frame.drop_duplicates("symbol", keep="last").reset_index(drop=True)
        if frame.empty:
            raise ValueError("行情提供方返回空数据")
        main = frame[
            frame["symbol"].str.startswith(MAIN_BOARD_PREFIXES)
            & ~frame["name"].str.contains(r"ST|退", regex=True, na=False)
        ].copy()
        self.settings.spot_root.mkdir(parents=True, exist_ok=True)
        self._atomic_parquet(frame, all_path)
        self._atomic_parquet(main, main_path)
        return {
            "date": snapshot_date,
            "cached": False,
            "securities": len(frame),
            "mainBoardSecurities": len(main),
        }

    @staticmethod
    def _atomic_parquet(frame: pd.DataFrame, target: Path) -> None:
        temporary = target.with_suffix(target.suffix + ".tmp")
        frame.to_parquet(temporary, index=False)
        os.replace(temporary, target)
