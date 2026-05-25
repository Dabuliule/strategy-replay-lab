from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from main_wave_selector.data.cache import ParquetCache
from main_wave_selector.data.normalizer import DataNormalizer
from main_wave_selector.data.provider import AkShareProvider, normalize_symbol


class MarketDataRepository:
    def __init__(
        self,
        provider: AkShareProvider | None = None,
        cache: ParquetCache | None = None,
        normalizer: DataNormalizer | None = None,
        cache_enabled: bool = True,
        refresh_cache: bool = False,
    ) -> None:
        self.provider = provider or AkShareProvider()
        self.cache = cache or ParquetCache()
        self.normalizer = normalizer or DataNormalizer()
        self.cache_enabled = cache_enabled
        self.refresh_cache = refresh_cache

    def get_a_share_spot(self, run_date: date | None = None) -> pd.DataFrame:
        cache_date = run_date or date.today()
        cache_key = Path("spot") / f"{cache_date.isoformat()}.parquet"
        cached = self._read_cache(cache_key)
        if cached is not None:
            return cached

        raw = self.provider.get_a_share_spot()
        normalized = self.normalizer.normalize_spot(raw)
        self._validate(normalized, required={"symbol", "name", "price"}, dataset="spot")
        self._write_cache(cache_key, normalized)
        return normalized

    def get_daily_bars(
        self,
        symbol: str,
        start_date: str,
        end_date: str,
        adjust: str = "qfq",
    ) -> pd.DataFrame:
        code = normalize_symbol(symbol)
        cache_key = Path("daily") / adjust / f"{code}_{start_date}_{end_date}.parquet"
        cached = self._read_cache(cache_key)
        if cached is not None:
            return cached

        raw = self.provider.get_daily_bars(code, start_date, end_date, adjust)
        normalized = self.normalizer.normalize_daily(raw, code)
        self._validate(normalized, required={"date", "symbol", "open", "close", "high", "low"}, dataset=f"daily {code}")
        self._write_cache(cache_key, normalized)
        return normalized

    def _read_cache(self, key: Path) -> pd.DataFrame | None:
        if not self.cache_enabled or self.refresh_cache:
            return None
        return self.cache.read(key)

    def _write_cache(self, key: Path, frame: pd.DataFrame) -> None:
        if self.cache_enabled:
            self.cache.write(key, frame)

    @staticmethod
    def _validate(frame: pd.DataFrame, required: set[str], dataset: str) -> None:
        missing = sorted(required.difference(frame.columns))
        if missing:
            raise ValueError(f"{dataset} data missing required columns: {', '.join(missing)}")
        if frame.empty:
            raise ValueError(f"{dataset} data is empty")
