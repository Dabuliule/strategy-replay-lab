from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from app.api.schemas import DataRefreshRequest
from app.core.config import Settings
from app.data.daily_collector import (
    CHINA_TIMEZONE,
    DAILY_STORAGE_COLUMNS,
    EASTMONEY_COOLDOWN_SECONDS,
    DailyCollector,
    DailySymbolResult,
)
from app.market.repository import LocalMarketData


def _settings(tmp_path: Path) -> Settings:
    daily_root = tmp_path / "daily"
    spot_root = tmp_path / "spot"
    daily_root.mkdir(parents=True)
    spot_root.mkdir(parents=True)
    return Settings(
        project_root=tmp_path,
        daily_root=daily_root,
        spot_root=spot_root,
        valuation_root=tmp_path / "valuation",
        reports_root=tmp_path / "reports",
        frontend_dist=tmp_path / "frontend",
        journal_db=tmp_path / "journal.sqlite3",
        research_db=tmp_path / "research.sqlite3",
        daily_sync_enabled=False,
        daily_sync_workers=1,
        daily_sync_request_interval=0,
    )


def _daily(symbol: str, dates: list[str], closes: list[float]) -> pd.DataFrame:
    close = pd.Series(closes, dtype=float)
    return pd.DataFrame(
        {
            "date": dates,
            "symbol": symbol,
            "open": close - 0.1,
            "close": close,
            "high": close + 0.2,
            "low": close - 0.2,
            "volume": 1000,
            "amount": close * 100_000,
            "amplitude": 2.0,
            "change_pct": 1.0,
            "change": 0.1,
            "turnover_rate": 0.5,
        }
    )


def _write_spot(settings: Settings, symbols: list[str], names: list[str]) -> None:
    pd.DataFrame({"symbol": symbols, "name": names}).to_parquet(
        settings.spot_root / "2026-08-07.parquet", index=False
    )


def test_local_market_data_merges_all_partitions_and_refreshes_changed_files(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    _write_spot(settings, ["000001"], ["平安银行"])
    history = settings.daily_root / "000001_20000101_20991231.parquet"
    update = settings.daily_root / "000001_live_qfq.parquet"
    _daily("000001", ["2026-08-05", "2026-08-06"], [10, 11]).to_parquet(
        history, index=False
    )
    _daily("000001", ["2026-08-06", "2026-08-07"], [12, 13]).to_parquet(
        update, index=False
    )
    history_stat = history.stat()
    os.utime(update, ns=(history_stat.st_mtime_ns + 10_000, history_stat.st_mtime_ns + 10_000))

    market = LocalMarketData(settings.daily_root, settings.spot_root)
    first = market.load_daily("000001")
    assert first["date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2026-08-05",
        "2026-08-06",
        "2026-08-07",
    ]
    assert first["close"].tolist() == [10, 12, 13]
    initial_revision = market.revision_for(["000001"])

    # Replacing the live partition must invalidate both the catalog revision and frame cache.
    _daily("000001", ["2026-08-06", "2026-08-07"], [12, 15]).to_parquet(
        update, index=False
    )
    refreshed = market.load_daily("000001")
    assert refreshed.iloc[-1]["close"] == 15
    assert market.revision_for(["000001"]) != initial_revision


def test_daily_status_uses_real_dates_and_current_eligible_universe(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_spot(
        settings,
        ["000001", "600000", "600001"],
        ["平安银行", "浦发银行", "ST示例"],
    )
    # Misleading future dates in filenames must not affect the result.
    _daily("000001", ["2026-08-07"], [10]).to_parquet(
        settings.daily_root / "000001_20000101_20991231.parquet", index=False
    )
    _daily("600000", ["2026-08-06"], [9]).to_parquet(
        settings.daily_root / "600000_20000101_20991231.parquet", index=False
    )
    _daily("600001", ["2020-01-01"], [8]).to_parquet(
        settings.daily_root / "600001_20000101_20991231.parquet", index=False
    )

    collector = DailyCollector(settings)
    status = collector.status(
        now=datetime(2026, 8, 9, 12, 0, tzinfo=CHINA_TIMEZONE)
    )
    assert status["latestDate"] == "2026-08-07"
    assert status["expectedLatestDate"] == "2026-08-07"
    assert status["coverageDate"] == "2026-08-06"
    assert status["coveredSecurities"] == 1
    assert status["totalSecurities"] == 2
    assert status["coveragePct"] == 50.0
    assert status["stale"] is True
    assert status["complete"] is False


def test_stale_universe_caps_safe_coverage_and_prevents_complete(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    pd.DataFrame(
        {"symbol": ["000001", "600000"], "name": ["平安银行", "浦发银行"]}
    ).to_parquet(settings.spot_root / "2026-08-04.parquet", index=False)
    for symbol in ("000001", "600000"):
        _daily(symbol, ["2026-08-07"], [10]).to_parquet(
            settings.daily_root / f"{symbol}_history.parquet", index=False
        )
    collector = DailyCollector(settings)
    status = collector.status(
        now=datetime(2026, 8, 9, 12, 0, tzinfo=CHINA_TIMEZONE)
    )
    assert status["universeDate"] == "2026-08-04"
    assert status["universeStale"] is True
    assert status["coverageDate"] == "2026-08-04"
    assert status["complete"] is False
    assert collector.active_symbols() == ["000001", "600000"]


def test_successfully_checked_suspended_symbol_counts_as_covered(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_spot(settings, ["000001", "600000"], ["平安银行", "浦发银行"])
    _daily("000001", ["2026-08-06"], [10]).to_parquet(
        settings.daily_root / "000001_live_qfq.parquet", index=False
    )
    _daily("600000", ["2026-08-06"], [9]).to_parquet(
        settings.daily_root / "600000_live_qfq.parquet", index=False
    )
    collector = DailyCollector(settings)
    collector._target_date = lambda now: pd.Timestamp("2026-08-07").date()  # type: ignore[method-assign]
    collector._refresh_trade_calendar = lambda: None  # type: ignore[method-assign]
    collector._refresh_active_universe = lambda target: None  # type: ignore[method-assign]
    collector._collect_symbol = lambda symbol, target_date: DailySymbolResult(  # type: ignore[method-assign]
        rows_added=0,
        response_rows=20,
        response_latest_date=pd.Timestamp("2026-08-06").date(),
        verified=True,
        outcome="no_new_bar",
    )

    status = collector.run_once(force=True)
    assert status["latestDate"] == "2026-08-06"
    assert status["coverageDate"] == "2026-08-07"
    assert status["coveredSecurities"] == 2
    assert status["verifiedSecurities"] == 2
    assert status["emptySymbols"] == 2
    assert status["failedSymbols"] == 0
    assert status["complete"] is True


def test_failed_symbol_does_not_advance_verified_coverage(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_spot(settings, ["000001", "600000"], ["平安银行", "浦发银行"])
    _daily("000001", ["2026-08-06"], [10]).to_parquet(
        settings.daily_root / "000001_live_qfq.parquet", index=False
    )
    _daily("600000", ["2026-08-06"], [9]).to_parquet(
        settings.daily_root / "600000_live_qfq.parquet", index=False
    )
    collector = DailyCollector(settings)
    collector._target_date = lambda now: pd.Timestamp("2026-08-07").date()  # type: ignore[method-assign]
    collector._refresh_trade_calendar = lambda: None  # type: ignore[method-assign]
    collector._refresh_active_universe = lambda target: None  # type: ignore[method-assign]

    def collect(symbol: str, target_date) -> DailySymbolResult:
        if symbol == "600000":
            raise ConnectionError("provider unavailable")
        return DailySymbolResult(
            rows_added=0,
            response_rows=20,
            response_latest_date=pd.Timestamp("2026-08-06").date(),
            verified=True,
            outcome="no_new_bar",
        )

    collector._collect_symbol = collect  # type: ignore[method-assign]
    status = collector.run_once(force=True)
    assert status["coveredSecurities"] == 1
    assert status["verifiedSecurities"] == 1
    assert status["failedSymbols"] == 1
    assert status["complete"] is False
    assert status["stale"] is True
    assert status["failureSamples"][0]["symbol"] == "600000"


def test_verified_watermark_is_invalid_after_partition_is_deleted(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_spot(settings, ["000001"], ["平安银行"])
    live = settings.daily_root / "000001_live_qfq.parquet"
    _daily("000001", ["2026-08-06"], [10]).to_parquet(live, index=False)
    collector = DailyCollector(settings)
    collector._target_date = lambda now: pd.Timestamp("2026-08-07").date()  # type: ignore[method-assign]
    collector._refresh_trade_calendar = lambda: None  # type: ignore[method-assign]
    collector._refresh_active_universe = lambda target: None  # type: ignore[method-assign]
    collector._collect_symbol = lambda symbol, target_date: DailySymbolResult(  # type: ignore[method-assign]
        rows_added=0,
        response_rows=20,
        response_latest_date=pd.Timestamp("2026-08-06").date(),
        verified=True,
        outcome="no_new_bar",
    )
    assert collector.run_once(force=True)["complete"] is True

    live.unlink()
    restarted = DailyCollector(settings)
    restarted._target_date = lambda now: pd.Timestamp("2026-08-07").date()  # type: ignore[method-assign]
    status = restarted.status()
    assert status["complete"] is False
    assert status["coveredSecurities"] == 0
    assert restarted._should_sync_on_start(datetime.now(CHINA_TIMEZONE)) is True


def test_completely_empty_provider_response_is_not_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    _write_spot(settings, ["000001"], ["平安银行"])
    _daily("000001", ["2026-08-06"], [10]).to_parquet(
        settings.daily_root / "000001_history.parquet", index=False
    )
    collector = DailyCollector(settings)
    collector._wait_for_request_slot = lambda: None  # type: ignore[method-assign]
    monkeypatch.setitem(
        sys.modules,
        "akshare",
        SimpleNamespace(
            stock_zh_a_hist=lambda **kwargs: pd.DataFrame(),
            stock_zh_a_daily=lambda **kwargs: pd.DataFrame(),
            stock_zh_a_hist_tx=lambda **kwargs: pd.DataFrame(),
        ),
    )

    with pytest.raises(RuntimeError, match="返回空数据"):
        collector._collect_symbol(
            "000001", pd.Timestamp("2026-08-07").date(), attempts=1
        )
    assert collector.status()["verifiedSecurities"] == 0


def test_daily_collection_falls_back_to_sina_before_retrying_primary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    _write_spot(settings, ["000001"], ["平安银行"])
    _daily("000001", ["2026-08-06"], [10]).to_parquet(
        settings.daily_root / "000001_history.parquet", index=False
    )
    calls: list[str] = []

    def eastmoney(**kwargs) -> pd.DataFrame:
        calls.append("eastmoney")
        raise ConnectionError("primary disconnected")

    def sina(**kwargs) -> pd.DataFrame:
        calls.append("sina")
        assert kwargs["symbol"] == "sz000001"
        return pd.DataFrame(
            {
                "date": ["2026-08-06", "2026-08-07"],
                "open": [9.9, 10.1],
                "close": [10.0, 10.5],
                "high": [10.2, 10.8],
                "low": [9.8, 10.1],
                "volume": [12_300, 45_600],
                "amount": [123_000, 478_800],
                "turnover": [0.0123, 0.0456],
            }
        )

    def tencent(**kwargs) -> pd.DataFrame:
        calls.append("tencent")
        raise AssertionError("Tencent must not run after Sina succeeds")

    monkeypatch.setitem(
        sys.modules,
        "akshare",
        SimpleNamespace(
            stock_zh_a_hist=eastmoney,
            stock_zh_a_daily=sina,
            stock_zh_a_hist_tx=tencent,
        ),
    )
    collector = DailyCollector(settings)
    collector._wait_for_request_slot = lambda: None  # type: ignore[method-assign]
    collector._snapshot_trade_status = {"000001": True}

    result = collector._collect_symbol(
        "000001", pd.Timestamp("2026-08-07").date(), attempts=1
    )
    saved = pd.read_parquet(settings.daily_root / "000001_live_qfq.parquet")

    assert calls == ["eastmoney", "sina"]
    assert result.source == "sina"
    assert result.verified is True
    assert result.rows_added == 1
    assert saved["volume"].tolist() == [123, 456]
    assert saved["turnover_rate"].tolist() == pytest.approx([1.23, 4.56])


def test_sina_daily_normalization_converts_units_and_derives_metrics() -> None:
    raw = pd.DataFrame(
        {
            "date": ["2026-08-06", "2026-08-07"],
            "open": [9.9, 10.1],
            "close": [10.0, 10.5],
            "high": [10.2, 10.8],
            "low": [9.8, 10.1],
            "volume": [12_300, 45_600],
            "amount": [123_000, 478_800],
            "turnover": [0.0123, 0.0456],
        }
    )

    normalized = DailyCollector._normalize(raw, "000001")

    assert normalized["volume"].tolist() == [123, 456]
    assert normalized["turnover_rate"].tolist() == pytest.approx([1.23, 4.56])
    assert pd.isna(normalized.iloc[0]["change"])
    assert normalized.iloc[1]["change"] == pytest.approx(0.5)
    assert normalized.iloc[1]["change_pct"] == pytest.approx(5.0)
    assert normalized.iloc[1]["amplitude"] == pytest.approx(7.0)


def test_eastmoney_circuit_skips_primary_and_allows_only_one_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    collector = DailyCollector(settings)
    collector._wait_for_request_slot = lambda: None  # type: ignore[method-assign]
    calls = {"eastmoney": 0, "sina": 0}
    clock = [1_000.0]
    monkeypatch.setattr(
        "app.data.daily_collector.time_module.monotonic", lambda: clock[0]
    )

    def eastmoney(**kwargs) -> pd.DataFrame:
        calls["eastmoney"] += 1
        raise ConnectionError("primary disconnected")

    def sina(**kwargs) -> pd.DataFrame:
        calls["sina"] += 1
        return pd.DataFrame(
            {
                "date": ["2026-08-07"],
                "open": [10],
                "close": [10],
                "high": [10.1],
                "low": [9.9],
                "volume": [10_000],
                "amount": [100_000],
                "turnover": [0.01],
            }
        )

    provider = SimpleNamespace(
        stock_zh_a_hist=eastmoney,
        stock_zh_a_daily=sina,
        stock_zh_a_hist_tx=lambda **kwargs: pytest.fail("Tencent should not run"),
    )
    target = pd.Timestamp("2026-08-07").date()
    start = pd.Timestamp("2026-08-01").date()

    for _ in range(6):
        normalized, source = collector._fetch_from_free_sources(
            provider, symbol="000001", start_date=start, target_date=target
        )
        assert not normalized.empty
        assert source == "sina"

    assert calls == {"eastmoney": 5, "sina": 6}
    clock[0] += EASTMONEY_COOLDOWN_SECONDS + 1
    assert collector._should_try_eastmoney() is True
    assert collector._should_try_eastmoney() is False
    collector._record_eastmoney_failure()
    assert collector._should_try_eastmoney() is False


def test_daily_normalization_keeps_hands_and_adjusts_old_qfq_boundary() -> None:
    raw = pd.DataFrame(
        {
            "日期": ["2026-08-06", "2026-08-07"],
            "股票代码": ["000001", "000001"],
            "开盘": [55, 60],
            "收盘": [55, 60],
            "最高": [56, 61],
            "最低": [54, 59],
            "成交量": [12, 8],
            "成交额": [66_000, 48_000],
            "振幅": [2, 2],
            "涨跌幅": [1, 1],
            "涨跌额": [1, 1],
            "换手率": [0.5, 0.5],
        }
    )
    incoming = DailyCollector._normalize(raw, "000001")
    assert incoming["volume"].tolist() == [12, 8]
    assert incoming.columns.tolist() == DAILY_STORAGE_COLUMNS

    existing = _daily(
        "000001",
        ["2026-08-05", "2026-08-06", "2026-08-07"],
        [100, 110, 120],
    )
    merged = DailyCollector._merge_for_storage(
        existing,
        pd.DataFrame(columns=DAILY_STORAGE_COLUMNS),
        incoming,
    )
    assert merged["date"].tolist() == ["2026-08-05", "2026-08-06", "2026-08-07"]
    assert merged["close"].tolist() == pytest.approx([50, 55, 60])


def test_daily_schedule_and_refresh_contract() -> None:
    before_close = datetime(2026, 8, 10, 14, 0, tzinfo=CHINA_TIMEZONE)
    after_close = datetime(2026, 8, 10, 16, 0, tzinfo=CHINA_TIMEZONE)
    friday_after_close = datetime(2026, 8, 7, 16, 0, tzinfo=CHINA_TIMEZONE)
    assert DailyCollector._expected_latest_date(before_close).isoformat() == "2026-08-07"
    assert DailyCollector._expected_latest_date(after_close).isoformat() == "2026-08-10"
    assert DailyCollector._next_close_run(friday_after_close).isoformat().startswith(
        "2026-08-10T15:30:00"
    )
    assert DataRefreshRequest(dataset="daily").dataset == "daily"


def test_daily_progress_state_detaches_mutable_values(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    collector = DailyCollector(settings)
    provider_counts = {"sina": 1}

    collector._set_state(processedSymbols=1, providerCounts=provider_counts)
    provider_counts["sina"] = 2

    assert collector._state["processedSymbols"] == 1
    assert collector._state["providerCounts"] == {"sina": 1}


def test_cached_trade_calendar_skips_weekday_market_holiday(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_spot(settings, ["000001"], ["平安银行"])
    _daily("000001", ["2026-08-07"], [10]).to_parquet(
        settings.daily_root / "000001_history.parquet", index=False
    )
    collector = DailyCollector(settings)
    collector._trade_dates = {
        pd.Timestamp("2026-08-07").date(),
        pd.Timestamp("2026-08-11").date(),
    }
    collector._trade_calendar_updated_date = pd.Timestamp("2026-08-10").date()
    monday_holiday = datetime(2026, 8, 10, 16, 0, tzinfo=CHINA_TIMEZONE)
    assert collector._target_date(monday_holiday).isoformat() == "2026-08-07"


def test_session_resolution_does_not_use_stale_daily_bars(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_spot(settings, ["000001"], ["平安银行"])
    _daily("000001", ["2026-07-31"], [10]).to_parquet(
        settings.daily_root / "000001_history.parquet", index=False
    )
    collector = DailyCollector(settings)
    assert collector.resolve_session_on_or_before(
        pd.Timestamp("2026-08-09").date()
    ).isoformat() == "2026-08-07"


def test_ranking_snapshot_guard_rejects_concurrent_collection(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_spot(settings, ["000001"], ["平安银行"])
    _daily("000001", ["2026-08-07"], [10]).to_parquet(
        settings.daily_root / "000001_history.parquet", index=False
    )
    collector = DailyCollector(settings)
    with collector.ranking_snapshot_guard():
        with pytest.raises(RuntimeError, match="已在运行"):
            collector.run_once(force=True)
