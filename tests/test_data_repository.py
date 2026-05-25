from __future__ import annotations

import pandas as pd

from main_wave_selector.data.cache import ParquetCache
from main_wave_selector.data.repository import MarketDataRepository


class FakeProvider:
    def __init__(self) -> None:
        self.daily_calls = 0
        self.daily_requests: list[tuple[str, str, str, str]] = []

    def get_a_share_spot(self) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "代码": ["1", "600519"],
                "名称": ["平安银行", "贵州茅台"],
                "最新价": ["10.5", "1600.0"],
            }
        )

    def get_daily_bars(self, symbol: str, start_date: str, end_date: str, adjust: str = "qfq") -> pd.DataFrame:
        self.daily_calls += 1
        self.daily_requests.append((symbol, start_date, end_date, adjust))
        return pd.DataFrame(
            {
                "日期": pd.date_range(start_date, end_date, freq="D").strftime("%Y-%m-%d").tolist(),
                "开盘": [10] * len(pd.date_range(start_date, end_date, freq="D")),
                "收盘": [11] * len(pd.date_range(start_date, end_date, freq="D")),
                "最高": [12] * len(pd.date_range(start_date, end_date, freq="D")),
                "最低": [9] * len(pd.date_range(start_date, end_date, freq="D")),
                "成交量": [1000] * len(pd.date_range(start_date, end_date, freq="D")),
            }
        )


def test_spot_data_is_normalized(tmp_path):
    repository = MarketDataRepository(provider=FakeProvider(), cache=ParquetCache(tmp_path))

    frame = repository.get_a_share_spot()

    assert list(frame.columns) == [
        "symbol",
        "name",
        "price",
        "change_pct",
        "change",
        "volume",
        "amount",
        "turnover_rate",
        "pe",
        "pb",
    ]
    assert list(frame["symbol"]) == ["000001", "600519"]
    assert list(frame["name"]) == ["平安银行", "贵州茅台"]
    assert frame["price"].tolist() == [10.5, 1600.0]


def test_daily_data_is_cached(tmp_path):
    provider = FakeProvider()
    repository = MarketDataRepository(provider=provider, cache=ParquetCache(tmp_path))

    first = repository.get_daily_bars("1", "20240101", "20240101")
    second = repository.get_daily_bars("000001", "20240101", "20240101")

    assert provider.daily_calls == 1
    assert list(first.columns) == [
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
    assert list(second.columns) == list(first.columns)
    assert first.loc[0, "symbol"] == "000001"
    assert second.loc[0, "symbol"] == "000001"
    assert first.loc[0, "close"] == second.loc[0, "close"] == 11


def test_daily_cache_fetches_only_missing_tail(tmp_path):
    provider = FakeProvider()
    repository = MarketDataRepository(provider=provider, cache=ParquetCache(tmp_path))

    first = repository.get_daily_bars("000001", "20240101", "20240103")
    second = repository.get_daily_bars("000001", "20240101", "20240105")

    assert len(first) == 3
    assert len(second) == 5
    assert provider.daily_requests == [
        ("000001", "20240101", "20240103", "qfq"),
        ("000001", "20240104", "20240105", "qfq"),
    ]
