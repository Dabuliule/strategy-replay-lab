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

HORIZONS = (5, 20, 60, 120, 252)


@dataclass(frozen=True, slots=True)
class PersistentLowTurnoverConfig:
    minimum_listing_bars: int = 120
    maximum_turnover_ma20: float = 1.5
    minimum_low_turnover_share20: float = 0.90
    maximum_low_turnover_day: float = 2.0
    maximum_volume_5_to_20: float = 0.90
    maximum_volume_20_to_60: float = 0.80
    minimum_return120_pct: float = -20.0
    maximum_return120_pct: float = 15.0
    maximum_range120_pct: float = 40.0
    maximum_daily_rise120_pct: float = 8.0
    minimum_breakout_volume_multiple: float = 1.5
    minimum_signal_rise_pct: float = 2.0
    minimum_amount: float = 100_000_000.0
    trailing_stop_pct: float = 15.0
    trailing_stop_minimum_days: int = 5


def add_features(
    daily: pd.DataFrame,
    config: PersistentLowTurnoverConfig = PersistentLowTurnoverConfig(),
) -> pd.DataFrame:
    """Build signal-day features using only values known before or at that close."""

    result = canonicalize_frame(daily)
    require_columns(
        result,
        (
            "date",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "amount",
            "turnover_rate",
        ),
    )
    if "change_pct" not in result.columns:
        previous_close = group_transform(result, "close", lambda values: values.shift(1))
        result["change_pct"] = (result["close"] / previous_close - 1) * 100

    result["listing_bar"] = listing_bars(result)
    result["history_days"] = result["listing_bar"]
    for days in (5, 20, 60):
        result[f"prior_volume_ma{days}"] = group_transform(
            result,
            "volume",
            lambda values, window=days: values.shift(1).rolling(window, min_periods=window).mean(),
        )

    result["prior_turnover_ma20"] = group_transform(
        result,
        "turnover_rate",
        lambda values: values.shift(1).rolling(20, min_periods=20).mean(),
    )
    result["prior_low_turnover_share20"] = group_transform(
        result,
        "turnover_rate",
        lambda values: (
            values.shift(1).le(config.maximum_low_turnover_day).rolling(20, min_periods=20).mean()
        ),
    )
    result["prior_return120_pct"] = group_transform(
        result,
        "close",
        lambda values: values.shift(1).pct_change(120, fill_method=None) * 100,
    )
    result["prior_high120"] = group_transform(
        result,
        "high",
        lambda values: values.shift(1).rolling(120, min_periods=120).max(),
    )
    result["prior_low120"] = group_transform(
        result,
        "low",
        lambda values: values.shift(1).rolling(120, min_periods=120).min(),
    )
    result["prior_range120_pct"] = (result["prior_high120"] / result["prior_low120"] - 1) * 100
    result["prior_max_daily_rise120_pct"] = group_transform(
        result,
        "change_pct",
        lambda values: values.shift(1).rolling(120, min_periods=120).max(),
    )
    result["prior_volume_5_to_20"] = result["prior_volume_ma5"] / result["prior_volume_ma20"]
    result["prior_volume_20_to_60"] = result["prior_volume_ma20"] / result["prior_volume_ma60"]
    result["breakout_volume_multiple"] = result["volume"] / result["prior_volume_ma5"]
    return result


def signal_mask(
    featured: pd.DataFrame,
    config: PersistentLowTurnoverConfig = PersistentLowTurnoverConfig(),
) -> pd.Series:
    """Return strict strategy hits; threshold boundaries match the historical job."""

    require_columns(
        featured,
        (
            "listing_bar",
            "prior_turnover_ma20",
            "prior_low_turnover_share20",
            "prior_volume_5_to_20",
            "prior_volume_20_to_60",
            "prior_return120_pct",
            "prior_range120_pct",
            "prior_max_daily_rise120_pct",
            "breakout_volume_multiple",
            "change_pct",
            "open",
            "close",
            "amount",
        ),
    )
    contraction = (
        (featured["prior_turnover_ma20"] <= config.maximum_turnover_ma20)
        & (featured["prior_low_turnover_share20"] >= config.minimum_low_turnover_share20)
        & (featured["prior_volume_5_to_20"] <= config.maximum_volume_5_to_20)
        & (featured["prior_volume_20_to_60"] <= config.maximum_volume_20_to_60)
    )
    not_hyped = (
        featured["prior_return120_pct"].between(
            config.minimum_return120_pct,
            config.maximum_return120_pct,
        )
        & (featured["prior_range120_pct"] <= config.maximum_range120_pct)
        & (featured["prior_max_daily_rise120_pct"] <= config.maximum_daily_rise120_pct)
    )
    breakout = (
        (featured["breakout_volume_multiple"] > config.minimum_breakout_volume_multiple)
        & (featured["change_pct"] > config.minimum_signal_rise_pct)
        & (featured["close"] > featured["open"])
        & (featured["amount"] > config.minimum_amount)
    )
    eligible = base_eligibility_mask(
        featured,
        minimum_listing_bars=config.minimum_listing_bars,
    )
    return as_bool(eligible & contraction & not_hyped & breakout)


def evaluate_signals(
    featured: pd.DataFrame,
    signals: pd.Series | None = None,
    *,
    horizons: tuple[int, ...] = HORIZONS,
    config: PersistentLowTurnoverConfig = PersistentLowTurnoverConfig(),
    fee_schedule: AShareFeeSchedule = DEFAULT_FEE_SCHEDULE,
) -> pd.DataFrame:
    """Evaluate close-price entries on later per-stock trading bars.

    Feature construction remains point-in-time.  Future bars are touched only in
    this explicitly separated evaluation step.
    """

    data = featured.reset_index(drop=True).copy()
    require_columns(data, ("date", "close", "high", "low"))
    chosen = (
        signal_mask(data, config) if signals is None else as_bool(signals.reset_index(drop=True))
    )
    if len(chosen) != len(data):
        raise ValueError("signals must have the same length as featured")
    data["_strategy_signal"] = chosen.to_numpy(dtype=bool)

    rows: list[dict[str, object]] = []
    groups = data.groupby("symbol", sort=False) if "symbol" in data.columns else [("", data)]
    maximum_horizon = max(horizons, default=0)
    for symbol, stock in groups:
        stock = stock.reset_index(drop=True)
        for index in np.flatnonzero(stock["_strategy_signal"].to_numpy(dtype=bool)):
            entry_row = stock.iloc[index]
            entry = float(entry_row["close"])
            evaluation_index = min(index + maximum_horizon, len(stock) - 1)
            row: dict[str, object] = {
                "signal_date": entry_row["date"],
                "symbol": symbol,
                "name": entry_row.get("name", ""),
                "entry_close": entry,
                "signal_change_pct": entry_row.get("change_pct", np.nan),
                "signal_amount": entry_row.get("amount", np.nan),
                "prior_turnover_ma20": entry_row.get("prior_turnover_ma20", np.nan),
                "prior_low_turnover_share20": entry_row.get("prior_low_turnover_share20", np.nan),
                "prior_volume_5_to_20": entry_row.get("prior_volume_5_to_20", np.nan),
                "prior_volume_20_to_60": entry_row.get("prior_volume_20_to_60", np.nan),
                "prior_return120_pct": entry_row.get("prior_return120_pct", np.nan),
                "prior_range120_pct": entry_row.get("prior_range120_pct", np.nan),
                "prior_max_daily_rise120_pct": entry_row.get("prior_max_daily_rise120_pct", np.nan),
                "breakout_volume_multiple": entry_row.get("breakout_volume_multiple", np.nan),
                "evaluation_end_date": stock.iloc[evaluation_index]["date"],
                "available_holding_days": evaluation_index - index,
                f"is_mature_{maximum_horizon}d": evaluation_index == index + maximum_horizon,
                "return_to_evaluation_end_pct": net_return(
                    entry,
                    float(stock.iloc[evaluation_index]["close"]),
                    fee_schedule,
                )
                * 100,
            }
            for horizon in horizons:
                future_index = index + horizon
                row[f"exit_{horizon}d_date"] = pd.NaT
                row[f"exit_{horizon}d_close"] = np.nan
                row[f"return_{horizon}d_pct"] = np.nan
                if future_index < len(stock):
                    exit_row = stock.iloc[future_index]
                    exit_close = float(exit_row["close"])
                    row[f"exit_{horizon}d_date"] = exit_row["date"]
                    row[f"exit_{horizon}d_close"] = exit_close
                    row[f"return_{horizon}d_pct"] = (
                        net_return(entry, exit_close, fee_schedule) * 100
                    )

            final_index = index + maximum_horizon
            if maximum_horizon and final_index < len(stock):
                window = stock.iloc[index + 1 : final_index + 1]
                row[f"maximum_close_return_{maximum_horizon}d_pct"] = (
                    net_return(entry, float(window["close"].max()), fee_schedule) * 100
                )
                row[f"minimum_close_return_{maximum_horizon}d_pct"] = (
                    net_return(entry, float(window["close"].min()), fee_schedule) * 100
                )
                peak_close = entry
                trail_index = final_index
                trail_reason = f"fixed_{maximum_horizon}d"
                stop_fraction = config.trailing_stop_pct / 100
                for future_index in range(index + 1, final_index + 1):
                    future_close = float(stock.iloc[future_index]["close"])
                    peak_close = max(peak_close, future_close)
                    if (
                        future_index - index >= config.trailing_stop_minimum_days
                        and future_close <= peak_close * (1 - stop_fraction)
                    ):
                        trail_index = future_index
                        trail_reason = f"close_trailing_{config.trailing_stop_pct:g}pct"
                        break
                trail_close = float(stock.iloc[trail_index]["close"])
                row.update(
                    {
                        "trail_exit_date": stock.iloc[trail_index]["date"],
                        "trail_holding_days": trail_index - index,
                        "trail_exit_reason": trail_reason,
                        "trail_return_pct": net_return(
                            entry,
                            trail_close,
                            fee_schedule,
                        )
                        * 100,
                    }
                )
            rows.append(row)
    return pd.DataFrame(rows)
