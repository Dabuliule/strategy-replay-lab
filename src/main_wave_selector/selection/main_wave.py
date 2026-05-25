from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from main_wave_selector.selection.universe import filter_main_board, normalize_symbol_series


@dataclass(frozen=True)
class MainWaveConfig:
    min_history_days: int = 60
    min_return_20d: float = 10.0
    min_return_60d: float = 15.0
    min_close_to_high_120: float = 0.9
    min_avg_amount_20d: float = 0.0


def select_main_wave(
    daily: pd.DataFrame,
    spot: pd.DataFrame | None = None,
    config: MainWaveConfig | None = None,
) -> pd.DataFrame:
    config = config or MainWaveConfig()
    prepared = _prepare_daily(daily)
    latest = _latest_features(prepared)
    latest = filter_main_board(latest)

    if spot is not None and not spot.empty:
        latest = _merge_spot(latest, spot)
        latest = filter_main_board(latest)

    conditions = (
        (latest["history_days"] >= config.min_history_days)
        & (latest["close"] > latest["ma20"])
        & (latest["ma20"] > latest["ma60"])
        & (latest["ma20_slope_10d"] > 0)
        & (latest["return_20d"] >= config.min_return_20d)
        & (latest["return_60d"] >= config.min_return_60d)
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
        "return_20d",
        "return_60d",
        "close_to_high_120",
        "ma5",
        "ma20",
        "ma60",
        "ma20_slope_10d",
        "avg_amount_20d",
        "turnover_rate",
    ]
    ordered = [column for column in columns if column in candidates.columns]
    extras = [column for column in candidates.columns if column not in ordered]
    return candidates[ordered + extras].sort_values(["score", "return_20d"], ascending=False).reset_index(drop=True)


def _prepare_daily(daily: pd.DataFrame) -> pd.DataFrame:
    required = {"date", "symbol", "close", "high"}
    missing = sorted(required.difference(daily.columns))
    if missing:
        raise ValueError(f"daily data missing required columns: {', '.join(missing)}")

    frame = daily.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["symbol"] = normalize_symbol_series(frame["symbol"])
    for column in ["open", "close", "high", "low", "amount", "volume", "turnover_rate"]:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["date", "symbol", "close", "high"])
    frame = frame.sort_values(["symbol", "date"]).reset_index(drop=True)

    grouped = frame.groupby("symbol", group_keys=False)
    frame["history_days"] = grouped.cumcount() + 1
    frame["ma5"] = grouped["close"].transform(lambda value: value.rolling(5, min_periods=5).mean())
    frame["ma20"] = grouped["close"].transform(lambda value: value.rolling(20, min_periods=20).mean())
    frame["ma60"] = grouped["close"].transform(lambda value: value.rolling(60, min_periods=60).mean())
    frame["ma20_slope_10d"] = grouped["ma20"].transform(lambda value: value - value.shift(10))
    frame["return_20d"] = grouped["close"].pct_change(20) * 100
    frame["return_60d"] = grouped["close"].pct_change(60) * 100
    frame["high_120"] = grouped["high"].transform(lambda value: value.rolling(120, min_periods=20).max())
    frame["close_to_high_120"] = frame["close"] / frame["high_120"]
    amount_source = "amount" if "amount" in frame.columns else "volume"
    if amount_source in frame.columns:
        frame["avg_amount_20d"] = grouped[amount_source].transform(lambda value: value.rolling(20, min_periods=5).mean())
    else:
        frame["avg_amount_20d"] = pd.NA
    return frame


def _latest_features(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.sort_values(["symbol", "date"]).groupby("symbol", as_index=False).tail(1).copy()


def _merge_spot(latest: pd.DataFrame, spot: pd.DataFrame) -> pd.DataFrame:
    spot_frame = spot.copy()
    spot_frame["symbol"] = normalize_symbol_series(spot_frame["symbol"])
    keep = [column for column in ["symbol", "name", "turnover_rate", "amount"] if column in spot_frame.columns]
    spot_frame = spot_frame[keep].drop_duplicates("symbol", keep="last")
    merged = latest.merge(spot_frame, on="symbol", how="left", suffixes=("", "_spot"))
    if "turnover_rate_spot" in merged.columns:
        merged["turnover_rate"] = merged["turnover_rate_spot"].combine_first(merged.get("turnover_rate"))
        merged = merged.drop(columns=["turnover_rate_spot"])
    if "amount_spot" in merged.columns:
        merged["spot_amount"] = merged["amount_spot"]
        merged = merged.drop(columns=["amount_spot"])
    return merged


def _score(frame: pd.DataFrame) -> pd.Series:
    trend = (frame["ma20_slope_10d"] / frame["close"] * 100).clip(lower=0, upper=20)
    momentum = (frame["return_20d"] * 0.6 + frame["return_60d"] * 0.4).clip(lower=0, upper=80)
    high_position = ((frame["close_to_high_120"] - 0.9) * 100).clip(lower=0, upper=10) * 2
    liquidity = (frame["avg_amount_20d"].fillna(0).rank(pct=True) * 10).fillna(0)
    return (trend * 2 + momentum + high_position + liquidity).round(2)
