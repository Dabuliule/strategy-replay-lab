from __future__ import annotations

import pandas as pd
import pytest

from main_wave_selector.selection.backtest import ShortTermBacktestConfig, backtest_short_term
from main_wave_selector.selection.main_wave import MainWaveConfig, select_main_wave
from main_wave_selector.selection.short_term import ShortTermConfig, select_short_term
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


def test_select_short_term_filters_overheated_and_hot_signal_day():
    dates = pd.date_range("2024-01-01", periods=90, freq="D")
    candidate_close = [10 + index * 0.13 for index in range(90)]
    overheated_close = [10 + index * 0.35 for index in range(90)]
    weak_close = [10 + index * 0.01 for index in range(90)]
    rows = []
    for symbol, values, open_multiplier in [
        ("000001", candidate_close, 0.99),
        ("002001", overheated_close, 0.99),
        ("002002", candidate_close, 0.92),
        ("300750", candidate_close, 0.99),
        ("600519", weak_close, 0.99),
    ]:
        for current_date, close in zip(dates, values, strict=True):
            rows.append(
                {
                    "date": current_date,
                    "symbol": symbol,
                    "open": close * open_multiplier,
                    "close": close,
                    "high": close * 1.01,
                    "low": close * 0.98,
                    "amount": 100_000_000,
                }
            )
    daily = pd.DataFrame(rows)
    spot = pd.DataFrame(
        {
            "symbol": ["000001", "002001", "002002", "300750", "600519"],
            "name": ["平安银行", "新和成", "鸿达兴业", "宁德时代", "贵州茅台"],
        }
    )

    candidates = select_short_term(
        daily,
        spot=spot,
        config=ShortTermConfig(min_return_20d=5, max_return_20d=20, min_return_60d=10),
    )

    assert candidates["symbol"].tolist() == ["000001"]
    assert candidates.loc[0, "signal_day_return"] > 0


def test_select_short_term_requires_open_column():
    daily = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=90, freq="D"),
            "symbol": ["000001"] * 90,
            "close": [10 + index * 0.13 for index in range(90)],
            "high": [10 + index * 0.13 for index in range(90)],
        }
    )

    with pytest.raises(ValueError, match="open"):
        select_short_term(daily)


def test_backtest_short_term_uses_small_gap_and_adaptive_exit():
    dates = pd.date_range("2024-01-01", periods=90, freq="D")
    close_values = [10 + index * 0.13 for index in range(90)]
    rows = []
    for index, (current_date, close) in enumerate(zip(dates, close_values, strict=True)):
        open_price = close * 0.99
        if index == 86:
            previous_close = close_values[index - 1]
            open_price = previous_close * 1.004
        if index == 87:
            open_price = close_values[85] * 1.004 * 1.01
        rows.append(
            {
                "date": current_date,
                "symbol": "000001",
                "open": open_price,
                "close": close,
                "high": close * 1.01,
                "low": close * 0.98,
                "amount": 100_000_000,
            }
        )
    daily = pd.DataFrame(rows)

    trades, summary = backtest_short_term(
        daily,
        strategy_config=ShortTermConfig(min_return_20d=5, max_return_20d=30, min_return_60d=10),
        backtest_config=ShortTermBacktestConfig(max_open_gap=0.5, top=3),
    )

    assert len(trades) >= 1
    assert trades.iloc[-1]["exit_reason"] == "t2_open_profit"
    assert trades.iloc[-1]["open_gap_pct"] <= 0.5
    assert summary["trades"] == len(trades)
