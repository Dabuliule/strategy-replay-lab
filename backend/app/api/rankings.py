from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.dependencies import AppServices
from app.rankings.service import RankingDataUnavailableError

router = APIRouter(prefix="/api/rankings", tags=["rankings"])


def services(request: Request) -> AppServices:
    return request.app.state.services


@router.get("/returns")
def return_rankings(
    request: Request,
    start_date: Annotated[date, Query(alias="startDate")],
    end_date: Annotated[date, Query(alias="endDate")],
    mode: Literal["rolling", "range"] = "rolling",
    direction: Literal["gainers", "losers"] = "gainers",
    window: Annotated[int, Query(ge=1, le=250)] = 5,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    app_services = services(request)
    daily_collector = app_services.data.daily_collector
    try:
        # The collector lock spans status/universe capture and every Parquet read made by the
        # ranking service. A collection run therefore cannot expose a half-updated cohort.
        with daily_collector.ranking_snapshot_guard():
            daily_status = daily_collector.status()
            required_end_date = daily_collector.resolve_session_on_or_before(end_date)
            return app_services.rankings.rank(
                mode=mode,
                direction=direction,
                start_date=start_date,
                end_date=end_date,
                required_end_date=required_end_date,
                window=window,
                limit=limit,
                active_symbols=daily_collector.active_symbols(),
                daily_status=daily_status,
            )
    except RankingDataUnavailableError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except RuntimeError as error:
        # ranking_snapshot_guard is deliberately non-blocking: callers get an explicit retry
        # response instead of waiting behind a several-minute full-market collection.
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
