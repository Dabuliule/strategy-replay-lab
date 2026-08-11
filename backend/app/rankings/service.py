from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable, Mapping
from copy import deepcopy
from datetime import date
from threading import Lock
from typing import Any, Literal

import numpy as np
import pandas as pd

from app.market.repository import LocalMarketData, Security

RankingMode = Literal["rolling", "range"]
RankingDirection = Literal["gainers", "losers"]
CALENDAR_REFERENCE_SYMBOLS = ("000001", "600000", "000002", "600519", "601398")
DAILY_COVERAGE_FIELDS = (
    "coverageDate",
    "universeDate",
    "coveragePct",
    "complete",
    "stale",
    "message",
)


class RankingDataUnavailableError(RuntimeError):
    """The requested ranking cannot be produced from one complete daily snapshot."""


class ReturnRankingService:
    """Rank adjusted-close returns over one shared market-session interval."""

    def __init__(self, market: LocalMarketData, *, cache_size: int = 12) -> None:
        self.market = market
        self.cache_size = cache_size
        self._cache: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()
        self._cache_lock = Lock()

    def rank(
        self,
        *,
        mode: RankingMode,
        direction: RankingDirection,
        start_date: date,
        end_date: date,
        required_end_date: date,
        window: int,
        limit: int,
        active_symbols: Iterable[str],
        daily_status: Mapping[str, Any],
    ) -> dict[str, Any]:
        if mode == "range" and start_date > end_date:
            raise ValueError("开始日期不能晚于结束日期")
        active = tuple(sorted({str(symbol).zfill(6) for symbol in active_symbols}))
        self._validate_daily_snapshot(
            daily_status,
            required_end_date=required_end_date,
            active_symbols=active,
        )

        # Daily collection can replace or add files while the API process remains alive.
        self.market.refresh_catalog()
        active_set = set(active)
        securities = [
            security
            for security in self.market.securities()
            if security.symbol in active_set and not self._excluded_name(security.name)
        ]
        symbols = [security.symbol for security in securities]
        daily_revision = self.market.revision_for(symbols)
        name_revision = hash(tuple((item.symbol, item.name) for item in securities))
        universe_revision = hash(active)
        effective_window = window if mode == "rolling" else None
        cache_key = (
            mode,
            direction,
            start_date.isoformat() if mode == "range" else None,
            end_date.isoformat(),
            required_end_date.isoformat(),
            effective_window,
            daily_revision,
            name_revision,
            universe_revision,
        )
        with self._cache_lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                return self._response(
                    cached,
                    mode=mode,
                    direction=direction,
                    start_date=start_date,
                    end_date=end_date,
                    window=effective_window,
                    limit=limit,
                    daily_status=daily_status,
                )

        computed = self._compute(
            securities=securities,
            mode=mode,
            direction=direction,
            start_date=pd.Timestamp(start_date),
            end_date=pd.Timestamp(end_date),
            required_end_date=pd.Timestamp(required_end_date),
            window=window,
            active_universe_size=len(active),
        )
        with self._cache_lock:
            self._cache[cache_key] = deepcopy(computed)
            self._cache.move_to_end(cache_key)
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        return self._response(
            computed,
            mode=mode,
            direction=direction,
            start_date=start_date,
            end_date=end_date,
            window=effective_window,
            limit=limit,
            daily_status=daily_status,
        )

    def _compute(
        self,
        *,
        securities: list[Security],
        mode: RankingMode,
        direction: RankingDirection,
        start_date: pd.Timestamp,
        end_date: pd.Timestamp,
        required_end_date: pd.Timestamp,
        window: int,
        active_universe_size: int,
    ) -> dict[str, Any]:
        eligible = securities
        items: list[dict[str, Any]] = []
        candidate_segments = 0
        failed_securities = 0
        suspended_at_end_securities = 0
        earliest_date: pd.Timestamp | None = None
        latest_date: pd.Timestamp | None = None
        effective_start_date: pd.Timestamp | None = None
        effective_end_date: pd.Timestamp | None = None
        ranking_calendar = pd.DatetimeIndex([])
        if mode == "rolling":
            full_calendar = self._market_calendar(securities)
            matches = np.flatnonzero(full_calendar == required_end_date)
            if not len(matches):
                raise RankingDataUnavailableError(
                    f"本地日线交易日历缺少请求结束日 {required_end_date.date().isoformat()}，"
                    "已拒绝退回更早行情，请先刷新日线"
                )
            end_position = int(matches[-1])
            if end_position >= window:
                start_position = end_position - window
                ranking_calendar = full_calendar[start_position : end_position + 1]
                effective_start_date = pd.Timestamp(ranking_calendar[0])
                effective_end_date = pd.Timestamp(ranking_calendar[-1])

        for security in eligible:
            try:
                frame = self.market.load_daily(security.symbol)
            except Exception:  # One damaged local partition must not hide the entire ranking.
                failed_securities += 1
                continue
            if mode == "rolling":
                candidate, segments, outcome = self._rolling_candidate(
                    frame,
                    security,
                    market_calendar=ranking_calendar,
                    window=window,
                )
                if outcome == "suspended_at_end":
                    suspended_at_end_securities += 1
            else:
                candidate, segments = self._range_candidate(
                    frame,
                    security,
                    start_date=start_date,
                    end_date=end_date,
                )
            candidate_segments += segments
            if candidate is None:
                continue
            items.append(candidate)
            candidate_start = pd.Timestamp(candidate["startDate"])
            candidate_end = pd.Timestamp(candidate["endDate"])
            earliest_date = (
                candidate_start if earliest_date is None else min(earliest_date, candidate_start)
            )
            latest_date = candidate_end if latest_date is None else max(latest_date, candidate_end)

        if mode == "range":
            effective_start_date = earliest_date
            effective_end_date = latest_date

        reverse = direction == "gainers"
        items.sort(
            key=lambda item: (
                float(item["returnPct"]),
                item["endDate"],
                item["symbol"],
            ),
            reverse=reverse,
        )
        for rank, item in enumerate(items, start=1):
            item["rank"] = rank

        evaluated = len(items)
        coverage = {
            "totalSecurities": len(securities),
            "activeUniverseSecurities": active_universe_size,
            "missingDailySecurities": active_universe_size - len(securities),
            "eligibleSecurities": len(eligible),
            "excludedSecurities": len(securities) - len(eligible),
            "evaluatedSecurities": evaluated,
            "insufficientDataSecurities": max(
                0,
                len(eligible)
                - evaluated
                - failed_securities
                - suspended_at_end_securities,
            ),
            "suspendedAtEndSecurities": suspended_at_end_securities,
            "failedSecurities": failed_securities,
            "candidateSegments": candidate_segments,
            "marketSessionCount": len(ranking_calendar) if mode == "rolling" else None,
            "earliestDate": earliest_date.date().isoformat() if earliest_date is not None else None,
            "latestDate": latest_date.date().isoformat() if latest_date is not None else None,
        }
        return {
            "effectiveStartDate": (
                effective_start_date.date().isoformat()
                if effective_start_date is not None
                else None
            ),
            "effectiveEndDate": (
                effective_end_date.date().isoformat() if effective_end_date is not None else None
            ),
            "coverage": coverage,
            "items": items,
        }

    @classmethod
    def _rolling_candidate(
        cls,
        frame: pd.DataFrame,
        security: Security,
        *,
        market_calendar: pd.DatetimeIndex,
        window: int,
    ) -> tuple[dict[str, Any] | None, int, str]:
        if len(market_calendar) != window + 1:
            return None, 0, "insufficient"
        source = frame.set_index("date")[["close", "high", "low"]].sort_index()
        daily = source.reindex(market_calendar)
        observed = daily["close"].notna()
        if not bool(observed.iloc[-1]):
            has_prior_bar = bool((source.index <= market_calendar[-1]).any())
            return (
                None,
                0,
                "suspended_at_end" if has_prior_bar else "insufficient",
            )
        # Include observations before the interval so a suspension spanning the start date can
        # be valued at the security's most recent adjusted close.
        alignment_index = source.index.union(market_calendar).sort_values()
        close = source["close"].reindex(alignment_index).ffill().reindex(market_calendar)
        # A suspended session has no intraday range. Carrying the old high/low forward would
        # invent volatility, so both are explicitly set to the carried close.
        high = daily["high"].where(observed, close)
        low = daily["low"].where(observed, close)
        closes = close.to_numpy(dtype=float)
        highs = high.to_numpy(dtype=float)
        lows = low.to_numpy(dtype=float)
        if not (np.isfinite(closes).all() and np.isfinite(highs).all() and np.isfinite(lows).all()):
            return None, 0, "insufficient"
        return (
            cls._aligned_item(
                market_calendar,
                closes,
                highs,
                lows,
                security,
                0,
                window,
                trading_days=window,
            ),
            1,
            "ok",
        )

    @staticmethod
    def _validate_daily_snapshot(
        daily_status: Mapping[str, Any],
        *,
        required_end_date: date,
        active_symbols: tuple[str, ...],
    ) -> None:
        if daily_status.get("status") == "running":
            raise RankingDataUnavailableError("日线正在更新，暂时不能生成排名")
        if not active_symbols:
            raise RankingDataUnavailableError("当前有效沪深主板股票池为空，请先刷新证券主表")

        universe_date = ReturnRankingService._status_date(
            daily_status.get("universeDate"), "证券主表日期"
        )
        if universe_date < required_end_date:
            raise RankingDataUnavailableError(
                f"请求需要 {required_end_date.isoformat()} 股票池，但证券主表仅更新至 "
                f"{universe_date.isoformat()}；请先刷新证券主表"
            )
        coverage_date = ReturnRankingService._status_date(
            daily_status.get("coverageDate"), "全市场日线覆盖日期"
        )
        if coverage_date < required_end_date:
            raise RankingDataUnavailableError(
                f"请求需要 {required_end_date.isoformat()} 日线，但全市场仅共同覆盖至 "
                f"{coverage_date.isoformat()}；请先完成日线更新"
            )

    @staticmethod
    def _status_date(value: Any, label: str) -> date:
        if value is None:
            raise RankingDataUnavailableError(f"{label}未知，不能安全生成排名")
        try:
            parsed = pd.Timestamp(value)
        except (TypeError, ValueError) as error:
            raise RankingDataUnavailableError(f"{label}无效，不能安全生成排名") from error
        if pd.isna(parsed):
            raise RankingDataUnavailableError(f"{label}无效，不能安全生成排名")
        return parsed.date()

    def _market_calendar(self, securities: list[Security]) -> pd.DatetimeIndex:
        """Build an exchange-session calendar from long-lived, liquid reference stocks."""

        available = {security.symbol for security in securities}
        references = [symbol for symbol in CALENDAR_REFERENCE_SYMBOLS if symbol in available]
        if not references:
            # Small test/private datasets may not contain a preferred reference. Combining a
            # handful of securities is safer than trusting one potentially suspended stock.
            references = [security.symbol for security in securities[:8]]

        calendars: list[pd.DatetimeIndex] = []
        for symbol in references:
            try:
                frame = self.market.load_daily(symbol)
            except Exception:  # Try the next reference if a local partition is damaged.
                continue
            dates = pd.DatetimeIndex(pd.to_datetime(frame["date"], errors="coerce")).dropna()
            if not dates.empty:
                calendars.append(dates)
        if not calendars:
            return pd.DatetimeIndex([])
        values = np.concatenate([calendar.to_numpy() for calendar in calendars])
        return pd.DatetimeIndex(values).drop_duplicates().sort_values()

    @classmethod
    def _range_candidate(
        cls,
        frame: pd.DataFrame,
        security: Security,
        *,
        start_date: pd.Timestamp,
        end_date: pd.Timestamp,
    ) -> tuple[dict[str, Any] | None, int]:
        dates = pd.DatetimeIndex(frame["date"])
        positions = np.flatnonzero((dates >= start_date) & (dates <= end_date))
        if not len(positions):
            return None, 0
        start_position = int(positions[0])
        end_position = int(positions[-1])
        return (
            cls._item(
                frame,
                security,
                start_position,
                end_position,
                trading_days=end_position - start_position,
            ),
            1,
        )

    @staticmethod
    def _item(
        frame: pd.DataFrame,
        security: Security,
        start_position: int,
        end_position: int,
        *,
        trading_days: int,
    ) -> dict[str, Any]:
        start_row = frame.iloc[start_position]
        end_row = frame.iloc[end_position]
        segment = frame.iloc[start_position : end_position + 1]
        start_close = float(start_row["close"])
        end_close = float(end_row["close"])
        highest = float(segment["high"].max())
        lowest = float(segment["low"].min())
        return {
            "rank": 0,
            "symbol": security.symbol,
            "name": security.name,
            "startDate": pd.Timestamp(start_row["date"]).date().isoformat(),
            "endDate": pd.Timestamp(end_row["date"]).date().isoformat(),
            "startClose": round(start_close, 4),
            "endClose": round(end_close, 4),
            "returnPct": round((end_close / start_close - 1) * 100, 4),
            "tradingDays": trading_days,
            "amplitudePct": round((highest / lowest - 1) * 100, 4),
            "highReturnPct": round((highest / start_close - 1) * 100, 4),
            "lowReturnPct": round((lowest / start_close - 1) * 100, 4),
        }

    @staticmethod
    def _aligned_item(
        calendar: pd.DatetimeIndex,
        closes: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        security: Security,
        start_position: int,
        end_position: int,
        *,
        trading_days: int,
    ) -> dict[str, Any]:
        start_close = float(closes[start_position])
        end_close = float(closes[end_position])
        highest = float(np.max(highs[start_position : end_position + 1]))
        lowest = float(np.min(lows[start_position : end_position + 1]))
        return {
            "rank": 0,
            "symbol": security.symbol,
            "name": security.name,
            "startDate": pd.Timestamp(calendar[start_position]).date().isoformat(),
            "endDate": pd.Timestamp(calendar[end_position]).date().isoformat(),
            "startClose": round(start_close, 4),
            "endClose": round(end_close, 4),
            "returnPct": round((end_close / start_close - 1) * 100, 4),
            "tradingDays": trading_days,
            "amplitudePct": round((highest / lowest - 1) * 100, 4),
            "highReturnPct": round((highest / start_close - 1) * 100, 4),
            "lowReturnPct": round((lowest / start_close - 1) * 100, 4),
        }

    @staticmethod
    def _excluded_name(name: str) -> bool:
        normalized = str(name).strip().upper()
        return "ST" in normalized or "退" in normalized

    @staticmethod
    def _response(
        computed: dict[str, Any],
        *,
        mode: RankingMode,
        direction: RankingDirection,
        start_date: date,
        end_date: date,
        window: int | None,
        limit: int,
        daily_status: Mapping[str, Any],
    ) -> dict[str, Any]:
        items = deepcopy(computed["items"][:limit])
        coverage = deepcopy(computed["coverage"])
        coverage["returnedItems"] = len(items)
        coverage["daily"] = {
            field: deepcopy(daily_status.get(field)) for field in DAILY_COVERAGE_FIELDS
        }
        return {
            "mode": mode,
            "direction": direction,
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
            "effectiveStartDate": computed["effectiveStartDate"],
            "effectiveEndDate": computed["effectiveEndDate"],
            "window": window,
            "limit": limit,
            "coverage": coverage,
            "items": items,
        }
