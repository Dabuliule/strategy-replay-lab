from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.api.dependencies import AppServices
from app.api.schemas import DataRefreshRequest

router = APIRouter(prefix="/api/data", tags=["data"])


def services(request: Request) -> AppServices:
    return request.app.state.services


@router.get("/status")
def data_status(request: Request) -> dict[str, Any]:
    return services(request).data.status()


@router.post("/refresh")
def refresh(payload: DataRefreshRequest, request: Request) -> dict[str, Any]:
    try:
        return services(request).data.refresh(payload.dataset, payload.force)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request) -> dict[str, Any]:
    job = services(request).research.get_data_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="数据任务不存在")
    return job
