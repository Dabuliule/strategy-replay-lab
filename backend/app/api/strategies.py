from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.dependencies import AppServices
from app.api.schemas import BacktestRequest
from app.strategies.service import json_value

router = APIRouter(prefix="/api", tags=["strategies"])


def services(request: Request) -> AppServices:
    return request.app.state.services


@router.get("/strategies")
def list_strategies(request: Request) -> dict[str, Any]:
    s = services(request)
    return {"items": [s.backtests.metadata(spec.id) for spec in s.backtests.registry.all()]}


@router.get("/strategies/{strategy_id}")
def strategy_detail(strategy_id: str, request: Request) -> dict[str, Any]:
    s = services(request)
    try:
        metadata = s.backtests.metadata(strategy_id)
        spec, frame, parameters, horizon, outcome_column = s.backtests.filtered_signals(
            strategy_id, parameters={}
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (FileNotFoundError, ValueError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    mechanical = s.backtests.summarize(frame, spec, outcome_column)
    training = s.training.strategy_summary(strategy_id)
    human_win = training["buyWinRatePct"]
    mechanical_win = mechanical["winRatePct"]
    metadata.update(
        {
            "parameters": parameters,
            "horizon": horizon,
            "backtestSummary": mechanical,
            "trainingSummary": training,
            "compare": {
                "mechanicalSamples": mechanical["samples"],
                "humanDecisions": training["decided"],
                "humanBuys": training["bought"],
                "mechanicalWinRatePct": mechanical_win,
                "humanBuyWinRatePct": human_win,
                "winRateLiftPctPoints": json_value(
                    float(human_win) - float(mechanical_win)
                    if human_win is not None and mechanical_win is not None
                    else None
                ),
                "mechanicalMeanReturnPct": mechanical["meanReturnPct"],
                "humanBuyMeanReturnPct": training["buyMeanReturnPct"],
            },
        }
    )
    return metadata


@router.post("/backtests")
def run_backtest(payload: BacktestRequest, request: Request) -> dict[str, Any]:
    try:
        return services(request).backtests.run(
            strategy_id=payload.strategy_id,
            start_date=payload.start_date,
            end_date=payload.end_date,
            parameters=payload.parameters,
            page=payload.page,
            page_size=payload.page_size,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (FileNotFoundError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/backtests")
def list_backtests(
    request: Request, strategy_id: str | None = Query(default=None, alias="strategyId")
) -> dict[str, Any]:
    return {"items": services(request).research.list_backtests(strategy_id)}


@router.get("/backtests/{run_id}")
def get_backtest(run_id: str, request: Request) -> dict[str, Any]:
    run = services(request).research.get_backtest(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="回测版本不存在")
    return run
