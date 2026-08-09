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
    merge_point_in_time_valuation,
    require_columns,
)
from .fees import DEFAULT_FEE_SCHEDULE, AShareFeeSchedule, net_return

HORIZONS = (20, 60, 120, 250)


@dataclass(frozen=True, slots=True)
class LowValuationVolumeRecordConfig:
    lookback_days: int = 250
    minimum_listing_bars: int = 250
    minimum_volume_vs_prior_max: float = 1.5
    maximum_pe_ttm: float = 20.0
    maximum_pb_mrq: float = 2.0
    minimum_rise_pct: float = 2.0
    maximum_rise_pct: float = 11.5


def attach_point_in_time_valuation(
    daily: pd.DataFrame,
    valuation: pd.DataFrame,
    *,
    use_last_known: bool = False,
) -> pd.DataFrame:
    """Merge valuation by exact day, or by the latest earlier observation only."""

    return merge_point_in_time_valuation(
        daily,
        valuation,
        method="backward" if use_last_known else "exact",
    )


def add_features(
    daily_with_valuation: pd.DataFrame,
    config: LowValuationVolumeRecordConfig = LowValuationVolumeRecordConfig(),
) -> pd.DataFrame:
    result = canonicalize_frame(daily_with_valuation)
    require_columns(result, ("date", "open", "close", "volume"))
    if "change_pct" not in result.columns:
        previous_close = group_transform(
            result,
            "close",
            lambda values: values.shift(1),
        )
        result["change_pct"] = (result["close"] / previous_close - 1) * 100
    result["listing_bar"] = listing_bars(result)
    result["prior_volume_max_250"] = group_transform(
        result,
        "volume",
        lambda values: (
            values.shift(1).rolling(config.lookback_days, min_periods=config.lookback_days).max()
        ),
    )
    result["volume_vs_prior_max"] = result["volume"] / result["prior_volume_max_250"]
    result["volume_record_start"] = _volume_record_start(result, config)
    return result


def signal_mask(
    featured: pd.DataFrame,
    config: LowValuationVolumeRecordConfig = LowValuationVolumeRecordConfig(),
) -> pd.Series:
    require_columns(
        featured,
        (
            "listing_bar",
            "open",
            "close",
            "change_pct",
            "volume_vs_prior_max",
            "pe_ttm",
            "pb_mrq",
        ),
    )
    eligible = base_eligibility_mask(
        featured,
        minimum_listing_bars=config.minimum_listing_bars,
    )
    valuation = (
        featured["pe_ttm"].gt(0)
        & featured["pe_ttm"].le(config.maximum_pe_ttm)
        & featured["pb_mrq"].gt(0)
        & featured["pb_mrq"].le(config.maximum_pb_mrq)
    )
    price_confirmation = (
        featured["change_pct"].gt(config.minimum_rise_pct)
        & featured["change_pct"].le(config.maximum_rise_pct)
        & featured["close"].gt(featured["open"])
    )
    return as_bool(
        eligible & valuation & price_confirmation & _volume_record_start(featured, config)
    )


def exclusion_reasons(
    featured: pd.DataFrame,
    config: LowValuationVolumeRecordConfig = LowValuationVolumeRecordConfig(),
) -> pd.Series:
    """Return the first failing rule for signal audit and training explanations."""

    require_columns(
        featured,
        (
            "listing_bar",
            "open",
            "close",
            "change_pct",
            "volume_vs_prior_max",
            "pe_ttm",
            "pb_mrq",
        ),
    )
    reasons = pd.Series("命中", index=featured.index, dtype="object")
    checks: tuple[tuple[pd.Series, str], ...] = (
        (
            base_eligibility_mask(
                featured,
                minimum_listing_bars=config.minimum_listing_bars,
            ),
            "非主板、ST、停牌或上市时间不足",
        ),
        (featured["pe_ttm"].notna(), "PE缺失"),
        (featured["pe_ttm"].gt(0), "PE非正_亏损公司"),
        (featured["pe_ttm"].le(config.maximum_pe_ttm), "PE高于上限"),
        (featured["pb_mrq"].notna(), "PB缺失"),
        (featured["pb_mrq"].gt(0), "PB非正"),
        (featured["pb_mrq"].le(config.maximum_pb_mrq), "PB高于上限"),
        (_volume_record_start(featured, config), "不是一年天量首次突破日"),
        (
            featured["change_pct"].gt(config.minimum_rise_pct)
            & featured["change_pct"].le(config.maximum_rise_pct),
            "信号日涨幅不在约束范围",
        ),
        (featured["close"].gt(featured["open"]), "信号日未收阳"),
    )
    unresolved = pd.Series(True, index=featured.index, dtype=bool)
    for passed, reason in checks:
        failed = unresolved & ~as_bool(passed)
        reasons.loc[failed] = reason
        unresolved &= as_bool(passed)
    return reasons


def evaluate_signals(
    featured: pd.DataFrame,
    signals: pd.Series | None = None,
    *,
    horizons: tuple[int, ...] = HORIZONS,
    config: LowValuationVolumeRecordConfig = LowValuationVolumeRecordConfig(),
    fee_schedule: AShareFeeSchedule = DEFAULT_FEE_SCHEDULE,
) -> pd.DataFrame:
    data = featured.reset_index(drop=True).copy()
    require_columns(data, ("date", "open", "close", "volume"))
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
        stock = stock.sort_values("date", kind="stable").reset_index(drop=True)
        for index in np.flatnonzero(stock["_strategy_signal"].to_numpy(dtype=bool)):
            entry_row = stock.iloc[index]
            entry_close = float(entry_row["close"])
            row: dict[str, object] = {
                "signal_date": entry_row["date"],
                "symbol": symbol,
                "name": entry_row.get("name", ""),
                "entry_close": entry_close,
                "signal_open": entry_row["open"],
                "signal_change_pct": entry_row.get("change_pct", np.nan),
                "signal_amount": entry_row.get("amount", np.nan),
                "signal_turnover_rate": entry_row.get("turnover_rate", np.nan),
                "signal_volume": entry_row["volume"],
                "prior_volume_max_250": entry_row.get("prior_volume_max_250", np.nan),
                "volume_vs_prior_max": entry_row.get("volume_vs_prior_max", np.nan),
                "pe_ttm": entry_row.get("pe_ttm", np.nan),
                "pb_mrq": entry_row.get("pb_mrq", np.nan),
                "valuation_available": pd.notna(entry_row.get("pe_ttm"))
                and pd.notna(entry_row.get("pb_mrq")),
                "eligible": True,
                "exclusion_reason": "命中",
                "is_up_day": bool(
                    entry_row["close"] > entry_row["open"]
                    and entry_row.get("change_pct", np.nan) > 0
                ),
            }
            for horizon in horizons:
                row[f"exit_{horizon}d_date"] = pd.NaT
                row[f"exit_{horizon}d_close"] = np.nan
                row[f"return_{horizon}d_pct"] = np.nan
                future_index = index + horizon
                if future_index < len(stock):
                    exit_row = stock.iloc[future_index]
                    exit_close = float(exit_row["close"])
                    row[f"exit_{horizon}d_date"] = exit_row["date"]
                    row[f"exit_{horizon}d_close"] = exit_close
                    row[f"return_{horizon}d_pct"] = (
                        net_return(entry_close, exit_close, fee_schedule) * 100
                    )

            final_index = index + maximum_horizon
            if maximum_horizon and final_index < len(stock):
                future_closes = pd.to_numeric(
                    stock.iloc[index + 1 : final_index + 1]["close"],
                    errors="coerce",
                ).dropna()
                future_closes = future_closes[future_closes > 0]
                if not future_closes.empty:
                    row[f"maximum_close_return_{maximum_horizon}d_pct"] = (
                        net_return(entry_close, float(future_closes.max()), fee_schedule) * 100
                    )
                    row[f"minimum_close_return_{maximum_horizon}d_pct"] = (
                        net_return(entry_close, float(future_closes.min()), fee_schedule) * 100
                    )
            rows.append(row)
    return pd.DataFrame(rows)


def _volume_record_start(
    frame: pd.DataFrame,
    config: LowValuationVolumeRecordConfig,
) -> pd.Series:
    raw = frame["volume_vs_prior_max"].ge(config.minimum_volume_vs_prior_max)
    helper = frame.copy()
    helper["_raw_volume_record"] = as_bool(raw)
    previous_raw = group_transform(
        helper,
        "_raw_volume_record",
        lambda values: values.shift(1, fill_value=False),
    )
    return as_bool(raw & ~previous_raw.astype(bool))
