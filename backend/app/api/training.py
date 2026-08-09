from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.dependencies import AppServices
from app.api.schemas import TrainingDecisionRequest, TrainingSessionCreate

router = APIRouter(prefix="/api/training", tags=["training"])


def services(request: Request) -> AppServices:
    return request.app.state.services


def handle_error(error: Exception) -> HTTPException:
    if isinstance(error, KeyError):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, PermissionError):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, StopIteration):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(error, FileNotFoundError):
        return HTTPException(status_code=503, detail=str(error))
    return HTTPException(status_code=422, detail=str(error))


@router.post("/sessions")
def create_session(payload: TrainingSessionCreate, request: Request) -> dict[str, Any]:
    try:
        return services(request).training.create_session(
            strategy_id=payload.strategy_id,
            start_date=payload.start_date,
            end_date=payload.end_date,
            mode=payload.mode,
            seed=payload.seed,
        )
    except Exception as error:
        raise handle_error(error) from error


@router.get("/sessions")
def list_sessions(
    request: Request,
    strategy_id: str = Query(alias="strategyId"),
) -> dict[str, Any]:
    try:
        services(request).backtests.registry.get(strategy_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"items": services(request).research.list_sessions(strategy_id=strategy_id)}


@router.get("/sessions/recent")
def recent_session(
    request: Request,
    strategy_id: str = Query(alias="strategyId"),
) -> dict[str, Any]:
    try:
        session = services(request).training.recent_session(strategy_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"session": session}


@router.get("/sessions/{session_id}")
def get_session(session_id: str, request: Request) -> dict[str, Any]:
    session = services(request).research.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="训练会话不存在")
    return session


@router.get("/sessions/{session_id}/sample")
def current_sample(
    session_id: str,
    request: Request,
    reveal_identity: bool = Query(default=False, alias="revealIdentity"),
) -> dict[str, Any]:
    try:
        return services(request).training.sample(session_id, reveal_identity)
    except Exception as error:
        raise handle_error(error) from error


@router.post("/sessions/{session_id}/decisions")
def decide(session_id: str, payload: TrainingDecisionRequest, request: Request) -> dict[str, Any]:
    try:
        return services(request).training.decide(session_id, payload.model_dump(by_alias=True))
    except Exception as error:
        raise handle_error(error) from error


@router.get("/sessions/{session_id}/outcome")
def outcome(session_id: str, request: Request) -> dict[str, Any]:
    try:
        return services(request).training.outcome(session_id)
    except Exception as error:
        raise handle_error(error) from error


@router.post("/sessions/{session_id}/advance")
def advance(session_id: str, request: Request) -> dict[str, Any]:
    try:
        return services(request).training.advance(session_id)
    except Exception as error:
        raise handle_error(error) from error


@router.get("/sessions/{session_id}/summary")
def summary(session_id: str, request: Request) -> dict[str, Any]:
    try:
        return services(request).training.summary(session_id)
    except Exception as error:
        raise handle_error(error) from error
