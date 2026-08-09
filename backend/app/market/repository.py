from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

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
        self._files = self._discover_daily_files()
        self._names = self._load_names()

    def _discover_daily_files(self) -> dict[str, Path]:
        files: dict[str, Path] = {}
        for path in self.daily_root.glob("*.parquet"):
            symbol = path.name[:6]
            if len(symbol) != 6 or not symbol.isdigit():
                continue
            current = files.get(symbol)
            if current is None or path.stat().st_size > current.stat().st_size:
                files[symbol] = path
        if not files:
            raise FileNotFoundError(f"No daily Parquet files found in {self.daily_root}")
        return files

    def _load_names(self) -> dict[str, str]:
        candidates = sorted(self.spot_root.glob("*_main_board.parquet"))
        if not candidates:
            candidates = sorted(self.spot_root.glob("*.parquet"))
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
        return [
            Security(symbol=symbol, name=self._names.get(symbol, symbol))
            for symbol in sorted(self._files)
        ]

    def name_for(self, symbol: str) -> str:
        code = str(symbol).zfill(6)
        return self._names.get(code, code)

    def load_daily(self, symbol: str) -> pd.DataFrame:
        code = str(symbol).zfill(6)
        path = self._files.get(code)
        if path is None:
            raise KeyError(f"No daily data found for {code}")
        source = pd.read_parquet(path)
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
        frame = source[[column for column in columns if column in source.columns]].copy()
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
        frame["symbol"] = code
        for column in columns[2:]:
            if column in frame:
                frame[column] = pd.to_numeric(frame[column], errors="coerce")
        frame = frame.dropna(subset=["date", "open", "close", "high", "low", "volume"])
        frame = frame[(frame["close"] > 0) & (frame["volume"] > 0)]
        return frame.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)

    def revision_for(self, symbols: list[str]) -> int:
        """Return a cheap revision fingerprint for the selected daily files."""

        revision = 1_469_598_103_934_665_603
        for symbol in sorted(set(symbols)):
            path = self._files.get(str(symbol).zfill(6))
            if path is None:
                continue
            stat = path.stat()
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
