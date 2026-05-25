from __future__ import annotations

import pandas as pd

from main_wave_selector.selection.main_wave import MainWaveConfig, select_main_wave
from main_wave_selector.selection.universe import filter_main_board, is_main_board_symbol


def test_main_board_symbol_filter():
    assert is_main_board_symbol("000001")
    assert is_main_board_symbol("600519")
    assert is_main_board_symbol("002594")
    assert not is_main_board_symbol("300750")
    assert not is_main_board_symbol("688981")
    assert not is_main_board_symbol("830799")


def test_filter_main_board_excludes_st_names():
    frame = pd.DataFrame(
        {
            "symbol": ["000001", "300750", "600001", "688981"],
            "name": ["平安银行", "宁德时代", "ST测试", "中芯国际"],
        }
    )

    filtered = filter_main_board(frame)

    assert filtered["symbol"].tolist() == ["000001"]


def test_select_main_wave_prefers_main_board_trend_candidates():
    dates = pd.date_range("2024-01-01", periods=90, freq="D")
    trend_close = [10 + index * 0.15 for index in range(90)]
    weak_close = [10 + index * 0.01 for index in range(90)]
    rows = []
    for symbol, values in [("000001", trend_close), ("300750", trend_close), ("600519", weak_close)]:
        for current_date, close in zip(dates, values, strict=True):
            rows.append(
                {
                    "date": current_date,
                    "symbol": symbol,
                    "open": close * 0.99,
                    "close": close,
                    "high": close * 1.01,
                    "low": close * 0.98,
                    "amount": 100_000_000,
                }
            )
    daily = pd.DataFrame(rows)
    spot = pd.DataFrame(
        {
            "symbol": ["000001", "300750", "600519"],
            "name": ["平安银行", "宁德时代", "贵州茅台"],
        }
    )

    candidates = select_main_wave(
        daily,
        spot=spot,
        config=MainWaveConfig(min_return_20d=5, min_return_60d=10),
    )

    assert candidates["symbol"].tolist() == ["000001"]
