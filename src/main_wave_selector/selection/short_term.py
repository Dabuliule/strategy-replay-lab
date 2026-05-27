from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from main_wave_selector.selection.main_wave import _latest_features, _merge_spot, _prepare_daily, _score
from main_wave_selector.selection.universe import filter_main_board


@dataclass(frozen=True)
class ShortTermConfig:
    min_history_days: int = 60
    min_return_20d: float = 10.0
    max_return_20d: float = 30.0
    min_return_60d: float = 15.0
    max_signal_day_return: float = 5.0
    min_close_to_high_120: float = 0.9
    min_avg_amount_20d: float = 0.0


def select_short_term(
    daily: pd.DataFrame,
    spot: pd.DataFrame | None = None,
    config: ShortTermConfig | None = None,
) -> pd.DataFrame:
    config = config or ShortTermConfig()
    _require_open(daily)
    prepared = _prepare_daily(daily)
    latest = _latest_features(prepared)
    latest = filter_main_board(latest)

    if spot is not None and not spot.empty:
        latest = _merge_spot(latest, spot)
        latest = filter_main_board(latest)

    latest["signal_day_return"] = (latest["close"] / latest["open"] - 1) * 100
    conditions = (
        (latest["history_days"] >= config.min_history_days)
        & (latest["close"] > latest["ma20"])
        & (latest["ma20"] > latest["ma60"])
        & (latest["ma20_slope_10d"] > 0)
        & (latest["return_20d"] >= config.min_return_20d)
        & (latest["return_20d"] <= config.max_return_20d)
        & (latest["return_60d"] >= config.min_return_60d)
        & (latest["signal_day_return"] <= config.max_signal_day_return)
        & (latest["close_to_high_120"] >= config.min_close_to_high_120)
        & (latest["avg_amount_20d"].fillna(0) >= config.min_avg_amount_20d)
    )
    candidates = latest[conditions].copy()
    candidates["score"] = _score(candidates)
    columns = [
        "symbol",
        "name",
        "date",
        "close",
        "score",
        "signal_day_return",
        "return_20d",
        "return_60d",
        "close_to_high_120",
        "ma20",
        "ma60",
        "ma20_slope_10d",
        "avg_amount_20d",
        "turnover_rate",
    ]
    ordered = [column for column in columns if column in candidates.columns]
    extras = [column for column in candidates.columns if column not in ordered]
    return candidates[ordered + extras].sort_values(["score", "return_20d"], ascending=False).reset_index(drop=True)


def _require_open(daily: pd.DataFrame) -> None:
    if "open" not in daily.columns:
        raise ValueError("daily data missing required columns: open")
