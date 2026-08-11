from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from threading import RLock

import pandas as pd


@dataclass(frozen=True)
class Security:
    symbol: str
    name: str


class LocalMarketData:
    """Read the existing per-security adjusted daily Parquet cache."""

    def __init__(self, daily_root: Path, spot_root: Path) -> None:
        self.daily_root = Path(daily_root)
        self.spot_root = Path(spot_root)
        self._files: dict[str, tuple[Path, ...]] = {}
        self._names: dict[str, str] = {}
        self._frame_cache: dict[
            str, tuple[tuple[tuple[str, int, int], ...], pd.DataFrame]
        ] = {}
        self._catalog_lock = RLock()
        self._daily_root_mtime_ns = 0
        self.refresh_catalog()

    def refresh_catalog(self) -> None:
        """Refresh file and security-name indexes after local datasets change."""

        files = self._discover_daily_files()
        names = self._load_names()
        try:
            directory_mtime = self.daily_root.stat().st_mtime_ns
        except FileNotFoundError:
            directory_mtime = 0
        with self._catalog_lock:
            # Swap complete dictionaries so concurrent readers never observe a partial refresh.
            self._files = files
            self._names = names
            self._daily_root_mtime_ns = directory_mtime
            available = set(files)
            self._frame_cache = {
                symbol: cached
                for symbol, cached in self._frame_cache.items()
                if symbol in available and cached[0] == self._signature(files[symbol])
            }

    def _discover_daily_files(self) -> dict[str, tuple[Path, ...]]:
        grouped: dict[str, list[Path]] = {}
        for path in self.daily_root.glob("*.parquet"):
            symbol = path.name[:6]
            if len(symbol) != 6 or not symbol.isdigit():
                continue
            grouped.setdefault(symbol, []).append(path)
        if not grouped:
            raise FileNotFoundError(f"No daily Parquet files found in {self.daily_root}")
        # Older caches contain several overlapping ranges per security. All ranges are kept;
        # load_daily resolves overlaps using the newest file as the authoritative copy.
        return {
            symbol: tuple(sorted(paths, key=self._partition_order))
            for symbol, paths in grouped.items()
        }

    @staticmethod
    def _partition_order(path: Path) -> tuple[int, int, str]:
        live_priority = 1 if path.stem.endswith("_live_qfq") else 0
        try:
            return live_priority, path.stat().st_mtime_ns, path.name
        except FileNotFoundError:
            return live_priority, 0, path.name

    @staticmethod
    def _signature(paths: tuple[Path, ...]) -> tuple[tuple[str, int, int], ...]:
        signature: list[tuple[str, int, int]] = []
        for path in paths:
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            signature.append((path.name, stat.st_mtime_ns, stat.st_size))
        return tuple(signature)

    def _refresh_if_directory_changed(self) -> None:
        try:
            current_mtime = self.daily_root.stat().st_mtime_ns
        except FileNotFoundError:
            current_mtime = 0
        if current_mtime != self._daily_root_mtime_ns:
            self.refresh_catalog()

    def _load_names(self) -> dict[str, str]:
        # Prefer the full-market snapshot: the main-board snapshot is already stripped of
        # ST/delisting names and therefore cannot safely drive exclusion rules downstream.
        candidates = sorted(
            path
            for path in self.spot_root.glob("*.parquet")
            if not path.stem.endswith("_main_board")
        )
        if not candidates:
            candidates = sorted(self.spot_root.glob("*_main_board.parquet"))
        if not candidates:
            return {}
        frame = pd.read_parquet(candidates[-1], columns=["symbol", "name"])
        frame["symbol"] = frame["symbol"].astype(str).str.zfill(6)
        return (
            frame.dropna(subset=["symbol"])
            .drop_duplicates("symbol", keep="last")
            .set_index("symbol")["name"]
            .fillna("")
            .astype(str)
            .to_dict()
        )

    def securities(self) -> list[Security]:
        self._refresh_if_directory_changed()
        with self._catalog_lock:
            symbols = sorted(self._files)
            names = dict(self._names)
        return [
            Security(symbol=symbol, name=names.get(symbol, symbol))
            for symbol in symbols
        ]

    def name_for(self, symbol: str) -> str:
        self._refresh_if_directory_changed()
        code = str(symbol).zfill(6)
        with self._catalog_lock:
            return self._names.get(code, code)

    def load_daily(self, symbol: str) -> pd.DataFrame:
        self._refresh_if_directory_changed()
        code = str(symbol).zfill(6)
        with self._catalog_lock:
            paths = self._files.get(code)
        if not paths:
            raise KeyError(f"No daily data found for {code}")
        paths = tuple(sorted(paths, key=self._partition_order))
        signature = self._signature(paths)
        with self._catalog_lock:
            cached = self._frame_cache.get(code)
            if cached is not None and cached[0] == signature:
                return cached[1]

        columns = [
            "date",
            "symbol",
            "open",
            "close",
            "high",
            "low",
            "volume",
            "amount",
            "change_pct",
            "turnover_rate",
        ]
        partitions: list[pd.DataFrame] = []
        errors: list[Exception] = []
        for precedence, path in enumerate(paths):
            try:
                source = pd.read_parquet(path)
            except Exception as error:
                errors.append(error)
                continue
            selected = source[[column for column in columns if column in source.columns]].copy()
            selected["_partition_precedence"] = precedence
            partitions.append(selected)
        if not partitions:
            detail = f": {errors[-1]}" if errors else ""
            raise ValueError(f"No readable daily partitions found for {code}{detail}")

        frame = pd.concat(partitions, ignore_index=True, sort=False)
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
        frame["symbol"] = code
        for column in columns[2:]:
            if column in frame:
                frame[column] = pd.to_numeric(frame[column], errors="coerce")
        frame = frame.dropna(subset=["date", "open", "close", "high", "low", "volume"])
        frame = frame[(frame["close"] > 0) & (frame["volume"] > 0)]
        frame = (
            frame.sort_values(["date", "_partition_precedence"])
            .drop_duplicates("date", keep="last")
            .drop(columns="_partition_precedence")
            .reset_index(drop=True)
        )
        with self._catalog_lock:
            self._frame_cache[code] = (signature, frame)
        return frame

    def revision_for(self, symbols: list[str]) -> int:
        """Return a cheap revision fingerprint for the selected daily files."""

        self._refresh_if_directory_changed()
        revision = 1_469_598_103_934_665_603
        for symbol in sorted(set(symbols)):
            with self._catalog_lock:
                paths = self._files.get(str(symbol).zfill(6))
            if not paths:
                continue
            for path in paths:
                try:
                    stat = path.stat()
                except FileNotFoundError:
                    continue
                revision ^= stat.st_mtime_ns ^ stat.st_size
                revision *= 1_099_511_628_211
                revision &= (1 << 64) - 1
        return revision

    @staticmethod
    def bar_on_or_before(frame: pd.DataFrame, selected_date: pd.Timestamp) -> pd.Series:
        eligible = frame[frame["date"] <= selected_date]
        if eligible.empty:
            raise ValueError("所选日期早于该股票第一条行情")
        return eligible.iloc[-1]


def trading_date_at_offset(
    frame: pd.DataFrame, current_date: pd.Timestamp, offset: int
) -> pd.Timestamp:
    dates = pd.DatetimeIndex(pd.to_datetime(frame["date"]).drop_duplicates().sort_values())
    if dates.empty:
        raise ValueError("日线数据为空")
    current_position = int(dates.searchsorted(pd.Timestamp(current_date), side="right") - 1)
    if current_position < 0:
        raise ValueError("当前日期早于第一条行情")
    target_position = min(max(current_position + offset, 0), len(dates) - 1)
    return pd.Timestamp(dates[target_position])
