from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    project_root: Path
    daily_root: Path
    spot_root: Path
    valuation_root: Path
    reports_root: Path
    frontend_dist: Path
    journal_db: Path
    research_db: Path
    minute_root: Path | None = None
    minute_sync_enabled: bool = False
    minute_sync_workers: int = 2
    minute_sync_request_interval: float = 2.0
    daily_sync_enabled: bool = False
    daily_sync_workers: int = 2
    daily_sync_request_interval: float = 0.5
    daily_sync_overlap_days: int = 180


def _environment_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_settings() -> Settings:
    project_root = Path(__file__).resolve().parents[3]
    data_root = project_root / "data"
    return Settings(
        project_root=project_root,
        daily_root=Path(
            os.environ.get(
                "STRATEGY_REPLAY_DAILY_ROOT",
                data_root / "cache/akshare/daily/qfq",
            )
        ),
        spot_root=Path(os.environ.get("STRATEGY_REPLAY_SPOT_ROOT", data_root / "raw/spot")),
        valuation_root=Path(
            os.environ.get(
                "STRATEGY_REPLAY_VALUATION_ROOT",
                data_root / "cache/eastmoney/valuation",
            )
        ),
        reports_root=Path(
            os.environ.get("STRATEGY_REPLAY_REPORTS_ROOT", data_root / "research/strategies")
        ),
        frontend_dist=Path(
            os.environ.get("STRATEGY_REPLAY_FRONTEND_DIST", project_root / "frontend/dist")
        ),
        journal_db=Path(
            os.environ.get("STRATEGY_REPLAY_JOURNAL_DB", data_root / "trading_journal.sqlite3")
        ),
        research_db=Path(
            os.environ.get(
                "STRATEGY_REPLAY_RESEARCH_DB",
                data_root / "runtime/strategy_replay.sqlite3",
            )
        ),
        minute_root=Path(
            os.environ.get(
                "STRATEGY_REPLAY_MINUTE_ROOT",
                data_root / "cache/akshare/minute/1m",
            )
        ),
        minute_sync_enabled=_environment_bool("STRATEGY_REPLAY_MINUTE_SYNC_ENABLED", True),
        minute_sync_workers=max(
            1,
            min(4, int(os.environ.get("STRATEGY_REPLAY_MINUTE_SYNC_WORKERS", "2"))),
        ),
        minute_sync_request_interval=max(
            0.0,
            float(os.environ.get("STRATEGY_REPLAY_MINUTE_REQUEST_INTERVAL", "2.0")),
        ),
        daily_sync_enabled=_environment_bool("STRATEGY_REPLAY_DAILY_SYNC_ENABLED", True),
        daily_sync_workers=max(
            1,
            min(4, int(os.environ.get("STRATEGY_REPLAY_DAILY_SYNC_WORKERS", "2"))),
        ),
        daily_sync_request_interval=max(
            0.0,
            float(os.environ.get("STRATEGY_REPLAY_DAILY_REQUEST_INTERVAL", "0.5")),
        ),
        daily_sync_overlap_days=max(
            30,
            int(os.environ.get("STRATEGY_REPLAY_DAILY_OVERLAP_DAYS", "180")),
        ),
    )


settings = load_settings()
