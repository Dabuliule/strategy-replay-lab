from __future__ import annotations

from typing import Any

import pandas as pd
from fastapi import APIRouter, Request

from app.api.dependencies import AppServices
from app.api.replay import positions_state, public_trade_statistics

router = APIRouter(prefix="/api/review", tags=["review"])


@router.get("/summary")
def review_summary(request: Request) -> dict[str, Any]:
    services: AppServices = request.app.state.services
    trades = services.journal.list_trades()
    as_of: pd.Timestamp | None = None
    if not trades.empty:
        latest_dates = []
        for symbol in trades["symbol"].unique():
            frame = services.load_daily(symbol)
            if not frame.empty:
                latest_dates.append(pd.Timestamp(frame.iloc[-1]["date"]))
        as_of = max(latest_dates) if latest_dates else trades["trade_date"].max()
    positions: list[dict[str, Any]] = []
    account = {
        "cash": services.journal.initial_cash,
        "market_value": 0.0,
        "equity": services.journal.initial_cash,
        "total_pnl": 0.0,
        "total_return_pct": 0.0,
    }
    if as_of is not None:
        positions, marks = positions_state(services, as_of, reveal=True)
        account = services.journal.account_snapshot(marks, as_of=as_of)

    training = [
        services.training.strategy_summary(spec.id) for spec in services.backtests.registry.all()
    ]
    categories = {"boughtUp": 0, "boughtDown": 0, "skippedUp": 0, "skippedDown": 0}
    for item in training:
        for key in categories:
            categories[key] += int(item["categories"][key])
    decided = sum(categories.values())
    correct = categories["boughtUp"] + categories["skippedDown"]
    return {
        "asOf": as_of.date().isoformat() if as_of is not None else None,
        "account": account,
        "positions": positions,
        "trading": public_trade_statistics(services, as_of),
        "training": {
            "decided": decided,
            "decisionAccuracyPct": round(correct / decided * 100, 6) if decided else None,
            "categories": categories,
            "strategies": training,
        },
    }
