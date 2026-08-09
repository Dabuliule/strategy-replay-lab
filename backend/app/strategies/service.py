from __future__ import annotations

import hashlib
import math
import re
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.market.repository import LocalMarketData
from app.research.repository import ResearchRepository
from app.strategies.implementations.close_breakout_confirmation import (
    BreakoutExitConfig,
    evaluate_dynamic_exits,
)
from app.strategies.models import StrategySpec
from app.strategies.registry import StrategyRegistry


def _camel(name: str) -> str:
    return re.sub(r"_([a-z0-9])", lambda match: match.group(1).upper(), name)


def json_value(value: Any, digits: int = 6) -> Any:
    if value is None or (not isinstance(value, (str, bool)) and pd.isna(value)):
        return None
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        return pd.Timestamp(value).date().isoformat()
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (int, str, bool)):
        return value
    if isinstance(value, (float, np.floating)):
        number = float(value)
        return round(number, digits) if math.isfinite(number) else None
    return str(value)


class BacktestService:
    """Query and version the authoritative historical strategy result sets."""

    def __init__(
        self,
        settings: Settings,
        registry: StrategyRegistry,
        repository: ResearchRepository,
        market: LocalMarketData | None = None,
    ) -> None:
        self.settings = settings
        self.registry = registry
        self.repository = repository
        self.market = market or LocalMarketData(settings.daily_root, settings.spot_root)
        self._dynamic_outcome_cache: OrderedDict[tuple[Any, ...], pd.DataFrame] = OrderedDict()
        self._dynamic_outcome_lock = Lock()

    def strategy_directory(self, spec: StrategySpec) -> Path:
        return self.settings.reports_root / spec.id

    def signal_path(self, spec: StrategySpec) -> Path:
        return self.strategy_directory(spec) / spec.signal_file

    @lru_cache(maxsize=8)
    def load_signals(self, strategy_id: str) -> pd.DataFrame:
        spec = self.registry.get(strategy_id)
        path = self.signal_path(spec)
        if not path.exists():
            raise FileNotFoundError(f"策略历史结果不存在: {path}")
        frame = pd.read_csv(path, low_memory=False)
        required = {
            spec.signal_date_column,
            spec.symbol_column,
            spec.entry_price_column,
        }
        missing = sorted(required.difference(frame.columns))
        if missing:
            raise ValueError(f"{path.name} 缺少字段: {', '.join(missing)}")
        frame[spec.signal_date_column] = pd.to_datetime(
            frame[spec.signal_date_column], errors="coerce"
        )
        frame[spec.symbol_column] = (
            frame[spec.symbol_column].astype(str).str.replace(r"\.0$", "", regex=True).str.zfill(6)
        )
        frame = frame.dropna(subset=[spec.signal_date_column]).copy()
        for column, expected in spec.base_filter.items():
            if column not in frame:
                continue
            if isinstance(expected, bool):
                values = frame[column]
                if values.dtype != bool:
                    values = values.astype(str).str.lower().isin({"true", "1", "yes"})
                frame = frame[values == expected]
            else:
                frame = frame[frame[column] == expected]
        frame = frame.sort_values([spec.signal_date_column, spec.symbol_column]).reset_index(
            drop=True
        )
        return frame

    def filtered_signals(
        self,
        strategy_id: str,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        parameters: dict[str, Any] | None = None,
        require_outcome: bool = True,
    ) -> tuple[StrategySpec, pd.DataFrame, dict[str, Any], int, str]:
        spec = self.registry.get(strategy_id)
        parameters = self.resolve_parameters(spec, parameters or {})
        horizon = int(parameters.get("horizon", spec.primary_horizon))
        if horizon not in spec.outcome_columns:
            raise ValueError(f"该策略不支持评价口径{horizon}")
        outcome_column = spec.outcome_columns[horizon]
        frame = self.load_signals(strategy_id).copy()
        date_column = spec.signal_date_column
        if start_date:
            frame = frame[frame[date_column] >= pd.Timestamp(start_date)]
        if end_date:
            frame = frame[frame[date_column] <= pd.Timestamp(end_date)]
        frame = self._apply_parameter_filters(spec, frame, parameters)
        if spec.id == "close_breakout_confirmation" and horizon == 0:
            frame = self._with_dynamic_breakout_outcomes(frame, parameters)
        if require_outcome:
            frame = frame[pd.to_numeric(frame[outcome_column], errors="coerce").notna()]
        return spec, frame.reset_index(drop=True), parameters, horizon, outcome_column

    def _with_dynamic_breakout_outcomes(
        self,
        frame: pd.DataFrame,
        parameters: dict[str, Any],
    ) -> pd.DataFrame:
        config = BreakoutExitConfig(
            hard_stop_pct=float(parameters["hardStopPct"]),
            profit_activation_pct=float(parameters["profitActivationPct"]),
            trailing_close_drawdown_pct=float(parameters["trailingDrawdownPct"]),
            maximum_holding_days=int(float(parameters["maxHoldingDays"])),
            exit_on_breakout_failure=self._as_bool(parameters["exitOnBreakoutFailure"]),
            exit_on_ma5_weakness=self._as_bool(parameters["exitOnMa5Weakness"]),
            exit_on_trailing_drawdown=self._as_bool(parameters["exitOnTrailingDrawdown"]),
        )
        identity = frame[["symbol", "signal_date"]].copy()
        identity["signal_date"] = pd.to_datetime(identity["signal_date"], errors="coerce")
        signal_hash = int(pd.util.hash_pandas_object(identity, index=False).sum())
        cache_key = (
            signal_hash,
            len(frame),
            self.market.revision_for(frame["symbol"].astype(str).unique().tolist()),
            config.hard_stop_pct,
            config.profit_activation_pct,
            config.trailing_close_drawdown_pct,
            config.maximum_holding_days,
            config.exit_on_breakout_failure,
            config.exit_on_ma5_weakness,
            config.exit_on_trailing_drawdown,
        )
        with self._dynamic_outcome_lock:
            cached = self._dynamic_outcome_cache.get(cache_key)
            if cached is not None:
                self._dynamic_outcome_cache.move_to_end(cache_key)
                return cached.copy()

            result = frame.copy()
            outcomes: list[pd.DataFrame] = []
            for symbol, events in result.groupby("symbol", sort=False):
                try:
                    daily = self.market.load_daily(str(symbol).zfill(6))
                except (FileNotFoundError, KeyError, ValueError):
                    continue
                outcomes.append(evaluate_dynamic_exits(events, daily, config=config))
            if outcomes:
                evaluated = pd.concat(outcomes).sort_index()
                for column in evaluated.columns:
                    result[column] = evaluated[column]
            else:
                for column in (
                    "dynamic_exit_date",
                    "dynamic_exit_price",
                    "dynamic_holding_days",
                    "dynamic_exit_reason",
                    "dynamic_exit_reason_label",
                    "dynamic_net_return_pct",
                ):
                    result[column] = np.nan

            self._dynamic_outcome_cache[cache_key] = result.copy()
            self._dynamic_outcome_cache.move_to_end(cache_key)
            while len(self._dynamic_outcome_cache) > 4:
                self._dynamic_outcome_cache.popitem(last=False)
            return result

    @staticmethod
    def _as_bool(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}

    @staticmethod
    def resolve_parameters(spec: StrategySpec, supplied: dict[str, Any]) -> dict[str, Any]:
        definitions = {item.key: item for item in spec.parameters}
        unknown = sorted(set(supplied).difference(definitions))
        if unknown:
            raise ValueError(f"未知策略参数: {', '.join(unknown)}")
        resolved = {item.key: item.default for item in spec.parameters}
        resolved.update(supplied)
        for key, value in resolved.items():
            definition = definitions[key]
            if definition.type in {"number", "integer"}:
                try:
                    numeric = float(value)
                except (TypeError, ValueError) as error:
                    raise ValueError(f"{definition.label}必须是数字") from error
                if definition.minimum is not None and numeric < definition.minimum:
                    raise ValueError(f"{definition.label}不能小于{definition.minimum}")
                if definition.maximum is not None and numeric > definition.maximum:
                    raise ValueError(f"{definition.label}不能大于{definition.maximum}")
                if definition.type == "integer" and not numeric.is_integer():
                    raise ValueError(f"{definition.label}必须是整数")
            if definition.options:
                allowed = {str(option["value"]) for option in definition.options}
                if str(value) not in allowed:
                    raise ValueError(f"{definition.label}不支持值{value}")
        return resolved

    @staticmethod
    def _apply_parameter_filters(
        spec: StrategySpec, frame: pd.DataFrame, parameters: dict[str, Any]
    ) -> pd.DataFrame:
        def at_most(column: str, key: str) -> None:
            nonlocal frame
            if column in frame and key in parameters:
                values = pd.to_numeric(frame[column], errors="coerce")
                frame = frame[values <= float(parameters[key])]

        def at_least(column: str, key: str) -> None:
            nonlocal frame
            if column in frame and key in parameters:
                values = pd.to_numeric(frame[column], errors="coerce")
                frame = frame[values >= float(parameters[key])]

        if spec.id == "persistent_low_turnover_breakout":
            at_least("breakout_volume_multiple", "minVolumeMultiple")
            at_most("prior_turnover_ma20", "maxTurnover20")
            at_most("prior_range120_pct", "maxRange120")
        elif spec.id == "close_breakout_confirmation":
            at_least("day_return_pct", "minDayReturn")
            at_most("day_return_pct", "maxDayReturn")
            at_least("volume_ratio_vs_prior_5d", "minVolumeMultiple")
            at_most("range_10d_pct", "maxRange10")
            at_most("return_20d_pct", "maxReturn20")
        elif spec.id == "low_valuation_volume_record":
            at_most("pe_ttm", "maxPe")
            at_most("pb_mrq", "maxPb")
            at_least("volume_vs_prior_max", "minVolumeMultiple")
        elif spec.id == "low_pe_kdj":
            at_most("entry_pe_ttm", "maxPe")
        return frame

    def metadata(self, strategy_id: str) -> dict[str, Any]:
        spec = self.registry.get(strategy_id)
        try:
            frame = self.load_signals(strategy_id)
            status = "ready"
            start = frame[spec.signal_date_column].min().date().isoformat()
            end = frame[spec.signal_date_column].max().date().isoformat()
            signal_count = len(frame)
        except (FileNotFoundError, ValueError):
            status, start, end, signal_count = "draft", None, None, 0
        if status == "ready":
            defaults = self.resolve_parameters(spec, {})
            filtered = self._apply_parameter_filters(spec, frame.copy(), defaults)
            signal_count = len(filtered)
            if signal_count:
                start = filtered[spec.signal_date_column].min().date().isoformat()
                end = filtered[spec.signal_date_column].max().date().isoformat()
        trained_count = sum(
            len(self.repository.list_decisions(session["sessionId"]))
            for session in self.repository.list_sessions(strategy_id=strategy_id)
        )
        return {
            "id": spec.id,
            "name": spec.name,
            "shortName": spec.short_name,
            "description": spec.description,
            "status": status,
            "period": {"start": start, "end": end},
            "signalCount": signal_count,
            "trainedCount": trained_count,
            "defaultParameters": [parameter.public() for parameter in spec.parameters],
            "primaryHorizonLabel": spec.outcome_label(spec.primary_horizon),
            "availableHorizons": spec.available_horizons,
            "rules": list(spec.rules),
        }

    def run(
        self,
        *,
        strategy_id: str,
        start_date: str | None,
        end_date: str | None,
        parameters: dict[str, Any],
        page: int,
        page_size: int,
    ) -> dict[str, Any]:
        spec, frame, resolved, horizon, outcome_column = self.filtered_signals(
            strategy_id,
            start_date=start_date,
            end_date=end_date,
            parameters=parameters,
        )
        summary = self.summarize(frame, spec, outcome_column)
        summary["evaluationLabel"] = spec.outcome_label(horizon)
        yearly = self.summarize_yearly(frame, spec, outcome_column)
        signals = self.paginate_signals(frame, spec, outcome_column, horizon, page, page_size)
        run = self.repository.save_backtest(
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            parameters=resolved,
            summary=summary,
            yearly=yearly,
            signals=signals,
        )
        run["horizon"] = horizon
        return run

    @staticmethod
    def summarize(frame: pd.DataFrame, spec: StrategySpec, outcome_column: str) -> dict[str, Any]:
        returns = pd.to_numeric(frame[outcome_column], errors="coerce").dropna()
        wins = returns[returns > 0]
        losses = returns[returns <= 0]
        return {
            "samples": int(len(returns)),
            "stocks": int(frame.loc[returns.index, spec.symbol_column].nunique())
            if len(returns)
            else 0,
            "winRatePct": json_value((returns > 0).mean() * 100 if len(returns) else None),
            "meanReturnPct": json_value(returns.mean() if len(returns) else None),
            "medianReturnPct": json_value(returns.median() if len(returns) else None),
            "profitFactor": json_value(
                wins.sum() / abs(losses.sum()) if len(wins) and losses.sum() < 0 else None
            ),
            "bestReturnPct": json_value(returns.max() if len(returns) else None),
            "worstReturnPct": json_value(returns.min() if len(returns) else None),
            "p10ReturnPct": json_value(returns.quantile(0.10) if len(returns) else None),
            "p90ReturnPct": json_value(returns.quantile(0.90) if len(returns) else None),
        }

    def summarize_yearly(
        self, frame: pd.DataFrame, spec: StrategySpec, outcome_column: str
    ) -> list[dict[str, Any]]:
        result = []
        for year, group in frame.groupby(frame[spec.signal_date_column].dt.year):
            summary = self.summarize(group, spec, outcome_column)
            result.append({"year": int(year), **summary})
        return result

    def paginate_signals(
        self,
        frame: pd.DataFrame,
        spec: StrategySpec,
        outcome_column: str,
        horizon: int,
        page: int,
        page_size: int,
    ) -> dict[str, Any]:
        ordered = frame.sort_values(spec.signal_date_column, ascending=False)
        start = (page - 1) * page_size
        selected = ordered.iloc[start : start + page_size]
        items = []
        for _, row in selected.iterrows():
            signal_date = pd.Timestamp(row[spec.signal_date_column]).date().isoformat()
            symbol = str(row[spec.symbol_column]).zfill(6)
            metrics = {
                _camel(column): json_value(row.get(column))
                for column in spec.point_in_time_metrics
                if column in row
            }
            items.append(
                {
                    "sampleId": self.sample_id(spec.id, symbol, signal_date),
                    "signalDate": signal_date,
                    "symbol": symbol,
                    "name": json_value(row.get(spec.name_column)),
                    "entryPrice": json_value(row.get(spec.entry_price_column), 4),
                    "outcomeReturnPct": json_value(row.get(outcome_column)),
                    "exitDate": json_value(row.get(spec.exit_date_columns.get(horizon, ""))),
                    "exitPrice": json_value(row.get(spec.exit_price_columns.get(horizon, "")), 4),
                    "exitReason": json_value(
                        row.get("dynamic_exit_reason_label") if horizon == 0 else None
                    ),
                    "holdingDays": json_value(
                        row.get("dynamic_holding_days") if horizon == 0 else horizon
                    ),
                    "metrics": metrics,
                }
            )
        return {
            "items": items,
            "page": page,
            "pageSize": page_size,
            "total": len(ordered),
        }

    @staticmethod
    def sample_id(strategy_id: str, symbol: str, signal_date: str) -> str:
        raw = f"{strategy_id}|{symbol}|{signal_date}".encode()
        return hashlib.sha256(raw).hexdigest()[:24]
