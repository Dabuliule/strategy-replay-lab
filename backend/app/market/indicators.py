from __future__ import annotations

import numpy as np
import pandas as pd


def add_indicators(frame: pd.DataFrame) -> pd.DataFrame:
    required = {"date", "open", "high", "low", "close", "volume"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValueError(f"daily data missing required columns: {', '.join(missing)}")
    result = frame.copy().sort_values("date").reset_index(drop=True)
    for column in ("open", "high", "low", "close", "volume"):
        result[column] = pd.to_numeric(result[column], errors="coerce")
    for window in (5, 10, 20, 60):
        result[f"ma{window}"] = result["close"].rolling(window).mean()
    result["volume_ma5"] = result["volume"].rolling(5).mean()
    result["volume_ma20"] = result["volume"].rolling(20).mean()
    ema12 = result["close"].ewm(span=12, adjust=False).mean()
    ema26 = result["close"].ewm(span=26, adjust=False).mean()
    result["macd_dif"] = ema12 - ema26
    result["macd_dea"] = result["macd_dif"].ewm(span=9, adjust=False).mean()
    result["macd_hist"] = (result["macd_dif"] - result["macd_dea"]) * 2
    low9 = result["low"].rolling(9, min_periods=1).min()
    high9 = result["high"].rolling(9, min_periods=1).max()
    spread = (high9 - low9).replace(0, np.nan)
    rsv = ((result["close"] - low9) / spread * 100).fillna(50.0)
    result["kdj_k"] = rsv.ewm(alpha=1 / 3, adjust=False).mean()
    result["kdj_d"] = result["kdj_k"].ewm(alpha=1 / 3, adjust=False).mean()
    result["kdj_j"] = result["kdj_k"] * 3 - result["kdj_d"] * 2
    return result
