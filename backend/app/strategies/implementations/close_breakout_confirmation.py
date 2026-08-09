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
