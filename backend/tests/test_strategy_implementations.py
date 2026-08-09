from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.strategies.implementations.close_breakout_confirmation import (
    BreakoutExitConfig,
    evaluate_dynamic_exits,
)
from app.strategies.implementations.close_breakout_confirmation import (
    add_features as add_close_breakout_features,
)
from app.strategies.implementations.close_breakout_confirmation import (
    evaluate_signals as evaluate_close_breakout_signals,
)
from app.strategies.implementations.close_breakout_confirmation import (
    signal_mask as close_breakout_signal_mask,
)
from app.strategies.implementations.fees import (
    DEFAULT_FEE_SCHEDULE,
    buy_cash_required,
    net_return,
    sell_cash_received,
)
from app.strategies.implementations.low_pe_kdj import (
    LowPeKdjConfig,
    attach_point_in_time_pe,
    entry_signal_mask,
    exit_signal_mask,
)
from app.strategies.implementations.low_pe_kdj import (
    add_features as add_kdj_features,
)
from app.strategies.implementations.low_pe_kdj import (
    evaluate_signals as evaluate_kdj_signals,
)
from app.strategies.implementations.low_valuation_volume_record import (
    add_features as add_volume_record_features,
)
from app.strategies.implementations.low_valuation_volume_record import (
    attach_point_in_time_valuation,
)
from app.strategies.implementations.low_valuation_volume_record import (
    evaluate_signals as evaluate_volume_record_signals,
)
from app.strategies.implementations.low_valuation_volume_record import (
    signal_mask as volume_record_signal_mask,
)
from app.strategies.implementations.persistent_low_turnover_breakout import (
    add_features as add_low_turnover_features,
)
from app.strategies.implementations.persistent_low_turnover_breakout import (
    evaluate_signals as evaluate_low_turnover_signals,
)
from app.strategies.implementations.persistent_low_turnover_breakout import (
    signal_mask as low_turnover_signal_mask,
)


def test_fee_schedule_is_wan_0_9_no_minimum_and_round_trip_is_net() -> None:
    schedule = DEFAULT_FEE_SCHEDULE
    assert schedule.commission_rate == pytest.approx(0.00009)
    assert schedule.buy_rate == pytest.approx(0.00010)
    assert schedule.sell_rate == pytest.approx(0.00060)
    assert buy_cash_required(10.0, 100) == pytest.approx(1_000.10)
    assert sell_cash_received(10.0, 100) == pytest.approx(999.40)
    assert net_return(10.0, 10.0) == pytest.approx(999.40 / 1_000.10 - 1)


def test_persistent_low_turnover_signal_uses_only_prior_state() -> None:
    size = 130
    signal_index = 121
    dates = pd.date_range("2020-01-01", periods=size, freq="B")
    frame = pd.DataFrame(
        {
            "date": dates,
            "symbol": "600001",
            "name": "测试股份",
            "open": 10.0,
            "high": 10.1,
            "low": 9.9,
            "close": 10.0,
            "volume": 1_000.0,
            "amount": 10_000_000.0,
            "change_pct": 0.0,
            "turnover_rate": 1.0,
            "trade_status": 1,
            "is_st": 0,
        }
    )
    frame.loc[61:100, "volume"] = 1_000.0
    frame.loc[101:115, "volume"] = 500.0
    frame.loc[116:120, "volume"] = 300.0
    frame.loc[signal_index, ["open", "high", "low", "close"]] = [
        10.0,
        10.4,
        9.95,
        10.3,
    ]
    frame.loc[signal_index, ["volume", "amount", "change_pct"]] = [
        600.0,
        150_000_000.0,
        3.0,
    ]
    frame.loc[signal_index + 1, "close"] = 11.0

    featured = add_low_turnover_features(frame)
    mask = low_turnover_signal_mask(featured)
    assert mask.sum() == 1
    assert mask.iloc[signal_index]
    assert featured.loc[signal_index, "prior_volume_5_to_20"] < 0.90
    assert featured.loc[signal_index, "prior_volume_20_to_60"] < 0.80

    prefix = add_low_turnover_features(frame.iloc[: signal_index + 1])
    point_in_time_columns = [
        "prior_volume_ma5",
        "prior_volume_ma20",
        "prior_volume_ma60",
        "prior_turnover_ma20",
        "prior_return120_pct",
        "prior_range120_pct",
        "breakout_volume_multiple",
    ]
    pd.testing.assert_series_equal(
        featured.loc[signal_index, point_in_time_columns],
        prefix.iloc[-1][point_in_time_columns].astype(float),
        check_names=False,
    )

    events = evaluate_low_turnover_signals(featured, horizons=(1,))
    assert len(events) == 1
    assert events.iloc[0]["exit_1d_date"] == dates[signal_index + 1]
    assert events.iloc[0]["return_1d_pct"] == pytest.approx(net_return(10.3, 11.0) * 100)


def test_close_breakout_rules_and_evaluation_at_close() -> None:
    size = 130
    signal_index = 121
    closes = 10 + np.arange(size) * 0.001
    frame = pd.DataFrame(
        {
            "date": pd.date_range("2021-01-01", periods=size, freq="B"),
            "symbol": "000001",
            "name": "平安银行",
            "open": closes - 0.005,
            "high": closes + 0.02,
            "low": closes - 0.02,
            "close": closes,
            "volume": 100.0,
            "trade_status": 1,
            "is_st": 0,
        }
    )
    frame.loc[signal_index, ["open", "high", "low", "close", "volume"]] = [
        10.20,
        10.58,
        10.15,
        10.55,
        200.0,
    ]
    frame.loc[signal_index + 1, ["open", "high", "low", "close"]] = [
        10.55,
        10.65,
        10.50,
        10.60,
    ]

    featured = add_close_breakout_features(frame)
    mask = close_breakout_signal_mask(featured)
    assert mask.sum() == 1
    assert mask.iloc[signal_index]
    assert featured.loc[signal_index, "prior_20d_close_high"] == pytest.approx(
        closes[signal_index - 1]
    )

    exact_boundary = featured.copy()
    exact_boundary.loc[signal_index, "volume_ratio"] = 1.5
    assert not close_breakout_signal_mask(exact_boundary).iloc[signal_index]

    prefix = add_close_breakout_features(frame.iloc[: signal_index + 1])
    assert featured.loc[signal_index, "ma20"] == pytest.approx(prefix.iloc[-1]["ma20"])
    events = evaluate_close_breakout_signals(
        featured,
        horizons=(1,),
        market_calendar=pd.DatetimeIndex(frame["date"]),
    )
    assert len(events) == 1
    assert events.iloc[0]["entry_close"] == pytest.approx(10.55)
    assert events.iloc[0]["exit_1d_close"] == pytest.approx(10.60)
    assert events.iloc[0]["net_return_1d_pct"] == pytest.approx(net_return(10.55, 10.60) * 100)


def test_close_breakout_dynamic_exit_is_t1_and_uses_first_weakness_rule() -> None:
    dates = pd.bdate_range("2025-01-02", periods=16)
    daily = pd.DataFrame(
        {
            "date": dates,
            "open": [10.0] * 16,
            "high": [10.2] * 16,
            "low": [9.9] * 16,
            "close": [10.0] * 16,
        }
    )
    signal_date = dates[5]
    # The entry-day low would hit the stop, but T+1 means it must be ignored.
    daily.loc[5, ["open", "high", "low", "close"]] = [10.0, 10.6, 8.5, 10.5]
    daily.loc[6, ["open", "high", "low", "close"]] = [10.5, 10.6, 10.2, 10.3]
    daily.loc[7, ["open", "high", "low", "close"]] = [10.2, 10.3, 10.0, 10.1]
    events = pd.DataFrame(
        [
            {
                "signal_date": signal_date,
                "entry_close": 10.5,
                "prior_20d_close_high": 10.2,
            },
            {
                "signal_date": dates[6],
                "entry_close": 10.3,
                "prior_20d_close_high": 10.2,
            },
        ]
    )

    result = evaluate_dynamic_exits(
        events,
        daily,
        config=BreakoutExitConfig(maximum_holding_days=5),
    )
    assert result.loc[0, "dynamic_exit_date"] == dates[7]
    assert result.loc[0, "dynamic_exit_reason"] == "breakout_failure"
    assert result.loc[0, "dynamic_holding_days"] == 2
    assert result.loc[1, "dynamic_exit_reason"] == "overlapping_signal"
    assert result.loc[0, "dynamic_net_return_pct"] == pytest.approx(
        net_return(10.5, 10.1) * 100
    )


def test_close_breakout_dynamic_exit_honors_gap_stop_and_time_stop() -> None:
    dates = pd.bdate_range("2025-02-03", periods=12)
    daily = pd.DataFrame(
        {
            "date": dates,
            "open": 10.0,
            "high": 10.2,
            "low": 9.9,
            "close": 10.0,
        }
    )
    daily.loc[3, ["open", "high", "low", "close"]] = [8.8, 9.0, 8.7, 8.9]
    stopped = evaluate_dynamic_exits(
        pd.DataFrame(
            [{"signal_date": dates[2], "entry_close": 10.0, "prior_20d_close_high": 9.5}]
        ),
        daily,
    )
    assert stopped.loc[0, "dynamic_exit_reason"] == "hard_stop_gap"
    assert stopped.loc[0, "dynamic_exit_price"] == pytest.approx(8.8)

    timed = evaluate_dynamic_exits(
        pd.DataFrame(
            [{"signal_date": dates[5], "entry_close": 10.0, "prior_20d_close_high": 9.5}]
        ),
        daily,
        config=BreakoutExitConfig(
            maximum_holding_days=3,
            exit_on_breakout_failure=False,
            exit_on_ma5_weakness=False,
            exit_on_trailing_drawdown=False,
        ),
    )
    assert timed.loc[0, "dynamic_exit_reason"] == "time_stop"
    assert timed.loc[0, "dynamic_holding_days"] == 3


def test_low_valuation_volume_record_uses_historical_valuation_and_first_day() -> None:
    size = 275
    signal_index = 250
    dates = pd.date_range("2022-01-03", periods=size, freq="B")
    frame = pd.DataFrame(
        {
            "date": dates,
            "symbol": "600002",
            "name": "齐鲁股份",
            "open": 10.0,
            "high": 10.1,
            "low": 9.9,
            "close": 10.0,
            "volume": 100.0,
            "amount": 10_000_000.0,
            "change_pct": 0.0,
            "turnover_rate": 1.0,
            "pe_ttm": 20.0,
            "pb_mrq": 2.0,
            "trade_status": 1,
            "is_st": 0,
        }
    )
    frame.loc[signal_index, ["open", "high", "close", "volume", "change_pct"]] = [
        10.0,
        10.4,
        10.3,
        150.0,
        3.0,
    ]
    # A second consecutive raw volume record is not the first day of the episode.
    frame.loc[signal_index + 1, ["open", "high", "close", "volume", "change_pct"]] = [
        10.3,
        10.7,
        10.6,
        230.0,
        3.0,
    ]
    frame.loc[signal_index + 20, "close"] = 11.0

    featured = add_volume_record_features(frame)
    mask = volume_record_signal_mask(featured)
    assert featured.loc[signal_index, "volume_vs_prior_max"] == pytest.approx(1.5)
    assert mask.iloc[signal_index]
    assert not mask.iloc[signal_index + 1]
    assert mask.sum() == 1

    events = evaluate_volume_record_signals(featured, horizons=(20,))
    assert len(events) == 1
    assert events.iloc[0]["return_20d_pct"] == pytest.approx(net_return(10.3, 11.0) * 100)

    two_days = frame.iloc[:2].drop(columns=["pe_ttm", "pb_mrq"])
    valuation = pd.DataFrame(
        {
            "date": [dates[1]],
            "symbol": ["600002"],
            "pe_ttm": [12.0],
            "pb_mrq": [1.2],
        }
    )
    merged = attach_point_in_time_valuation(two_days, valuation, use_last_known=True)
    assert pd.isna(merged.loc[merged["date"].eq(dates[0]), "pe_ttm"]).all()
    assert merged.loc[merged["date"].eq(dates[1]), "pe_ttm"].iloc[0] == 12.0

    multi_daily = pd.DataFrame(
        {
            "date": [dates[0], dates[1], dates[0], dates[1]],
            "symbol": ["600002", "600002", "000001", "000001"],
        }
    )
    multi_valuation = pd.DataFrame(
        {
            "date": [dates[0], dates[0]],
            "symbol": ["600002", "000001"],
            "pe_ttm": [12.0, 8.0],
            "pb_mrq": [1.2, 0.8],
        }
    )
    multi_merged = attach_point_in_time_valuation(
        multi_daily,
        multi_valuation,
        use_last_known=True,
    )
    latest = multi_merged[multi_merged["date"].eq(dates[1])].set_index("symbol")
    assert latest.loc["600002", "pe_ttm"] == 12.0
    assert latest.loc["000001", "pe_ttm"] == 8.0


def test_low_pe_kdj_enters_on_gold_and_exits_on_next_death_cross() -> None:
    closes = [10, 9, 8, 7, 6, 5, 4, 3, 2, 3, 4, 5, 6, 7, 8, 7, 6, 5, 4, 3, 2, 3, 4, 5]
    dates = pd.date_range("2020-01-01", periods=len(closes), freq="B")
    frame = pd.DataFrame(
        {
            "date": dates,
            "symbol": "600003",
            "name": "测试银行",
            "open": closes,
            "close": closes,
            "high": np.asarray(closes) + 0.2,
            "low": np.asarray(closes) - 0.2,
            "pe_ttm": 10.0,
            "trade_status": 1,
            "is_st": 0,
        }
    )
    config = LowPeKdjConfig(minimum_listing_bars=0, maximum_pe_ttm=20)
    featured = add_kdj_features(frame, config)
    buys = entry_signal_mask(featured, config)
    sells = exit_signal_mask(featured)
    assert buys.sum() == 2
    assert sells.sum() == 1

    prefix_end = int(np.flatnonzero(buys.to_numpy())[0])
    prefix = add_kdj_features(frame.iloc[: prefix_end + 1], config)
    assert featured.loc[prefix_end, "k"] == pytest.approx(prefix.iloc[-1]["k"])
    assert featured.loc[prefix_end, "d"] == pytest.approx(prefix.iloc[-1]["d"])

    events = evaluate_kdj_signals(featured, config=config)
    assert list(events["status"]) == ["closed", "open_at_end"]
    death_index = int(np.flatnonzero(sells.to_numpy())[0])
    assert events.iloc[0]["exit_date"] == dates[death_index]
    assert events.iloc[0]["net_return_pct"] == pytest.approx(
        net_return(
            float(frame.iloc[prefix_end]["close"]),
            float(frame.iloc[death_index]["close"]),
        )
        * 100
    )

    valuation = pd.DataFrame(
        {
            "date": [dates[1]],
            "symbol": ["600003"],
            "pe_ttm": [9.0],
        }
    )
    merged = attach_point_in_time_pe(
        frame.iloc[:2].drop(columns=["pe_ttm"]),
        valuation,
        use_last_known=True,
    )
    assert pd.isna(merged.loc[merged["date"].eq(dates[0]), "pe_ttm"]).all()
    assert merged.loc[merged["date"].eq(dates[1]), "pe_ttm"].iloc[0] == 9.0
