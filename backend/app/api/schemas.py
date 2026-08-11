from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def _camel(name: str) -> str:
    head, *tail = name.split("_")
    return head + "".join(part.capitalize() for part in tail)


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=_camel, populate_by_name=True)


class InitialCashRequest(ApiModel):
    value: float = Field(gt=0)


class TradeRequest(ApiModel):
    symbol: str = Field(pattern=r"^\d{6}$")
    trade_date: str
    side: Literal["buy", "sell"]
    quantity: int = Field(gt=0)
    strategy_tag: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=500)


class BacktestRequest(ApiModel):
    strategy_id: str
    start_date: str | None = None
    end_date: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=500)


class TrainingSessionCreate(ApiModel):
    strategy_id: str
    start_date: str | None = None
    end_date: str | None = None
    mode: Literal["random", "chronological"] = "random"
    seed: int | None = None


class TrainingDecisionRequest(ApiModel):
    sample_id: str = Field(min_length=8, max_length=80)
    decision: Literal["buy", "skip"]
    confidence: int = Field(ge=1, le=5)
    reasons: list[str] = Field(default_factory=list, max_length=20)
    risk_note: str = Field(default="", max_length=1000)
    note: str = Field(default="", max_length=2000)
    position_pct: float | None = Field(default=None, gt=0, le=100)


class DataRefreshRequest(ApiModel):
    dataset: Literal["spot", "daily"] = "spot"
    force: bool = False


# Response shapes intentionally live beside request models so the frontend has one contract source.
DATA_STATUS_RESPONSE_EXAMPLE = {
    "datasets": {
        "daily": {
            "status": "ready",
            "securities": 3083,
            "files": 12332,
            "latestDate": "2026-08-07",
            "expectedLatestDate": "2026-08-07",
            "universeDate": "2026-08-07",
            "universeStale": False,
            "coverageDate": "2026-08-07",
            "coveredSecurities": 3083,
            "verifiedSecurities": 3083,
            "totalSecurities": 3083,
            "coveragePct": 100.0,
            "complete": True,
            "stale": False,
            "message": "全市场日线已共同覆盖至 2026-08-07",
        },
        "valuation": {
            "status": "ready",
            "securities": 3061,
            "files": 3061,
            "latestDate": "2026-07-31",
        },
        "spot": {"status": "ready", "snapshots": 7, "securities": 3083, "latestDate": "2026-08-04"},
        "minute1m": {
            "status": "running",
            "enabled": True,
            "frequency": "1m",
            "schemaVersion": 1,
            "schemaColumns": [
                "timestamp",
                "trade_date",
                "symbol",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "amount",
                "vwap",
                "source",
                "quality",
                "is_complete",
                "frequency",
                "schema_version",
            ],
            "provider": "AKShare / 新浪免费分时（东方财富备用）",
            "scope": "沪深主板收盘全量 + 关注股票盘中每分钟",
            "securities": 1200,
            "files": 1200,
            "rows": 289200,
            "latestDate": "2026-08-04",
            "processedSymbols": 1200,
            "totalSymbols": 3045,
            "message": "已处理 1200/3045 只股票",
            "watchedSymbols": ["000001"],
            "liveStatus": "ready",
            "liveMessage": "盘中更新完成：成功 1 只，失败 0 只",
        },
    },
    "journal": {
        "exists": True,
        "trades": 0,
        "totalTrades": 0,
        "voidedTrades": 0,
        "lastTradeDate": None,
        "sizeBytes": 4096,
    },
    "research": {"backtestRuns": 0, "trainingSessions": 0, "decisions": 0},
}

DATA_REFRESH_RESPONSE_EXAMPLE = {
    "jobId": "uuid",
    "dataset": "spot",
    "status": "queued",
    "createdAt": "2026-08-04T15:00:00",
    "startedAt": None,
    "finishedAt": None,
    "message": "",
    "result": None,
}
