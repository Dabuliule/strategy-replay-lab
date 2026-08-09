from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ._common import (
    as_bool,
    base_eligibility_mask,
    canonicalize_frame,
    listing_bars,
    require_columns,
)
from .fees import DEFAULT_FEE_SCHEDULE, AShareFeeSchedule, net_return


@dataclass(frozen=True, slots=True)
class LowPeKdjConfig:
    minimum_listing_bars: int = 120
    maximum_pe_ttm: float = 20.0
    kdj_period: int = 9


def attach_point_in_time_pe(
    daily: pd.DataFrame,
    valuation: pd.DataFrame,
    *,
    use_last_known: bool = False,
) -> pd.DataFrame:
    """Attach an exact-day or last-earlier PE value; future PE is never used."""

    left = canonicalize_frame(daily).drop(columns=["pe_ttm"], errors="ignore")
    right = canonicalize_frame(valuation)
    require_columns(left, ("date",))
    require_columns(right, ("date", "pe_ttm"))
    keys = ["date"]
    if "symbol" in left.columns and "symbol" in right.columns:
        keys.insert(0, "symbol")
    right = right[[*keys, "pe_ttm"]].drop_duplicates(keys, keep="last")
    right["valuation_date"] = right["date"]
    if not use_last_known:
        return left.merge(right, on=keys, how="left", validate="many_to_one")

    by = ["symbol"] if "symbol" in keys else None
    sort_columns = ["date", *(by or [])]
    return pd.merge_asof(
        left.sort_values(sort_columns),
        right.sort_values(sort_columns),
        on="date",
        by=by,
        direction="backward",
        allow_exact_matches=True,
    ).reset_index(drop=True)


def add_features(
    daily_with_pe: pd.DataFrame,
    config: LowPeKdjConfig = LowPeKdjConfig(),
) -> pd.DataFrame:
    """Calculate KDJ recursively with K/D initialised to 50 for each stock."""

    result = canonicalize_frame(daily_with_pe)
    require_columns(result, ("date", "open", "close", "high", "low"))
    result["listing_bar"] = listing_bars(result)
    for column in ("rsv", "k", "d", "j"):
        result[column] = np.nan
    result["golden_cross"] = False
    result["dead_cross"] = False

    groups = result.groupby("symbol", sort=False) if "symbol" in result.columns else [("", result)]
    for _, stock in groups:
        indices = stock.index
        lowest = (
            stock["low"]
            .rolling(
                config.kdj_period,
                min_periods=config.kdj_period,
            )
            .min()
        )
        highest = (
            stock["high"]
            .rolling(
                config.kdj_period,
                min_periods=config.kdj_period,
            )
            .max()
        )
        price_range = highest - lowest
        rsv = (stock["close"] - lowest) / price_range * 100
        rsv.loc[price_range.eq(0)] = 50.0

        k_value = 50.0
        d_value = 50.0
        k_values: list[float] = []
        d_values: list[float] = []
        for current_rsv in rsv:
            if pd.isna(current_rsv):
                k_values.append(np.nan)
                d_values.append(np.nan)
                continue
            k_value = k_value * 2 / 3 + float(current_rsv) / 3
            d_value = d_value * 2 / 3 + k_value / 3
            k_values.append(k_value)
            d_values.append(d_value)

        k = pd.Series(k_values, index=indices, dtype="float64")
        d = pd.Series(d_values, index=indices, dtype="float64")
        result.loc[indices, "rsv"] = rsv.to_numpy()
        result.loc[indices, "k"] = k
        result.loc[indices, "d"] = d
        result.loc[indices, "j"] = 3 * k - 2 * d
        result.loc[indices, "golden_cross"] = ((k > d) & (k.shift(1) <= d.shift(1))).fillna(False)
        result.loc[indices, "dead_cross"] = ((k < d) & (k.shift(1) >= d.shift(1))).fillna(False)
    result["golden_cross"] = result["golden_cross"].astype(bool)
    result["dead_cross"] = result["dead_cross"].astype(bool)
    return result


def entry_signal_mask(
    featured: pd.DataFrame,
    config: LowPeKdjConfig = LowPeKdjConfig(),
) -> pd.Series:
    require_columns(featured, ("listing_bar", "pe_ttm", "golden_cross"))
    eligible = base_eligibility_mask(
        featured,
        minimum_listing_bars=config.minimum_listing_bars,
    )
    valuation = featured["pe_ttm"].gt(0) & featured["pe_ttm"].le(config.maximum_pe_ttm)
    return as_bool(eligible & valuation & featured["golden_cross"])


def exit_signal_mask(featured: pd.DataFrame) -> pd.Series:
    require_columns(featured, ("dead_cross",))
    return as_bool(featured["dead_cross"])


def signal_masks(
    featured: pd.DataFrame,
    config: LowPeKdjConfig = LowPeKdjConfig(),
) -> tuple[pd.Series, pd.Series]:
    return entry_signal_mask(featured, config), exit_signal_mask(featured)


def evaluate_signals(
    featured: pd.DataFrame,
    entries: pd.Series | None = None,
    exits: pd.Series | None = None,
    *,
    start: pd.Timestamp | str | None = None,
    end: pd.Timestamp | str | None = None,
    config: LowPeKdjConfig = LowPeKdjConfig(),
    fee_schedule: AShareFeeSchedule = DEFAULT_FEE_SCHEDULE,
) -> pd.DataFrame:
    """Buy each qualifying golden cross and mark/close at the next dead cross."""

    data = featured.reset_index(drop=True).copy()
    require_columns(data, ("date", "close", "high", "low", "k", "d", "j"))
    buy = (
        entry_signal_mask(data, config)
        if entries is None
        else as_bool(entries.reset_index(drop=True))
    )
    sell = exit_signal_mask(data) if exits is None else as_bool(exits.reset_index(drop=True))
    if len(buy) != len(data) or len(sell) != len(data):
        raise ValueError("entries and exits must have the same length as featured")
    data["_entry_signal"] = buy.to_numpy(dtype=bool)
    data["_exit_signal"] = sell.to_numpy(dtype=bool)

    available_dates = pd.to_datetime(data["date"], errors="coerce").dropna()
    if available_dates.empty:
        return pd.DataFrame()
    start_date = pd.Timestamp(start) if start is not None else available_dates.min()
    end_date = pd.Timestamp(end) if end is not None else available_dates.max()

    rows: list[dict[str, object]] = []
    groups = data.groupby("symbol", sort=False) if "symbol" in data.columns else [("", data)]
    for symbol, stock in groups:
        stock = stock.sort_values("date", kind="stable").reset_index(drop=True)
        in_window = stock["date"].between(start_date, end_date)
        eligible_entries = stock["_entry_signal"] & in_window
        death = stock["_exit_signal"].to_numpy(dtype=bool)
        next_death = np.full(len(stock), -1, dtype=int)
        future_death = -1
        for index in range(len(stock) - 1, -1, -1):
            next_death[index] = future_death
            if death[index]:
                future_death = index

        end_indices = np.flatnonzero(stock["date"].le(end_date).to_numpy(dtype=bool))
        if not len(end_indices):
            continue
        final_mark_index = int(end_indices[-1])
        for index in np.flatnonzero(eligible_entries.to_numpy(dtype=bool)):
            exit_index = int(next_death[index])
            has_exit = exit_index >= 0 and stock.iloc[exit_index]["date"] <= end_date
            mark_index = exit_index if has_exit else final_mark_index
            if mark_index < index:
                continue
            entry_row = stock.iloc[index]
            mark_row = stock.iloc[mark_index]
            entry_price = float(entry_row["close"])
            mark_price = float(mark_row["close"])
            path = stock.iloc[index + 1 : mark_index + 1]
            rows.append(
                {
                    "symbol": symbol,
                    "name": entry_row.get("name", ""),
                    "entry_date": entry_row["date"],
                    "entry_price": entry_price,
                    "entry_pe_ttm": float(entry_row["pe_ttm"]),
                    "entry_k": float(entry_row["k"]),
                    "entry_d": float(entry_row["d"]),
                    "entry_j": float(entry_row["j"]),
                    "status": "closed" if has_exit else "open_at_end",
                    "exit_date": mark_row["date"] if has_exit else pd.NaT,
                    "exit_price": mark_price if has_exit else np.nan,
                    "mark_date": mark_row["date"],
                    "mark_price": mark_price,
                    "holding_trading_days": mark_index - index,
                    "net_return_pct": net_return(
                        entry_price,
                        mark_price,
                        fee_schedule,
                    )
                    * 100,
                    "maximum_return_pct": (
                        net_return(entry_price, float(path["high"].max()), fee_schedule) * 100
                        if not path.empty
                        else net_return(entry_price, entry_price, fee_schedule) * 100
                    ),
                    "minimum_return_pct": (
                        net_return(entry_price, float(path["low"].min()), fee_schedule) * 100
                        if not path.empty
                        else net_return(entry_price, entry_price, fee_schedule) * 100
                    ),
                }
            )
    return pd.DataFrame(rows)
