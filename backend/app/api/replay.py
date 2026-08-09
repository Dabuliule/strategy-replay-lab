from __future__ import annotations

from typing import Annotated, Any, Literal

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from app.analytics import build_equity_curve, build_trade_statistics
from app.api.dependencies import AppServices
from app.api.schemas import InitialCashRequest, TradeRequest
from app.market import trading_date_at_offset
from app.market.serialization import number, serialize_bar
from app.trading import (
    COMMISSION_RATE,
    SELL_STAMP_DUTY_RATE,
    TRANSFER_FEE_RATE,
    TradeValidationError,
    quantity_for_budget,
)

router = APIRouter(prefix="/api", tags=["replay"])
WINDOWS = {"65": 65, "125": 125, "250": 250, "500": 500, "all": None}


def services(request: Request) -> AppServices:
    return request.app.state.services


def positions_state(
    s: AppServices, as_of: pd.Timestamp, reveal: bool
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    rows, marks = [], {}
    for position in s.journal.positions(as_of=as_of).itertuples(index=False):
        try:
            bar = s.market.bar_on_or_before(s.load_daily(position.symbol), as_of)
        except ValueError:
            continue
        price = float(bar["close"])
        market_value = price * int(position.quantity)
        pnl = market_value - float(position.diluted_cost_basis)
        marks[position.symbol] = price
        rows.append(
            {
                "symbol": position.symbol,
                "name": position.name if reveal else None,
                "quantity": int(position.quantity),
                "averageCost": round(float(position.average_cost), 4),
                "dilutedCost": round(float(position.diluted_cost), 4),
                "markPrice": round(price, 4),
                "marketValue": round(market_value, 2),
                "unrealizedPnl": round(market_value - float(position.cost_basis), 2),
                "positionPnl": round(pnl, 2),
                "returnPct": number(
                    pnl / float(position.diluted_cost_basis) * 100
                    if float(position.diluted_cost_basis) > 0
                    else None,
                    3,
                ),
            }
        )
    return rows, marks


def trades_state(s: AppServices, as_of: pd.Timestamp, reveal: bool) -> list[dict[str, Any]]:
    trades = s.journal.list_trades(as_of=as_of)
    if trades.empty:
        return []
    return [
        {
            "id": int(row.id),
            "date": pd.Timestamp(row.trade_date).date().isoformat(),
            "symbol": row.symbol,
            "name": row.name if reveal else None,
            "side": row.side,
            "price": round(float(row.price), 4),
            "quantity": int(row.quantity),
            "grossAmount": round(float(row.gross_amount), 2),
            "totalFee": round(float(row.total_fee), 2),
            "realizedPnl": number(row.realized_pnl, 2),
            "strategyTag": row.strategy_tag,
            "note": row.note,
        }
        for row in trades.sort_values(["trade_date", "id"], ascending=False).itertuples(index=False)
    ]


def public_trade_statistics(s: AppServices, as_of: pd.Timestamp | None = None) -> dict[str, Any]:
    trades = s.journal.list_trades(as_of=as_of)
    stats = build_trade_statistics(trades)
    maximum_drawdown = 0.0
    if as_of is not None and not trades.empty:
        prices = {
            symbol: s.load_daily(symbol)[["date", "close"]] for symbol in trades["symbol"].unique()
        }
        curve = build_equity_curve(trades, s.journal.initial_cash, prices, as_of)
        if not curve.empty:
            maximum_drawdown = float(curve["drawdown_pct"].min())
    return {
        "totalTrades": int(stats["total_trades"]),
        "buyTrades": int(stats["buy_trades"]),
        "sellTrades": int(stats["sell_trades"]),
        "realizedPnl": number(stats["realized_pnl"], 2),
        "totalFees": number(stats["total_fees"], 2),
        "winRatePct": number(stats["win_rate_pct"], 3),
        "averageWin": number(stats["average_win"], 2),
        "averageLoss": number(stats["average_loss"], 2),
        "profitLossRatio": number(stats["profit_loss_ratio"], 3),
        "profitFactor": number(stats["profit_factor"], 3),
        "maximumWin": number(stats["maximum_win"], 2),
        "maximumLoss": number(stats["maximum_loss"], 2),
        "averageHoldingDays": number(stats["average_holding_days"], 1),
        "maximumDrawdownPct": round(maximum_drawdown, 3),
        "strategyTags": [
            {
                "tag": row["tag"],
                "trades": int(row["trades"]),
                "sellTrades": int(row["sell_trades"]),
                "realizedPnl": number(row["realized_pnl"], 2),
                "winRatePct": number(row["win_rate_pct"], 3),
                "fees": number(row["fees"], 2),
            }
            for row in stats["strategy_tags"]
        ],
    }


@router.get("/health")
def health(request: Request) -> dict[str, str]:
    s = services(request)
    return {"status": "ok", "database": s.journal.path.name}


@router.get("/securities")
def securities(request: Request, reveal: bool = False) -> dict[str, Any]:
    return {
        "items": [
            {"symbol": item.symbol, "name": item.name if reveal else None}
            for item in services(request).market.securities()
        ],
        "revealed": reveal,
    }


@router.get("/replay")
def replay(
    request: Request,
    symbol: Annotated[str, Query(pattern=r"^\d{6}$")] = "000001",
    date: str | None = None,
    offset: Annotated[int, Query(ge=-1, le=1)] = 0,
    window: Literal["65", "125", "250", "500", "all"] = "250",
    reveal: bool = False,
) -> dict[str, Any]:
    s = services(request)
    s.data.watch_minute_symbol(symbol)
    try:
        frame = s.load_daily(symbol)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    try:
        selected = (
            pd.Timestamp(date)
            if date
            else pd.Timestamp(frame.iloc[max(0, len(frame) - 253)]["date"])
        )
        actual_date = pd.Timestamp(s.market.bar_on_or_before(frame, selected)["date"])
        if offset:
            actual_date = trading_date_at_offset(frame, actual_date, offset)
    except (ValueError, TypeError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    eligible = frame[frame["date"] <= actual_date]
    chart = eligible.tail(WINDOWS[window]) if WINDOWS[window] else eligible
    current = eligible.iloc[-1]
    previous_close = (
        float(eligible.iloc[-2]["close"]) if len(eligible) > 1 else float(current["open"])
    )
    close = float(current["close"])
    positions, marks = positions_state(s, actual_date, reveal)
    snapshot = s.journal.account_snapshot(marks, as_of=actual_date)
    trades = trades_state(s, actual_date, reveal)
    return {
        "symbol": symbol,
        "name": s.market.name_for(symbol) if reveal else None,
        "identityRevealed": reveal,
        "date": actual_date.date().isoformat(),
        "canPrevious": actual_date > pd.Timestamp(frame.iloc[0]["date"]),
        "canNext": actual_date < pd.Timestamp(frame.iloc[-1]["date"]),
        "bars": [serialize_bar(row) for row in chart.itertuples(index=False)],
        "quote": {
            "close": round(close, 4),
            "change": round(close - previous_close, 4),
            "changePct": round((close / previous_close - 1) * 100 if previous_close else 0, 4),
            "open": number(current.get("open"), 4),
            "high": number(current.get("high"), 4),
            "low": number(current.get("low"), 4),
            "amount": number(current.get("amount"), 2),
            "turnoverRate": number(current.get("turnover_rate"), 4),
        },
        "account": {
            key: round(float(value), 4 if key == "total_return_pct" else 2)
            for key, value in snapshot.items()
        },
        "positions": positions,
        "trades": trades,
        "chartTrades": [trade for trade in trades if trade["symbol"] == symbol],
        "statistics": public_trade_statistics(s, actual_date),
        "maxBuyQuantity": quantity_for_budget(snapshot["cash"], close),
        "sellableQuantity": s.journal.sellable_quantity(symbol, actual_date),
        "fees": {
            "commissionRate": COMMISSION_RATE,
            "transferRate": TRANSFER_FEE_RATE,
            "sellStampRate": SELL_STAMP_DUTY_RATE,
        },
    }


@router.post("/trades")
def execute_trade(request: Request, payload: TradeRequest) -> dict[str, Any]:
    s = services(request)
    s.data.watch_minute_symbol(payload.symbol)
    try:
        frame = s.load_daily(payload.symbol)
        bar = s.market.bar_on_or_before(frame, pd.Timestamp(payload.trade_date))
        actual_date = pd.Timestamp(bar["date"])
        if actual_date.date().isoformat() != payload.trade_date:
            raise TradeValidationError("只能在真实交易日按当日收盘价成交")
        trade_id = s.journal.execute_trade(
            trade_date=actual_date,
            symbol=payload.symbol,
            name=s.market.name_for(payload.symbol),
            side=payload.side,
            price_type="close",
            price=float(bar["close"]),
            quantity=payload.quantity,
            strategy_tag=payload.strategy_tag,
            note=payload.note,
        )
    except (KeyError, ValueError, TradeValidationError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"tradeId": trade_id, "message": f"交易 #{trade_id} 已记录"}


@router.post("/trades/void-last")
def void_last_trade(request: Request) -> dict[str, Any]:
    try:
        trade_id = services(request).journal.void_last_trade()
    except TradeValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"tradeId": trade_id, "message": f"交易 #{trade_id} 已撤销"}


@router.post("/account/initial-cash")
def set_initial_cash(request: Request, payload: InitialCashRequest) -> dict[str, Any]:
    try:
        services(request).journal.set_initial_cash(payload.value)
    except TradeValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"initialCash": services(request).journal.initial_cash}


@router.get("/trades.csv")
def export_trades(request: Request) -> Response:
    content = services(request).journal.list_trades(include_voided=True).to_csv(index=False)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="alpha-replay-trades.csv"'},
    )
