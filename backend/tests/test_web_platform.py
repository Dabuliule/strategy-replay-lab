from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.data.service import DataService
from app.main import create_app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    daily_root = tmp_path / "data/cache/akshare/daily/qfq"
    spot_root = tmp_path / "data/raw/spot"
    valuation_root = tmp_path / "data/cache/eastmoney/valuation"
    reports_root = tmp_path / "data/research/strategies"
    for path in (daily_root, spot_root, valuation_root, reports_root):
        path.mkdir(parents=True, exist_ok=True)

    dates = pd.bdate_range(end="2025-01-10", periods=300)
    close = pd.Series(range(300), dtype=float) / 100 + 10
    daily = pd.DataFrame(
        {
            "date": dates,
            "symbol": "000001",
            "open": close - 0.05,
            "high": close + 0.10,
            "low": close - 0.10,
            "close": close,
            "volume": 100_000,
            "amount": 120_000_000,
            "change_pct": 0.2,
            "turnover_rate": 1.0,
        }
    )
    daily.to_parquet(daily_root / "000001_20060801_20260801.parquet", index=False)
    pd.DataFrame({"symbol": ["000001"], "name": ["平安银行"]}).to_parquet(
        spot_root / "2025-01-10_main_board.parquet", index=False
    )
    pd.DataFrame({"date": dates, "pe_ttm": 8.0}).to_parquet(
        valuation_root / "000001.parquet", index=False
    )

    strategy_root = reports_root / "close_breakout_confirmation"
    strategy_root.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "symbol": "000001",
                "name": "平安银行",
                "signal_date": "2025-01-10",
                "entry_close": 12.99,
                "day_return_pct": 4.0,
                "prior_20d_close_high": 12.8,
                "volume_ratio_vs_prior_5d": 2.0,
                "close_to_high_pct": 0.5,
                "upper_shadow_share_pct": 10.0,
                "range_10d_pct": 8.0,
                "return_20d_pct": 10.0,
                "ma20": 12.7,
                "ma20_slope_pct": 0.2,
                "net_return_1d_pct": -1.0,
                "net_return_3d_pct": 1.0,
                "net_return_5d_pct": 3.0,
                "net_return_10d_pct": 5.0,
                "exit_10d_date": "2025-01-24",
                "exit_10d_close": 13.65,
            }
        ]
    ).to_csv(strategy_root / "events.csv", index=False)

    configured = Settings(
        project_root=tmp_path,
        daily_root=daily_root,
        spot_root=spot_root,
        valuation_root=valuation_root,
        reports_root=reports_root,
        frontend_dist=tmp_path / "frontend/dist",
        journal_db=tmp_path / "data/runtime/trades.sqlite3",
        research_db=tmp_path / "data/runtime/research.sqlite3",
    )
    with TestClient(create_app(configured)) as test_client:
        yield test_client


def test_backtest_accepts_camel_case_and_persists_version(client: TestClient) -> None:
    response = client.post(
        "/api/backtests",
        json={
            "strategyId": "close_breakout_confirmation",
            "startDate": "2025-01-01",
            "endDate": "2025-01-31",
            "parameters": {"horizon": 10},
            "pageSize": 10,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["samples"] == 1
    assert payload["summary"]["winRatePct"] == 100
    assert payload["signals"]["items"][0]["symbol"] == "000001"
    saved = client.get(f"/api/backtests/{payload['runId']}")
    assert saved.status_code == 200
    assert saved.json()["strategyId"] == "close_breakout_confirmation"


def test_training_blocks_identity_and_future_until_decision(client: TestClient) -> None:
    created = client.post(
        "/api/training/sessions",
        json={
            "strategyId": "close_breakout_confirmation",
            "mode": "chronological",
            "seed": 9,
        },
    )
    assert created.status_code == 200
    session_id = created.json()["sessionId"]
    sample_response = client.get(f"/api/training/sessions/{session_id}/sample")
    assert sample_response.status_code == 200
    sample = sample_response.json()["sample"]
    assert sample["symbol"] is None
    assert sample["name"] is None
    assert all(bar["date"] <= sample["signalDate"] for bar in sample["bars"])
    assert "outcomeReturnPct" not in sample

    forbidden = client.get(
        f"/api/training/sessions/{session_id}/sample",
        params={"revealIdentity": True},
    )
    assert forbidden.status_code == 409
    assert client.get(f"/api/training/sessions/{session_id}/outcome").status_code == 409

    decision = client.post(
        f"/api/training/sessions/{session_id}/decisions",
        json={
            "sampleId": sample["sampleId"],
            "decision": "skip",
            "confidence": 4,
            "reasons": ["估值不合适"],
            "riskNote": "存在风险",
            "positionPct": 10,
        },
    )
    assert decision.status_code == 200
    outcome = client.get(f"/api/training/sessions/{session_id}/outcome").json()
    assert outcome["symbol"] == "000001"
    assert outcome["classification"] == "skippedUp"
    revealed = client.get(
        f"/api/training/sessions/{session_id}/sample",
        params={"revealIdentity": True},
    ).json()
    assert revealed["sample"]["name"] == "平安银行"


def test_session_resume_and_review_are_isolated_by_strategy(client: TestClient) -> None:
    created = client.post(
        "/api/training/sessions",
        json={"strategyId": "close_breakout_confirmation", "seed": 12},
    ).json()
    recent = client.get(
        "/api/training/sessions/recent",
        params={"strategyId": "close_breakout_confirmation"},
    ).json()["session"]
    assert recent["sessionId"] == created["sessionId"]
    other = client.get(
        "/api/training/sessions/recent",
        params={"strategyId": "low_pe_kdj"},
    ).json()["session"]
    assert other is None

    review = client.get("/api/review/summary")
    assert review.status_code == 200
    assert "account" in review.json()
    assert "positions" in review.json()
    strategy_ids = {item["strategyId"] for item in review.json()["training"]["strategies"]}
    assert "close_breakout_confirmation" in strategy_ids
    assert "low_pe_kdj" in strategy_ids


def test_replay_and_trade_compatibility_accept_camel_case(client: TestClient) -> None:
    replay = client.get("/api/replay", params={"symbol": "000001", "date": "2025-01-10"})
    assert replay.status_code == 200
    trade = client.post(
        "/api/trades",
        json={
            "symbol": "000001",
            "tradeDate": "2025-01-10",
            "side": "buy",
            "quantity": 100,
            "strategyTag": "API兼容",
        },
    )
    assert trade.status_code == 200
    state = client.get("/api/replay", params={"symbol": "000001", "date": "2025-01-10"}).json()
    assert state["positions"][0]["quantity"] == 100


def test_data_status_parses_last_daily_filename_date_and_keeps_audit_counts(
    client: TestClient,
) -> None:
    assert DataService._date_from_name("000001_20060801_20260801.parquet") == "2026-08-01"
    status = client.get("/api/data/status")
    assert status.status_code == 200
    payload = status.json()
    assert payload["datasets"]["daily"]["latestDate"] == "2026-08-01"
    assert payload["journal"]["totalTrades"] >= payload["journal"]["trades"]
