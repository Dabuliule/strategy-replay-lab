from __future__ import annotations

from typing import Any

import pandas as pd


def number(value: Any, digits: int | None = None) -> float | int | None:
    if value is None or pd.isna(value):
        return None
    parsed = float(value)
    return round(parsed, digits) if digits is not None else parsed


def serialize_bar(row: Any) -> dict[str, Any]:
    return {
        "date": pd.Timestamp(row.date).date().isoformat(),
        "open": number(row.open, 4),
        "high": number(row.high, 4),
        "low": number(row.low, 4),
        "close": number(row.close, 4),
        "volume": number(row.volume),
        "amount": number(getattr(row, "amount", None), 2),
        "changePct": number(getattr(row, "change_pct", None), 4),
        "turnoverRate": number(getattr(row, "turnover_rate", None), 4),
        "ma5": number(row.ma5, 4),
        "ma10": number(row.ma10, 4),
        "ma20": number(row.ma20, 4),
        "ma60": number(row.ma60, 4),
        "volumeMa5": number(row.volume_ma5),
        "volumeMa20": number(row.volume_ma20),
        "macdDif": number(row.macd_dif, 5),
        "macdDea": number(row.macd_dea, 5),
        "macdHist": number(row.macd_hist, 5),
        "kdjK": number(row.kdj_k, 4),
        "kdjD": number(row.kdj_d, 4),
        "kdjJ": number(row.kdj_j, 4),
    }
