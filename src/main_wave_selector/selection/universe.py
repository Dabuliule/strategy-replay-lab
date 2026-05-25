from __future__ import annotations

import pandas as pd


MAIN_BOARD_PREFIXES = (
    "000",
    "001",
    "002",
    "003",
    "600",
    "601",
    "603",
    "605",
)


def normalize_symbol_series(series: pd.Series) -> pd.Series:
    return series.astype(str).str.strip().str.zfill(6).str[-6:]


def is_main_board_symbol(symbol: str) -> bool:
    code = str(symbol).strip().zfill(6)[-6:]
    return code.startswith(MAIN_BOARD_PREFIXES)


def filter_main_board(frame: pd.DataFrame) -> pd.DataFrame:
    if "symbol" not in frame.columns:
        raise ValueError("frame must include a symbol column")

    filtered = frame.copy()
    filtered["symbol"] = normalize_symbol_series(filtered["symbol"])
    mask = filtered["symbol"].map(is_main_board_symbol)

    if "name" in filtered.columns:
        name = filtered["name"].fillna("").astype(str)
        mask &= ~name.str.contains("ST|退", regex=True)

    return filtered[mask].copy()
