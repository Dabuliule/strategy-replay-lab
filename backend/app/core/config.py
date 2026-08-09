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
    )


settings = load_settings()
