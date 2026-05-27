from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from main_wave_selector.selection.main_wave import _merge_spot, _prepare_daily, _score
from main_wave_selector.selection.short_term import ShortTermConfig
from main_wave_selector.selection.universe import filter_main_board, normalize_symbol_series


@dataclass(frozen=True)
class ShortTermBacktestConfig:
    max_open_gap: float = 0.5
    top: int = 3


def backtest_short_term(
    daily: pd.DataFrame,
    spot: pd.DataFrame | None = None,
    strategy_config: ShortTermConfig | None = None,
    backtest_config: ShortTermBacktestConfig | None = None,
) -> tuple[pd.DataFrame, pd.Series]:
    strategy_config = strategy_config or ShortTermConfig()
    backtest_config = backtest_config or ShortTermBacktestConfig()
    required = {"date", "symbol", "open", "close", "high"}
    missing = sorted(required.difference(daily.columns))
    if missing:
        raise ValueError(f"daily data missing required columns: {', '.join(missing)}")

    frame = daily.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["symbol"] = normalize_symbol_series(frame["symbol"])
    frame = frame.dropna(subset=["date"]).sort_values(["symbol", "date"]).reset_index(drop=True)
    candidates = _historical_short_term_candidates(frame, spot, strategy_config)
    candidates["rank"] = candidates.groupby("date")["score"].rank(ascending=False, method="first")
    candidates = candidates[candidates["rank"] <= backtest_config.top]
    trade_frame = _build_trades(frame, candidates, backtest_config.max_open_gap)
    if trade_frame.empty:
        return trade_frame, _empty_summary()
    trade_frame["win"] = trade_frame["return_pct"] > 0
    daily_return = trade_frame.groupby("signal_date")["return_pct"].mean()
    summary = pd.Series(
        {
            "trades": len(trade_frame),
            "signal_days": trade_frame["signal_date"].nunique(),
            "win_rate_pct": trade_frame["win"].mean() * 100,
            "avg_return_pct": trade_frame["return_pct"].mean(),
            "median_return_pct": trade_frame["return_pct"].median(),
            "basket_win_rate_pct": (daily_return > 0).mean() * 100,
            "basket_avg_return_pct": daily_return.mean(),
            "worst_return_pct": trade_frame["return_pct"].min(),
            "best_return_pct": trade_frame["return_pct"].max(),
        }
    )
    return trade_frame, summary


def _historical_short_term_candidates(
    daily: pd.DataFrame,
    spot: pd.DataFrame | None,
    config: ShortTermConfig,
) -> pd.DataFrame:
    prepared = _prepare_daily(daily)
    candidates = filter_main_board(prepared)
    if spot is not None and not spot.empty:
        candidates = _merge_spot(candidates, spot)
        candidates = filter_main_board(candidates)

    candidates["signal_day_return"] = (candidates["close"] / candidates["open"] - 1) * 100
    conditions = (
        (candidates["history_days"] >= config.min_history_days)
        & (candidates["close"] > candidates["ma20"])
        & (candidates["ma20"] > candidates["ma60"])
        & (candidates["ma20_slope_10d"] > 0)
        & (candidates["return_20d"] >= config.min_return_20d)
        & (candidates["return_20d"] <= config.max_return_20d)
        & (candidates["return_60d"] >= config.min_return_60d)
        & (candidates["signal_day_return"] <= config.max_signal_day_return)
        & (candidates["close_to_high_120"] >= config.min_close_to_high_120)
        & (candidates["avg_amount_20d"].fillna(0) >= config.min_avg_amount_20d)
    )
    candidates = candidates[conditions].copy()
    candidates["score"] = _score(candidates)
    return candidates


def _build_trades(frame: pd.DataFrame, candidates: pd.DataFrame, max_open_gap: float) -> pd.DataFrame:
    rows = []
    by_symbol = {symbol: data.reset_index(drop=True) for symbol, data in frame.groupby("symbol")}
    for _, candidate in candidates.iterrows():
        symbol = candidate["symbol"]
        symbol_frame = by_symbol.get(symbol)
        if symbol_frame is None:
            continue
        matches = symbol_frame.index[symbol_frame["date"] == candidate["date"]].tolist()
        if not matches or matches[0] + 4 >= len(symbol_frame):
            continue
        index = matches[0]
        signal = symbol_frame.loc[index]
        buy = symbol_frame.loc[index + 1]
        sell_open = symbol_frame.loc[index + 2]
        fallback = symbol_frame.loc[index + 4]
        open_gap = (buy["open"] / signal["close"] - 1) * 100
        if not 0 < open_gap <= max_open_gap:
            continue
        open_return = (sell_open["open"] / buy["open"] - 1) * 100
        if open_return > 0:
            sell_date = sell_open["date"]
            sell_price = sell_open["open"]
            exit_reason = "t2_open_profit"
        else:
            sell_date = fallback["date"]
            sell_price = fallback["close"]
            exit_reason = "t4_close"
        rows.append(
            {
                "signal_date": signal["date"],
                "symbol": symbol,
                "name": candidate.get("name"),
                "buy_date": buy["date"],
                "buy_open": buy["open"],
                "open_gap_pct": open_gap,
                "sell_date": sell_date,
                "sell_price": sell_price,
                "exit_reason": exit_reason,
                "return_pct": (sell_price / buy["open"] - 1) * 100,
                "score": candidate.get("score"),
            }
        )
    return pd.DataFrame(rows)


def _empty_summary() -> pd.Series:
    return pd.Series(
        {
            "trades": 0,
            "signal_days": 0,
            "win_rate_pct": pd.NA,
            "avg_return_pct": pd.NA,
            "median_return_pct": pd.NA,
            "basket_win_rate_pct": pd.NA,
            "basket_avg_return_pct": pd.NA,
            "worst_return_pct": pd.NA,
            "best_return_pct": pd.NA,
        }
    )
