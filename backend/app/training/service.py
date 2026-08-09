from __future__ import annotations

import secrets
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

from app.market.indicators import add_indicators
from app.market.repository import LocalMarketData
from app.market.serialization import serialize_bar
from app.research.repository import ResearchRepository
from app.strategies.service import BacktestService, _camel, json_value


class TrainingService:
    """Blind, strategy-isolated decision training over historical signals."""

    def __init__(
        self,
        backtests: BacktestService,
        repository: ResearchRepository,
        market: LocalMarketData,
    ) -> None:
        self.backtests = backtests
        self.repository = repository
        self.market = market

    def create_session(
        self,
        *,
        strategy_id: str,
        start_date: str | None,
        end_date: str | None,
        mode: str,
        seed: int | None,
    ) -> dict[str, Any]:
        # Validates the strategy and date range before creating durable state.
        _, frame, _, _, _ = self.backtests.filtered_signals(
            strategy_id,
            start_date=start_date,
            end_date=end_date,
            parameters={},
            require_outcome=True,
        )
        chosen_seed = seed if seed is not None else secrets.randbelow(2_147_483_647)
        return self.repository.create_session(
            strategy_id=strategy_id,
            start_date=start_date,
            end_date=end_date,
            mode=mode,
            seed=chosen_seed,
            total_samples=len(frame),
        )

    def recent_session(self, strategy_id: str) -> dict[str, Any] | None:
        # The strategy filter is mandatory: a session from another strategy is never resumed.
        self.backtests.registry.get(strategy_id)
        return self.repository.latest_session(strategy_id)

    @lru_cache(maxsize=64)
    def _ordered_frame(
        self,
        strategy_id: str,
        start_date: str | None,
        end_date: str | None,
        mode: str,
        seed: int,
    ) -> pd.DataFrame:
        spec, frame, _, _, _ = self.backtests.filtered_signals(
            strategy_id,
            start_date=start_date,
            end_date=end_date,
            parameters={},
            require_outcome=True,
        )
        frame = frame.sort_values([spec.signal_date_column, spec.symbol_column]).reset_index(
            drop=True
        )
        if mode == "random" and len(frame):
            order = np.random.default_rng(seed).permutation(len(frame))
            frame = frame.iloc[order].reset_index(drop=True)
        return frame

    def _session_and_row(self, session_id: str) -> tuple[dict[str, Any], Any, Any]:
        session = self.repository.get_session(session_id)
        if session is None:
            raise KeyError("训练会话不存在")
        if session["currentIndex"] >= session["total"]:
            raise StopIteration("训练会话已经完成")
        spec = self.backtests.registry.get(session["strategyId"])
        frame = self._ordered_frame(
            session["strategyId"],
            session["startDate"],
            session["endDate"],
            session["mode"],
            session["seed"],
        )
        if session["currentIndex"] >= len(frame):
            raise RuntimeError("训练数据集已变化，请新建训练会话")
        return session, spec, frame.iloc[session["currentIndex"]]

    def sample(self, session_id: str, reveal_identity: bool = False) -> dict[str, Any]:
        session, spec, row = self._session_and_row(session_id)
        signal_date = pd.Timestamp(row[spec.signal_date_column]).date().isoformat()
        symbol = str(row[spec.symbol_column]).zfill(6)
        sample_id = self.backtests.sample_id(spec.id, symbol, signal_date)
        decision = self.repository.get_decision(session_id, sample_id)
        if reveal_identity and decision is None:
            raise PermissionError("锁定买入或跳过判断后才能揭示股票身份")
        daily = add_indicators(self.market.load_daily(symbol))
        # This is the core no-lookahead boundary: no caller flag can move it past signal_date.
        visible = daily[daily["date"] <= pd.Timestamp(signal_date)].tail(250)
        if visible.empty:
            raise ValueError(f"{symbol}在信号日之前没有可用日线")
        metrics = {
            _camel(column): json_value(row.get(column))
            for column in spec.point_in_time_metrics
            if column in row
        }
        identity_revealed = bool(reveal_identity and decision is not None)
        return {
            "sessionId": session_id,
            "index": session["currentIndex"] + 1,
            "total": session["total"],
            "sample": {
                "sampleId": sample_id,
                "signalDate": signal_date,
                "symbol": symbol if identity_revealed else None,
                "name": self.market.name_for(symbol) if identity_revealed else None,
                "hiddenLabel": f"样本 {sample_id[:6].upper()}",
                "entryPrice": json_value(row[spec.entry_price_column], 4),
                "bars": [serialize_bar(item) for item in visible.itertuples(index=False)],
                "signalMetrics": metrics,
                "identityRevealed": identity_revealed,
                "decisionLocked": decision is not None,
                "decision": decision,
            },
        }

    def decide(self, session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        session, spec, row = self._session_and_row(session_id)
        signal_date = pd.Timestamp(row[spec.signal_date_column]).date().isoformat()
        symbol = str(row[spec.symbol_column]).zfill(6)
        expected_id = self.backtests.sample_id(spec.id, symbol, signal_date)
        if payload["sampleId"] != expected_id:
            raise ValueError("sampleId不是当前训练样本")
        durable = {
            **payload,
            "sessionId": session_id,
            "strategyId": session["strategyId"],
            "symbol": symbol,
            "signalDate": signal_date,
        }
        return self.repository.save_decision(durable)

    def outcome(self, session_id: str) -> dict[str, Any]:
        session, spec, row = self._session_and_row(session_id)
        signal_date = pd.Timestamp(row[spec.signal_date_column]).date().isoformat()
        symbol = str(row[spec.symbol_column]).zfill(6)
        sample_id = self.backtests.sample_id(spec.id, symbol, signal_date)
        decision = self.repository.get_decision(session_id, sample_id)
        if decision is None:
            raise PermissionError("锁定买入或跳过判断后才能查看身份和未来结果")
        defaults = self.backtests.resolve_parameters(spec, {})
        horizon = int(defaults.get("horizon", spec.primary_horizon))
        outcome_column = spec.outcome_columns[horizon]
        outcome = json_value(row.get(outcome_column))
        if outcome is None:
            classification = "unavailable"
        elif decision["decision"] == "buy":
            classification = "boughtUp" if float(outcome) > 0 else "boughtDown"
        else:
            classification = "skippedUp" if float(outcome) > 0 else "skippedDown"
        return {
            "sampleId": sample_id,
            "symbol": symbol,
            "name": self.market.name_for(symbol),
            "signalDate": signal_date,
            "entryPrice": json_value(row.get(spec.entry_price_column), 4),
            "outcomeReturnPct": outcome,
            "outcomeLabel": spec.outcome_label(horizon),
            "classification": classification,
            "exitDate": json_value(row.get(spec.exit_date_columns.get(horizon, ""))),
            "exitPrice": json_value(row.get(spec.exit_price_columns.get(horizon, "")), 4),
            "exitReason": json_value(
                row.get("dynamic_exit_reason_label") if horizon == 0 else None
            ),
            "decision": decision,
        }

    def advance(self, session_id: str) -> dict[str, Any]:
        session, spec, row = self._session_and_row(session_id)
        signal_date = pd.Timestamp(row[spec.signal_date_column]).date().isoformat()
        symbol = str(row[spec.symbol_column]).zfill(6)
        sample_id = self.backtests.sample_id(spec.id, symbol, signal_date)
        if self.repository.get_decision(session_id, sample_id) is None:
            raise ValueError("必须先锁定当前样本的买入或跳过判断")
        return self.repository.advance_session(session_id)

    def summary(self, session_id: str) -> dict[str, Any]:
        session = self.repository.get_session(session_id)
        if session is None:
            raise KeyError("训练会话不存在")
        outcomes = self._outcome_map(
            session["strategyId"],
            session["startDate"],
            session["endDate"],
            session["mode"],
            session["seed"],
        )
        decisions = self.repository.list_decisions(session_id)
        categories = {"boughtUp": 0, "boughtDown": 0, "skippedUp": 0, "skippedDown": 0}
        buy_returns: list[float] = []
        for decision in decisions:
            value = outcomes.get(decision["sampleId"])
            if value is None:
                continue
            if decision["decision"] == "buy":
                buy_returns.append(value)
                categories["boughtUp" if value > 0 else "boughtDown"] += 1
            else:
                categories["skippedUp" if value > 0 else "skippedDown"] += 1
        decided = sum(categories.values())
        bought = categories["boughtUp"] + categories["boughtDown"]
        skipped = categories["skippedUp"] + categories["skippedDown"]
        correct = categories["boughtUp"] + categories["skippedDown"]
        return {
            "sessionId": session_id,
            "strategyId": session["strategyId"],
            "decided": decided,
            "bought": bought,
            "skipped": skipped,
            "buyWinRatePct": json_value(categories["boughtUp"] / bought * 100 if bought else None),
            "avoidRatePct": json_value(
                categories["skippedDown"] / skipped * 100 if skipped else None
            ),
            "decisionAccuracyPct": json_value(correct / decided * 100 if decided else None),
            "buyMeanReturnPct": json_value(np.mean(buy_returns) if buy_returns else None),
            "categories": categories,
        }

    @lru_cache(maxsize=64)
    def _outcome_map(
        self,
        strategy_id: str,
        start_date: str | None,
        end_date: str | None,
        mode: str,
        seed: int,
    ) -> dict[str, float]:
        spec = self.backtests.registry.get(strategy_id)
        frame = self._ordered_frame(strategy_id, start_date, end_date, mode, seed)
        defaults = self.backtests.resolve_parameters(spec, {})
        horizon = int(defaults.get("horizon", spec.primary_horizon))
        outcome_column = spec.outcome_columns[horizon]
        outcomes: dict[str, float] = {}
        for row in frame.itertuples(index=False):
            signal_date = pd.Timestamp(getattr(row, spec.signal_date_column)).date().isoformat()
            symbol = str(getattr(row, spec.symbol_column)).zfill(6)
            value = json_value(getattr(row, outcome_column))
            if value is not None:
                outcomes[self.backtests.sample_id(spec.id, symbol, signal_date)] = float(value)
        return outcomes

    def strategy_summary(self, strategy_id: str) -> dict[str, Any]:
        self.backtests.registry.get(strategy_id)
        sessions = self.repository.list_sessions(strategy_id=strategy_id)
        categories = {"boughtUp": 0, "boughtDown": 0, "skippedUp": 0, "skippedDown": 0}
        weighted_buy_sum = 0.0
        for session in sessions:
            summary = self.summary(session["sessionId"])
            for key in categories:
                categories[key] += int(summary["categories"][key])
            if summary["buyMeanReturnPct"] is not None:
                weighted_buy_sum += float(summary["buyMeanReturnPct"]) * int(summary["bought"])
        bought = categories["boughtUp"] + categories["boughtDown"]
        skipped = categories["skippedUp"] + categories["skippedDown"]
        decided = bought + skipped
        correct = categories["boughtUp"] + categories["skippedDown"]
        return {
            "strategyId": strategy_id,
            "sessions": len(sessions),
            "decided": decided,
            "bought": bought,
            "skipped": skipped,
            "buyWinRatePct": json_value(categories["boughtUp"] / bought * 100 if bought else None),
            "avoidRatePct": json_value(
                categories["skippedDown"] / skipped * 100 if skipped else None
            ),
            "decisionAccuracyPct": json_value(correct / decided * 100 if decided else None),
            "buyMeanReturnPct": json_value(weighted_buy_sum / bought if bought else None),
            "categories": categories,
        }
