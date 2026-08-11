from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import data, rankings, replay, review, strategies, training
from app.api.dependencies import AppServices
from app.core.config import Settings
from app.core.config import settings as default_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    configured = settings or default_settings

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.services.data.start_background_tasks()
        try:
            yield
        finally:
            application.state.services.data.shutdown()

    application = FastAPI(
        title="AlphaReplay API",
        version="0.1.0",
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    application.state.services = AppServices(configured)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(replay.router)
    application.include_router(strategies.router)
    application.include_router(training.router)
    application.include_router(data.router)
    application.include_router(review.router)
    application.include_router(rankings.router)

    frontend_dist = configured.frontend_dist
    if (frontend_dist / "assets").exists():
        application.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")

    @application.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        index = frontend_dist / "index.html"
        if not index.exists():
            raise HTTPException(status_code=503, detail="前端尚未构建")
        candidate = (frontend_dist / path).resolve()
        if path and candidate.is_file() and frontend_dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)

    return application


app = create_app()
