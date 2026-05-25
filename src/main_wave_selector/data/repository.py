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
        requested_start = pd.to_datetime(start_date, format="%Y%m%d")
        requested_end = pd.to_datetime(end_date, format="%Y%m%d")
        cache_key = Path("daily") / adjust / f"{code}.parquet"
        cached = self._read_cache(cache_key)

        if cached is None:
            fetched = self._fetch_daily_bars(code, start_date, end_date, adjust)
            self._write_cache(cache_key, fetched)
            return self._slice_daily(fetched, requested_start, requested_end)

        cached = self._prepare_cached_daily(cached, code)
        pieces = [cached]
        cache_start = pd.to_datetime(cached["date"], errors="coerce").min()
        cache_end = pd.to_datetime(cached["date"], errors="coerce").max()

        if pd.isna(cache_start) or pd.isna(cache_end):
            fetched = self._fetch_daily_bars(code, start_date, end_date, adjust)
            self._write_cache(cache_key, fetched)
            return self._slice_daily(fetched, requested_start, requested_end)

        if requested_start < cache_start:
            before_end = (cache_start - pd.Timedelta(days=1)).strftime("%Y%m%d")
            pieces.append(self._fetch_daily_bars(code, start_date, before_end, adjust))

        if requested_end > cache_end:
            after_start = (cache_end + pd.Timedelta(days=1)).strftime("%Y%m%d")
            pieces.append(self._fetch_daily_bars(code, after_start, end_date, adjust))

        merged = self._merge_daily(pieces)
        self._write_cache(cache_key, merged)
        return self._slice_daily(merged, requested_start, requested_end)

    def _read_cache(self, key: Path) -> pd.DataFrame | None:
        if not self.cache_enabled or self.refresh_cache:
            return None
        return self.cache.read(key)

    def _write_cache(self, key: Path, frame: pd.DataFrame) -> None:
        if self.cache_enabled:
            self.cache.write(key, frame)

    def _fetch_daily_bars(self, code: str, start_date: str, end_date: str, adjust: str) -> pd.DataFrame:
        raw = self.provider.get_daily_bars(code, start_date, end_date, adjust)
        normalized = self.normalizer.normalize_daily(raw, code)
        self._validate(normalized, required={"date", "symbol", "open", "close", "high", "low"}, dataset=f"daily {code}")
        return normalized

    @staticmethod
    def _prepare_cached_daily(frame: pd.DataFrame, code: str) -> pd.DataFrame:
        prepared = frame.copy()
        prepared["date"] = pd.to_datetime(prepared["date"], errors="coerce").dt.date
        prepared["symbol"] = code
        return prepared

    @staticmethod
    def _merge_daily(frames: list[pd.DataFrame]) -> pd.DataFrame:
        merged = pd.concat([frame for frame in frames if not frame.empty], ignore_index=True)
        merged["date"] = pd.to_datetime(merged["date"], errors="coerce")
        merged = merged.dropna(subset=["date"])
        merged = merged.sort_values(["symbol", "date"]).drop_duplicates(["symbol", "date"], keep="last")
        merged["date"] = merged["date"].dt.date
        return merged.reset_index(drop=True)

    @staticmethod
    def _slice_daily(frame: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
        sliced = frame.copy()
        dates = pd.to_datetime(sliced["date"], errors="coerce")
        return sliced[(dates >= start) & (dates <= end)].reset_index(drop=True)

    @staticmethod
    def _validate(frame: pd.DataFrame, required: set[str], dataset: str) -> None:
        missing = sorted(required.difference(frame.columns))
        if missing:
            raise ValueError(f"{dataset} data missing required columns: {', '.join(missing)}")
        if frame.empty:
            raise ValueError(f"{dataset} data is empty")
