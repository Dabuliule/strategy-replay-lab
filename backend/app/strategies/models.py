from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

ParameterType = Literal["number", "integer", "select", "boolean"]


@dataclass(frozen=True)
class ParameterDefinition:
    key: str
    label: str
    type: ParameterType
    default: Any
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    options: tuple[dict[str, Any], ...] = ()

    def public(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "key": self.key,
            "label": self.label,
            "type": self.type,
            "default": self.default,
        }
        if self.minimum is not None:
            result["min"] = self.minimum
        if self.maximum is not None:
            result["max"] = self.maximum
        if self.step is not None:
            result["step"] = self.step
        if self.options:
            result["options"] = list(self.options)
        return result


@dataclass(frozen=True)
class StrategySpec:
    id: str
    name: str
    short_name: str
    description: str
    rules: tuple[str, ...]
    signal_file: str
    summary_file: str | None
    yearly_file: str | None
    signal_date_column: str
    symbol_column: str
    name_column: str
    entry_price_column: str
    primary_horizon: int
    outcome_columns: dict[int, str]
    outcome_labels: dict[int, str] = field(default_factory=dict)
    exit_date_columns: dict[int, str] = field(default_factory=dict)
    exit_price_columns: dict[int, str] = field(default_factory=dict)
    point_in_time_metrics: tuple[str, ...] = ()
    parameters: tuple[ParameterDefinition, ...] = ()
    base_filter: dict[str, Any] = field(default_factory=dict)

    @property
    def available_horizons(self) -> list[int]:
        return sorted(self.outcome_columns)

    @property
    def primary_horizon_label(self) -> str:
        if self.primary_horizon in self.outcome_labels:
            return self.outcome_labels[self.primary_horizon]
        suffix = "个交易日" if self.primary_horizon < 250 else "约1年"
        return f"{self.primary_horizon}{suffix}" if self.primary_horizon < 250 else suffix

    def outcome_label(self, horizon: int) -> str:
        if horizon in self.outcome_labels:
            return self.outcome_labels[horizon]
        if horizon == 0:
            return "按策略退出"
        suffix = "个交易日" if horizon < 250 else "约1年"
        return f"观察{horizon}{suffix}" if horizon < 250 else "观察约1年"
