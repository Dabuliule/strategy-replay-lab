from __future__ import annotations

import pandas as pd


SPOT_COLUMNS = {
    "代码": "symbol",
    "名称": "name",
    "最新价": "price",
    "涨跌幅": "change_pct",
    "涨跌额": "change",
    "成交量": "volume",
    "成交额": "amount",
    "换手率": "turnover_rate",
    "市盈率-动态": "pe",
    "市净率": "pb",
}

DAILY_COLUMNS = {
    "日期": "date",
    "股票代码": "symbol",
    "开盘": "open",
    "收盘": "close",
    "最高": "high",
    "最低": "low",
    "成交量": "volume",
    "成交额": "amount",
    "振幅": "amplitude",
    "涨跌幅": "change_pct",
    "涨跌额": "change",
    "换手率": "turnover_rate",
}

SPOT_OUTPUT_COLUMNS = [
    "symbol",
    "name",
    "price",
    "change_pct",
    "change",
    "volume",
    "amount",
    "turnover_rate",
    "pe",
    "pb",
]

DAILY_OUTPUT_COLUMNS = [
    "date",
    "symbol",
    "open",
    "close",
    "high",
    "low",
    "volume",
    "amount",
    "amplitude",
    "change_pct",
    "change",
    "turnover_rate",
]

NUMERIC_COLUMNS = {
    "price",
    "change_pct",
    "change",
    "volume",
    "amount",
    "turnover_rate",
    "pe",
    "pb",
    "open",
    "close",
    "high",
    "low",
    "amplitude",
}


class DataNormalizer:
    def normalize_spot(self, frame: pd.DataFrame) -> pd.DataFrame:
        normalized = self._rename(frame, SPOT_COLUMNS)
        normalized = self._normalize_symbol(normalized)
        normalized = self._coerce_types(normalized)
        return self._with_schema(normalized, SPOT_OUTPUT_COLUMNS)

    def normalize_daily(self, frame: pd.DataFrame, symbol: str) -> pd.DataFrame:
        normalized = self._rename(frame, DAILY_COLUMNS)
        if "symbol" not in normalized.columns:
            normalized["symbol"] = symbol
        normalized = self._normalize_symbol(normalized)
        if "date" in normalized.columns:
            normalized["date"] = pd.to_datetime(normalized["date"], errors="coerce").dt.date
        normalized = self._coerce_types(normalized)
        return self._with_schema(normalized, DAILY_OUTPUT_COLUMNS)

    @staticmethod
    def _rename(frame: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
        return frame.rename(columns={key: value for key, value in mapping.items() if key in frame.columns}).copy()

    @staticmethod
    def _normalize_symbol(frame: pd.DataFrame) -> pd.DataFrame:
        if "symbol" in frame.columns:
            frame["symbol"] = frame["symbol"].astype(str).str.strip().str.zfill(6).str[-6:]
        return frame

    @staticmethod
    def _coerce_types(frame: pd.DataFrame) -> pd.DataFrame:
        for column in NUMERIC_COLUMNS.intersection(frame.columns):
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
        return frame

    @staticmethod
    def _with_schema(frame: pd.DataFrame, preferred_columns: list[str]) -> pd.DataFrame:
        for column in preferred_columns:
            if column not in frame.columns:
                frame[column] = pd.NA
        ordered = [column for column in preferred_columns if column in frame.columns]
        extras = [column for column in frame.columns if column not in ordered]
        return frame[ordered + extras]
