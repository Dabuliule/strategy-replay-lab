from __future__ import annotations

import pandas as pd

from main_wave_selector.data.cache import ParquetCache
from main_wave_selector.data.repository import MarketDataRepository


class FakeProvider:
    def __init__(self) -> None:
        self.daily_calls = 0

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
        return pd.DataFrame(
            {
                "日期": ["2024-01-02"],
                "开盘": [10],
                "收盘": [11],
                "最高": [12],
                "最低": [9],
                "成交量": [1000],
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

    first = repository.get_daily_bars("1", "20240101", "20240131")
    second = repository.get_daily_bars("000001", "20240101", "20240131")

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
