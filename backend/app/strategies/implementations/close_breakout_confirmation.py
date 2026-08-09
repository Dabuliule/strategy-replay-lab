from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ._common import (
    as_bool,
    base_eligibility_mask,
    canonicalize_frame,
    group_transform,
    listing_bars,
    require_columns,
)
from .fees import DEFAULT_FEE_SCHEDULE, AShareFeeSchedule, net_return

HORIZONS = (1, 3, 5, 10)


@dataclass(frozen=True, slots=True)
class CloseBreakoutConfig:
    minimum_listing_bars: int = 120
    minimum_day_return_pct: float = 3.0
    maximum_day_return_pct: float = 7.0
    minimum_volume_multiple: float = 1.5
    maximum_close_to_high_pct: float = 1.5
    maximum_upper_shadow_share_pct: float = 20.0
    maximum_range10_pct: float = 15.0
    maximum_return20_pct: float = 20.0
    minimum_ma20_slope_pct: float = 0.0


@dataclass(frozen=True, slots=True)
class BreakoutExitConfig:
    """Close-confirmed short-term exit plan applied after a breakout entry.

    A-share T+1 is respected by only evaluating bars strictly after the entry
    date.  Fixed-horizon returns remain useful labels, but they are not an exit
    plan and are therefore calculated separately by :func:`evaluate_signals`.
    """

    hard_stop_pct: float = 8.0
    profit_activation_pct: float = 5.0
    trailing_close_drawdown_pct: float = 3.0
    maximum_holding_days: int = 10
    exit_on_breakout_failure: bool = True
    exit_on_ma5_weakness: bool = True
    exit_on_trailing_drawdown: bool = True


DYNAMIC_EXIT_REASON_LABELS = {
    "hard_stop_gap": "硬止损（低开越过）",
    "hard_stop_intraday": "硬止损（盘中触及）",
    "breakout_failure": "收盘跌回突破位",
    "profit_ma5_weakness": "盈利后收盘跌破MA5",
    "profit_trailing_drawdown": "盈利后从最高收盘回撤",
    "profit_ma5_and_trailing": "盈利后跌破MA5且触发回撤",
    "time_stop": "最长持有期退出",
    "overlapping_signal": "持仓期间重复信号",
    "insufficient_future_data": "未来行情不足",
}


def add_features(daily: pd.DataFrame) -> pd.DataFrame:
    """Calculate the close-confirmed breakout fields without future bars."""

    result = canonicalize_frame(daily)
    require_columns(result, ("date", "open", "close", "high", "low", "volume"))
    result["listing_bar"] = listing_bars(result)
    previous_close = group_transform(result, "close", lambda values: values.shift(1))
    result["day_return_pct"] = (result["close"] / previous_close - 1) * 100
    result["prior_20d_close_high"] = group_transform(
        result,
        "close",
        lambda values: values.shift(1).rolling(20, min_periods=20).max(),
    )
    result["prior_5d_volume_mean"] = group_transform(
        result,
        "volume",
        lambda values: values.shift(1).rolling(5, min_periods=5).mean(),
    )
    result["volume_ratio"] = result["volume"] / result["prior_5d_volume_mean"]
    result["volume_ratio_vs_prior_5d"] = result["volume_ratio"]
    result["close_to_high_pct"] = (result["high"] - result["close"]) / result["high"] * 100
    intraday_range = result["high"] - result["low"]
    upper_shadow = (result["high"] - result[["open", "close"]].max(axis=1)).clip(lower=0)
    result["upper_shadow_share_pct"] = upper_shadow / intraday_range * 100
    result.loc[intraday_range.eq(0), "upper_shadow_share_pct"] = 0.0

    rolling_high = group_transform(
        result,
        "high",
        lambda values: values.rolling(10, min_periods=10).max(),
    )
    rolling_low = group_transform(
        result,
        "low",
        lambda values: values.rolling(10, min_periods=10).min(),
    )
    result["range_10d_pct"] = (rolling_high / rolling_low - 1) * 100
    close_20_days_ago = group_transform(
        result,
        "close",
        lambda values: values.shift(20),
    )
    result["return_20d_pct"] = (result["close"] / close_20_days_ago - 1) * 100
    result["ma20"] = group_transform(
        result,
        "close",
        lambda values: values.rolling(20, min_periods=20).mean(),
    )
    previous_ma20 = group_transform(result, "ma20", lambda values: values.shift(1))
    result["ma20_slope_pct"] = (result["ma20"] / previous_ma20 - 1) * 100
    return result


def signal_stages(
    featured: pd.DataFrame,
    config: CloseBreakoutConfig = CloseBreakoutConfig(),
) -> tuple[tuple[str, pd.Series], ...]:
    """Return the cumulative funnel, useful for explaining near misses in the UI."""

    require_columns(
        featured,
        (
            "listing_bar",
            "day_return_pct",
            "close",
            "prior_20d_close_high",
            "volume_ratio",
            "close_to_high_pct",
            "upper_shadow_share_pct",
            "range_10d_pct",
            "return_20d_pct",
            "ma20_slope_pct",
        ),
    )
    current = base_eligibility_mask(
        featured,
        minimum_listing_bars=config.minimum_listing_bars,
    )
    stages: list[tuple[str, pd.Series]] = [("eligible_universe", as_bool(current.copy()))]
    current &= featured["day_return_pct"].gt(config.minimum_day_return_pct) & featured[
        "day_return_pct"
    ].lt(config.maximum_day_return_pct)
    stages.append(("day_return", as_bool(current.copy())))
    current &= featured["close"] > featured["prior_20d_close_high"]
    stages.append(("new_20d_close_high", as_bool(current.copy())))
    current &= featured["volume_ratio"] > config.minimum_volume_multiple
    stages.append(("volume_expansion", as_bool(current.copy())))
    current &= featured["close_to_high_pct"] < config.maximum_close_to_high_pct
    stages.append(("close_near_high", as_bool(current.copy())))
    current &= featured["upper_shadow_share_pct"] < config.maximum_upper_shadow_share_pct
    stages.append(("short_upper_shadow", as_bool(current.copy())))
    current &= featured["range_10d_pct"] < config.maximum_range10_pct
    stages.append(("compact_10d_range", as_bool(current.copy())))
    current &= featured["return_20d_pct"] < config.maximum_return20_pct
    stages.append(("not_overextended_20d", as_bool(current.copy())))
    current &= featured["ma20_slope_pct"] >= config.minimum_ma20_slope_pct
    stages.append(("ma20_flat_or_rising", as_bool(current.copy())))
    return tuple(stages)


def signal_mask(
    featured: pd.DataFrame,
    config: CloseBreakoutConfig = CloseBreakoutConfig(),
) -> pd.Series:
    return signal_stages(featured, config)[-1][1]


def evaluate_signals(
    featured: pd.DataFrame,
    signals: pd.Series | None = None,
    *,
    horizons: tuple[int, ...] = HORIZONS,
    market_calendar: pd.DatetimeIndex | pd.Series | None = None,
    end: pd.Timestamp | str | None = None,
    config: CloseBreakoutConfig = CloseBreakoutConfig(),
    fee_schedule: AShareFeeSchedule = DEFAULT_FEE_SCHEDULE,
) -> pd.DataFrame:
    """Evaluate entries against market trading-day horizons.

    If a stock is suspended on the target market day, its first later close is
    used and marked as delayed, matching the original research implementation.
    """

    data = featured.reset_index(drop=True).copy()
    require_columns(data, ("date", "close"))
    chosen = (
        signal_mask(data, config) if signals is None else as_bool(signals.reset_index(drop=True))
    )
    if len(chosen) != len(data):
        raise ValueError("signals must have the same length as featured")
    data["_strategy_signal"] = chosen.to_numpy(dtype=bool)

    if market_calendar is None:
        calendar = pd.DatetimeIndex(pd.to_datetime(data["date"].dropna().unique())).sort_values()
    else:
        calendar = pd.DatetimeIndex(pd.to_datetime(market_calendar, errors="coerce"))
        calendar = calendar[~calendar.isna()].unique().sort_values()
    end_date = (
        pd.Timestamp(end)
        if end is not None
        else (pd.Timestamp(calendar[-1]) if len(calendar) else pd.Timestamp.min)
    )
    market_positions = {pd.Timestamp(date): index for index, date in enumerate(calendar)}

    feature_columns = (
        "day_return_pct",
        "prior_20d_close_high",
        "volume_ratio_vs_prior_5d",
        "close_to_high_pct",
        "upper_shadow_share_pct",
        "range_10d_pct",
        "return_20d_pct",
        "ma20",
        "ma20_slope_pct",
    )
    rows: list[dict[str, object]] = []
    groups = data.groupby("symbol", sort=False) if "symbol" in data.columns else [("", data)]
    for symbol, stock in groups:
        stock = stock.sort_values("date", kind="stable").reset_index(drop=True)
        for index in np.flatnonzero(stock["_strategy_signal"].to_numpy(dtype=bool)):
            entry_row = stock.iloc[index]
            entry_date = pd.Timestamp(entry_row["date"])
            entry_close = float(entry_row["close"])
            row: dict[str, object] = {
                "symbol": symbol,
                "name": entry_row.get("name", ""),
                "signal_date": entry_date,
                "entry_close": entry_close,
            }
            row.update({column: entry_row.get(column, np.nan) for column in feature_columns})
            for horizon in horizons:
                row.update(
                    {
                        f"target_{horizon}d_date": pd.NaT,
                        f"exit_{horizon}d_date": pd.NaT,
                        f"exit_{horizon}d_close": np.nan,
                        f"exit_{horizon}d_delayed": False,
                        f"calendar_days_to_exit_{horizon}d": np.nan,
                        f"gross_return_{horizon}d_pct": np.nan,
                        f"net_return_{horizon}d_pct": np.nan,
                    }
                )
                market_position = market_positions.get(entry_date)
                if market_position is None or market_position + horizon >= len(calendar):
                    continue
                target_date = pd.Timestamp(calendar[market_position + horizon])
                row[f"target_{horizon}d_date"] = target_date
                exit_index = int(stock["date"].searchsorted(target_date, side="left"))
                if exit_index >= len(stock):
                    continue
                exit_row = stock.iloc[exit_index]
                exit_date = pd.Timestamp(exit_row["date"])
                if exit_date > end_date:
                    continue
                exit_close = float(exit_row["close"])
                row[f"exit_{horizon}d_date"] = exit_date
                row[f"exit_{horizon}d_close"] = exit_close
                row[f"exit_{horizon}d_delayed"] = exit_date > target_date
                row[f"calendar_days_to_exit_{horizon}d"] = (exit_date - entry_date).days
                row[f"gross_return_{horizon}d_pct"] = (exit_close / entry_close - 1) * 100
                row[f"net_return_{horizon}d_pct"] = (
                    net_return(entry_close, exit_close, fee_schedule) * 100
                )
            rows.append(row)
    return pd.DataFrame(rows)


def evaluate_dynamic_exits(
    events: pd.DataFrame,
    daily: pd.DataFrame,
    *,
    config: BreakoutExitConfig = BreakoutExitConfig(),
    fee_schedule: AShareFeeSchedule = DEFAULT_FEE_SCHEDULE,
) -> pd.DataFrame:
    """Evaluate an executable short-term exit plan for one security.

    Signals that occur while an earlier signal is still held are marked as
    overlapping and receive no return.  Stops are checked before close-based
    weakness exits.  When a stop is crossed by the opening price, the opening
    price is used instead of assuming a fill at the stop price.
    """

    require_columns(
        events,
        ("signal_date", "entry_close", "prior_20d_close_high"),
    )
    require_columns(daily, ("date", "open", "high", "low", "close"))
    if config.hard_stop_pct <= 0 or config.hard_stop_pct >= 100:
        raise ValueError("hard_stop_pct must be between 0 and 100")
    if config.profit_activation_pct < 0:
        raise ValueError("profit_activation_pct must be non-negative")
    if config.trailing_close_drawdown_pct <= 0:
        raise ValueError("trailing_close_drawdown_pct must be positive")
    if config.maximum_holding_days < 1:
        raise ValueError("maximum_holding_days must be positive")

    bars = daily.copy()
    bars["date"] = pd.to_datetime(bars["date"], errors="coerce")
    for column in ("open", "high", "low", "close"):
        bars[column] = pd.to_numeric(bars[column], errors="coerce")
    bars = (
        bars.dropna(subset=["date", "open", "high", "low", "close"])
        .sort_values("date", kind="stable")
        .drop_duplicates("date", keep="last")
        .reset_index(drop=True)
    )
    bars["ma5"] = bars["close"].rolling(5, min_periods=5).mean()
    dates = pd.DatetimeIndex(bars["date"])

    output_columns = (
        "dynamic_exit_date",
        "dynamic_exit_price",
        "dynamic_holding_days",
        "dynamic_exit_reason",
        "dynamic_exit_reason_label",
        "dynamic_net_return_pct",
    )
    results = pd.DataFrame(index=events.index, columns=output_columns)
    last_exit = pd.Timestamp.min

    for event_index, event in events.sort_values("signal_date", kind="stable").iterrows():
        signal_date = pd.Timestamp(event["signal_date"])
        if signal_date <= last_exit:
            results.loc[event_index, "dynamic_exit_reason"] = "overlapping_signal"
            results.loc[event_index, "dynamic_exit_reason_label"] = DYNAMIC_EXIT_REASON_LABELS[
                "overlapping_signal"
            ]
            continue

        entry_price = float(event["entry_close"])
        breakout_reference = float(event["prior_20d_close_high"])
        entry_position = int(dates.searchsorted(signal_date, side="right"))
        future = bars.iloc[
            entry_position : entry_position + config.maximum_holding_days
        ]
        highest_close = entry_price
        stop_price = entry_price * (1 - config.hard_stop_pct / 100)
        activation_price = entry_price * (1 + config.profit_activation_pct / 100)
        exit_result: dict[str, object] | None = None

        for holding_day, day in enumerate(future.itertuples(index=False), start=1):
            day_open = float(day.open)
            day_low = float(day.low)
            day_close = float(day.close)
            if day_low <= stop_price:
                gap_below = day_open <= stop_price
                exit_result = {
                    "date": day.date,
                    "price": day_open if gap_below else stop_price,
                    "holding_days": holding_day,
                    "reason": "hard_stop_gap" if gap_below else "hard_stop_intraday",
                }
                break

            highest_close = max(highest_close, day_close)
            if config.exit_on_breakout_failure and day_close < breakout_reference:
                exit_result = {
                    "date": day.date,
                    "price": day_close,
                    "holding_days": holding_day,
                    "reason": "breakout_failure",
                }
                break

            activated = highest_close >= activation_price
            profitable_now = net_return(entry_price, day_close, fee_schedule) > 0
            below_ma5 = (
                config.exit_on_ma5_weakness
                and pd.notna(day.ma5)
                and day_close < float(day.ma5)
            )
            trailing_broken = (
                config.exit_on_trailing_drawdown
                and day_close / highest_close - 1
                <= -config.trailing_close_drawdown_pct / 100
            )
            if activated and profitable_now and (below_ma5 or trailing_broken):
                reason = (
                    "profit_ma5_and_trailing"
                    if below_ma5 and trailing_broken
                    else "profit_ma5_weakness"
                    if below_ma5
                    else "profit_trailing_drawdown"
                )
                exit_result = {
                    "date": day.date,
                    "price": day_close,
                    "holding_days": holding_day,
                    "reason": reason,
                }
                break

        if exit_result is None and len(future) == config.maximum_holding_days:
            last_day = future.iloc[-1]
            exit_result = {
                "date": last_day["date"],
                "price": float(last_day["close"]),
                "holding_days": config.maximum_holding_days,
                "reason": "time_stop",
            }

        if exit_result is None:
            results.loc[event_index, "dynamic_exit_reason"] = "insufficient_future_data"
            results.loc[event_index, "dynamic_exit_reason_label"] = DYNAMIC_EXIT_REASON_LABELS[
                "insufficient_future_data"
            ]
            # With no executable exit yet, later signals are also inside this open position.
            last_exit = pd.Timestamp.max
            continue

        exit_date = pd.Timestamp(exit_result["date"])
        exit_price = float(exit_result["price"])
        reason = str(exit_result["reason"])
        results.loc[event_index, output_columns] = (
            exit_date,
            exit_price,
            int(exit_result["holding_days"]),
            reason,
            DYNAMIC_EXIT_REASON_LABELS[reason],
            net_return(entry_price, exit_price, fee_schedule) * 100,
        )
        last_exit = exit_date

    for column in ("dynamic_exit_price", "dynamic_holding_days", "dynamic_net_return_pct"):
        results[column] = pd.to_numeric(results[column], errors="coerce")
    results["dynamic_exit_date"] = pd.to_datetime(
        results["dynamic_exit_date"], errors="coerce"
    )
    return results
