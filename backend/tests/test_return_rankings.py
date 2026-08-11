from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _daily_frame(symbol: str, dates: pd.DatetimeIndex, closes: list[float]) -> pd.DataFrame:
    close = pd.Series(closes, dtype=float)
    return pd.DataFrame(
        {
            "date": dates,
            "symbol": symbol,
            "open": close,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": 100_000,
            "amount": close * 100_000,
            "change_pct": close.pct_change().fillna(0) * 100,
            "turnover_rate": 1.0,
        }
    )


@pytest.fixture
def ranking_client(tmp_path: Path) -> tuple[TestClient, Path, pd.DatetimeIndex]:
    daily_root = tmp_path / "data/cache/akshare/daily/qfq"
    spot_root = tmp_path / "data/raw/spot"
    valuation_root = tmp_path / "data/cache/eastmoney/valuation"
    reports_root = tmp_path / "data/research/strategies"
    for path in (daily_root, spot_root, valuation_root, reports_root):
        path.mkdir(parents=True, exist_ok=True)

    dates = pd.bdate_range("2026-07-31", periods=6)
    frames = {
        "000001": _daily_frame("000001", dates, [10, 12, 11, 15, 14, 100]),
        "000002": _daily_frame("000002", dates, [10, 9, 8, 7, 6, 1]),
        "000003": _daily_frame("000003", dates, [10, 10, 10, 10, 10, 100]),
        "000004": _daily_frame("000004", dates, [8, 8, 8, 8, 8, 80]),
    }
    for symbol, frame in frames.items():
        frame.to_parquet(daily_root / f"{symbol}_20260731_20260807.parquet", index=False)
    names = pd.DataFrame(
        {
            "symbol": list(frames),
            "name": ["上涨样本", "下跌样本", "*ST样本", "退市样本"],
        }
    )
    names.to_parquet(spot_root / "2026-08-07.parquet", index=False)
    names.iloc[:2].to_parquet(spot_root / "2026-08-07_main_board.parquet", index=False)

    settings = Settings(
        project_root=tmp_path,
        daily_root=daily_root,
        spot_root=spot_root,
        valuation_root=valuation_root,
        reports_root=reports_root,
        frontend_dist=tmp_path / "frontend/dist",
        journal_db=tmp_path / "data/runtime/trades.sqlite3",
        research_db=tmp_path / "data/runtime/research.sqlite3",
    )
    with TestClient(create_app(settings)) as client:
        # Keep this historical fixture independent of the wall clock. The collector status is
        # deliberately evaluated against "today", so an August 7 snapshot would otherwise turn
        # stale as soon as the real calendar moves past the fixture dates.
        collector = client.app.state.services.data.daily_collector
        collector._target_date = lambda _now: dates[-1].date()  # type: ignore[method-assign]
        yield client, daily_root, dates


def test_rolling_return_rank_uses_one_shared_interval_without_future_data(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex],
) -> None:
    client, _, dates = ranking_client
    response = client.get(
        "/api/rankings/returns",
        params={
            "mode": "rolling",
            "direction": "gainers",
            "startDate": dates[2].date().isoformat(),
            "endDate": dates[4].date().isoformat(),
            "window": 2,
            "limit": 20,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"] == "rolling"
    assert payload["direction"] == "gainers"
    assert payload["startDate"] == dates[2].date().isoformat()
    assert payload["endDate"] == dates[4].date().isoformat()
    assert payload["effectiveStartDate"] == dates[2].date().isoformat()
    assert payload["effectiveEndDate"] == dates[4].date().isoformat()
    assert payload["window"] == 2
    assert payload["limit"] == 20
    assert [item["symbol"] for item in payload["items"]] == ["000001", "000002"]
    winner = payload["items"][0]
    assert winner["rank"] == 1
    assert winner["startDate"] == dates[2].date().isoformat()
    assert winner["endDate"] == dates[4].date().isoformat()
    assert winner["returnPct"] == pytest.approx(27.2727)
    assert winner["tradingDays"] == 2
    assert payload["coverage"]["totalSecurities"] == 2
    assert payload["coverage"]["activeUniverseSecurities"] == 2
    assert payload["coverage"]["excludedSecurities"] == 0
    assert payload["coverage"]["evaluatedSecurities"] == 2
    assert payload["coverage"]["suspendedAtEndSecurities"] == 0
    assert payload["coverage"]["candidateSegments"] == 2
    assert payload["coverage"]["marketSessionCount"] == 3
    assert {
        (item["startDate"], item["endDate"]) for item in payload["items"]
    } == {(dates[2].date().isoformat(), dates[4].date().isoformat())}

    losers = client.get(
        "/api/rankings/returns",
        params={
            "mode": "rolling",
            "direction": "losers",
            "startDate": dates[2].date().isoformat(),
            "endDate": dates[4].date().isoformat(),
            "window": 2,
        },
    ).json()
    assert losers["items"][0]["symbol"] == "000002"
    assert losers["items"][0]["returnPct"] == -25
    # The move on dates[5] is outside endDate and therefore cannot affect the result.
    assert losers["items"][0]["endDate"] == dates[4].date().isoformat()

    # startDate remains accepted for older clients but cannot change a recent-N-day result.
    ignored_start = client.get(
        "/api/rankings/returns",
        params={
            "mode": "rolling",
            "direction": "gainers",
            "startDate": dates[5].date().isoformat(),
            "endDate": dates[4].date().isoformat(),
            "window": 2,
        },
    ).json()
    assert ignored_start["items"] == payload["items"]
    assert ignored_start["effectiveStartDate"] == payload["effectiveStartDate"]
    assert ignored_start["effectiveEndDate"] == payload["effectiveEndDate"]


def test_rolling_rank_resolves_weekend_end_to_latest_market_session(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex],
) -> None:
    client, _, dates = ranking_client
    sunday = pd.Timestamp("2026-08-09")
    payload = client.get(
        "/api/rankings/returns",
        params={
            "mode": "rolling",
            "direction": "gainers",
            "startDate": dates[0].date().isoformat(),
            "endDate": sunday.date().isoformat(),
            "window": 5,
        },
    ).json()

    assert payload["endDate"] == sunday.date().isoformat()
    assert payload["effectiveStartDate"] == dates[0].date().isoformat()
    assert payload["effectiveEndDate"] == dates[5].date().isoformat()
    assert {(item["startDate"], item["endDate"]) for item in payload["items"]} == {
        (dates[0].date().isoformat(), dates[5].date().isoformat())
    }
    assert payload["items"][0]["symbol"] == "000001"
    assert payload["items"][0]["returnPct"] == pytest.approx(900)
    assert payload["coverage"]["marketSessionCount"] == 6


def test_range_rank_uses_first_and_last_tradable_close(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex],
) -> None:
    client, _, dates = ranking_client
    response = client.get(
        "/api/rankings/returns",
        params={
            "mode": "range",
            "direction": "gainers",
            "startDate": dates[1].date().isoformat(),
            "endDate": dates[3].date().isoformat(),
            "limit": 1,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["window"] is None
    assert payload["effectiveStartDate"] == dates[1].date().isoformat()
    assert payload["effectiveEndDate"] == dates[3].date().isoformat()
    assert payload["coverage"]["returnedItems"] == 1
    assert payload["items"] == [
        {
            "rank": 1,
            "symbol": "000001",
            "name": "上涨样本",
            "startDate": dates[1].date().isoformat(),
            "endDate": dates[3].date().isoformat(),
            "startClose": 12.0,
            "endClose": 15.0,
            "returnPct": 25.0,
            "tradingDays": 2,
            "amplitudePct": pytest.approx(47.619),
            "highReturnPct": pytest.approx(29.1667),
            "lowReturnPct": pytest.approx(-12.5),
        }
    ]


def test_rolling_rank_uses_market_sessions_and_flat_bars_during_suspension(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex],
) -> None:
    client, daily_root, dates = ranking_client
    suspended = _daily_frame("000002", dates[[0, 4, 5]], [10, 12, 13])
    suspended.to_parquet(
        daily_root / "000002_20260731_20260807.parquet",
        index=False,
    )

    payload = client.get(
        "/api/rankings/returns",
        params={
            "mode": "rolling",
            "direction": "losers",
            "startDate": dates[2].date().isoformat(),
            "endDate": dates[4].date().isoformat(),
            "window": 2,
        },
    ).json()
    item = payload["items"][0]
    assert item["symbol"] == "000002"
    assert item["startDate"] == dates[2].date().isoformat()
    assert item["endDate"] == dates[4].date().isoformat()
    assert item["tradingDays"] == 2
    assert item["startClose"] == 10
    assert item["endClose"] == 12
    assert item["returnPct"] == 20
    assert payload["coverage"]["suspendedAtEndSecurities"] == 0


def test_rolling_rank_excludes_security_without_real_bar_on_end_session(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex],
) -> None:
    client, daily_root, dates = ranking_client
    _daily_frame("000002", dates[[0, 5]], [10, 12]).to_parquet(
        daily_root / "000002_20260731_20260807.parquet",
        index=False,
    )

    response = client.get(
        "/api/rankings/returns",
        params={
            "mode": "rolling",
            "direction": "losers",
            "startDate": dates[2].date().isoformat(),
            "endDate": dates[4].date().isoformat(),
            "window": 2,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert {item["symbol"] for item in payload["items"]} == {"000001"}
    assert payload["coverage"]["suspendedAtEndSecurities"] == 1
    assert payload["coverage"]["insufficientDataSecurities"] == 0


def test_ranking_cache_invalidates_when_daily_partition_changes(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex],
) -> None:
    client, daily_root, dates = ranking_client
    params = {
        "mode": "range",
        "direction": "gainers",
        "startDate": dates[0].date().isoformat(),
        "endDate": dates[4].date().isoformat(),
    }
    initial = client.get("/api/rankings/returns", params=params).json()
    assert initial["items"][0]["symbol"] == "000001"

    path = daily_root / "000001_20260731_20260807.parquet"
    changed = pd.read_parquet(path)
    changed.loc[4, ["open", "high", "low", "close"]] = [5.0, 5.5, 4.5, 5.0]
    changed.to_parquet(path, index=False)
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    refreshed = client.get("/api/rankings/returns", params=params).json()
    assert refreshed["items"][0]["symbol"] == "000002"
    assert refreshed["items"][0]["returnPct"] == -40


def test_ranking_response_exposes_daily_snapshot_coverage(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex],
) -> None:
    client, _, dates = ranking_client
    collector = client.app.state.services.data.daily_collector
    original_rank = client.app.state.services.rankings.rank

    def assert_guarded_rank(**kwargs):
        acquired = collector._run_lock.acquire(blocking=False)
        if acquired:
            collector._run_lock.release()
        assert not acquired, "ranking calculation must remain inside the collector snapshot guard"
        return original_rank(**kwargs)

    client.app.state.services.rankings.rank = assert_guarded_rank
    response = client.get(
        "/api/rankings/returns",
        params={
            "mode": "rolling",
            "startDate": dates[0].date().isoformat(),
            "endDate": dates[-1].date().isoformat(),
            "window": 5,
        },
    )

    assert response.status_code == 200
    assert response.json()["coverage"]["daily"] == {
        "coverageDate": "2026-08-07",
        "universeDate": "2026-08-07",
        "coveragePct": 100.0,
        "complete": True,
        "stale": False,
        "message": "全市场日线已共同覆盖至 2026-08-07",
    }


def test_ranking_rejects_request_beyond_daily_coverage_without_clamping(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, dates = ranking_client
    collector = client.app.state.services.data.daily_collector
    snapshot = collector.status()
    snapshot.update(universeDate="2026-08-10")
    monkeypatch.setattr(collector, "status", lambda: snapshot)
    response = client.get(
        "/api/rankings/returns",
        params={
            "mode": "rolling",
            "startDate": dates[0].date().isoformat(),
            "endDate": "2026-08-10",
            "window": 5,
        },
    )

    assert response.status_code == 409
    assert "请求需要 2026-08-10 日线" in response.json()["detail"]
    assert "2026-08-07" in response.json()["detail"]


def test_ranking_rejects_stale_universe_even_when_daily_coverage_is_newer(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, dates = ranking_client
    collector = client.app.state.services.data.daily_collector
    snapshot = collector.status()
    snapshot.update(
        coverageDate="2026-08-10",
        universeDate="2026-08-07",
        coveragePct=100.0,
        complete=False,
        stale=True,
    )
    monkeypatch.setattr(collector, "status", lambda: snapshot)

    response = client.get(
        "/api/rankings/returns",
        params={
            "mode": "range",
            "startDate": dates[0].date().isoformat(),
            "endDate": "2026-08-10",
        },
    )

    assert response.status_code == 409
    assert "请求需要 2026-08-10 股票池" in response.json()["detail"]


def test_ranking_rejects_immediately_while_daily_collection_is_running(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex],
) -> None:
    client, _, dates = ranking_client
    collector = client.app.state.services.data.daily_collector
    assert collector._run_lock.acquire(blocking=False)
    try:
        response = client.get(
            "/api/rankings/returns",
            params={
                "mode": "range",
                "startDate": dates[0].date().isoformat(),
                "endDate": dates[-1].date().isoformat(),
            },
        )
    finally:
        collector._run_lock.release()

    assert response.status_code == 409
    assert response.json()["detail"] == "日线正在更新，暂时不能生成排名"


def test_return_rank_validates_date_order_and_query_bounds(
    ranking_client: tuple[TestClient, Path, pd.DatetimeIndex],
) -> None:
    client, _, dates = ranking_client
    reversed_dates = client.get(
        "/api/rankings/returns",
        params={
            "mode": "range",
            "startDate": dates[3].date().isoformat(),
            "endDate": dates[1].date().isoformat(),
        },
    )
    assert reversed_dates.status_code == 422
    assert reversed_dates.json()["detail"] == "开始日期不能晚于结束日期"
    rolling_ignores_start = client.get(
        "/api/rankings/returns",
        params={
            "mode": "rolling",
            "startDate": dates[3].date().isoformat(),
            "endDate": dates[1].date().isoformat(),
            "window": 1,
        },
    )
    assert rolling_ignores_start.status_code == 200
    assert rolling_ignores_start.json()["effectiveEndDate"] == dates[1].date().isoformat()
    assert (
        client.get(
            "/api/rankings/returns",
            params={
                "startDate": dates[0].date().isoformat(),
                "endDate": dates[-1].date().isoformat(),
                "window": 251,
            },
        ).status_code
        == 422
    )
