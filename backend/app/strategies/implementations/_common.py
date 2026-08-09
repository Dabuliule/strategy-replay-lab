from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Literal

import numpy as np
import pandas as pd

MAIN_BOARD_PREFIXES = ("000", "001", "002", "003", "600", "601", "603", "605")

_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "change_pct": ("pctChg", "pct_chg"),
    "turnover_rate": ("turn", "turnover"),
    "trade_status": ("tradestatus",),
    "is_st": ("isST",),
    "pe_ttm": ("peTTM",),
    "pb_mrq": ("pbMRQ",),
}

_NUMERIC_COLUMNS = {
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "change_pct",
    "turnover_rate",
    "trade_status",
    "is_st",
    "pe_ttm",
    "pb_mrq",
}


def canonicalize_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Return a sorted copy with the market-data aliases used by the old jobs unified.

    The function deliberately does not drop rows or fill missing values.  Missing
    point-in-time fields must fail the strategy filter instead of being silently
    replaced with current or future information.
    """

    result = frame.copy()
    for canonical, aliases in _COLUMN_ALIASES.items():
        if canonical in result.columns:
            continue
        source = next((name for name in aliases if name in result.columns), None)
        if source is not None:
            result = result.rename(columns={source: canonical})

    if "date" in result.columns:
        result["date"] = pd.to_datetime(result["date"], errors="coerce")
    if "symbol" in result.columns:
        symbols = result["symbol"].astype("string").str.replace(r"\.0$", "", regex=True)
        result["symbol"] = symbols.str.zfill(6).fillna("")
    for column in _NUMERIC_COLUMNS.intersection(result.columns):
        result[column] = pd.to_numeric(result[column], errors="coerce")

    sort_columns = [column for column in ("symbol", "date") if column in result.columns]
    if sort_columns:
        result = result.sort_values(sort_columns, kind="stable")
    return result.reset_index(drop=True)


def require_columns(frame: pd.DataFrame, columns: Iterable[str]) -> None:
    missing = sorted(set(columns).difference(frame.columns))
    if missing:
        raise ValueError(f"strategy input missing columns: {', '.join(missing)}")


def group_transform(
    frame: pd.DataFrame,
    column: str,
    transform: Callable[[pd.Series], pd.Series],
) -> pd.Series:
    """Apply a same-index Series transform independently to every stock."""

    if "symbol" not in frame.columns:
        return transform(frame[column])
    return frame.groupby("symbol", sort=False, group_keys=False)[column].transform(transform)


def listing_bars(frame: pd.DataFrame) -> pd.Series:
    if "symbol" not in frame.columns:
        return pd.Series(np.arange(1, len(frame) + 1), index=frame.index, dtype="int64")
    return frame.groupby("symbol", sort=False).cumcount() + 1


def base_eligibility_mask(
    frame: pd.DataFrame,
    *,
    minimum_listing_bars: int | None = None,
    listing_column: str = "listing_bar",
) -> pd.Series:
    """Apply main-board, listing-age, ST and tradability filters when available.

    Signal-date ``is_st``/``trade_status`` columns take precedence.  A name filter
    is also applied when names are supplied.  Omitting those optional columns does
    not manufacture a value; callers that require a historical ST guarantee should
    provide the point-in-time field.
    """

    mask = pd.Series(True, index=frame.index, dtype=bool)
    if minimum_listing_bars is not None:
        require_columns(frame, (listing_column,))
        mask &= frame[listing_column] > minimum_listing_bars

    if "symbol" in frame.columns:
        has_symbol = frame["symbol"].ne("")
        mask &= ~has_symbol | frame["symbol"].str.startswith(MAIN_BOARD_PREFIXES)
    if "name" in frame.columns:
        normalized_name = frame["name"].fillna("").astype(str).str.upper().str.replace(" ", "")
        mask &= ~normalized_name.str.contains(r"ST|退", regex=True)
    if "is_st" in frame.columns:
        mask &= frame["is_st"].eq(0)
    if "trade_status" in frame.columns:
        mask &= frame["trade_status"].eq(1)
    return mask.fillna(False)


def as_bool(mask: pd.Series) -> pd.Series:
    return mask.fillna(False).astype(bool)


def merge_point_in_time_valuation(
    daily: pd.DataFrame,
    valuation: pd.DataFrame,
    *,
    method: Literal["exact", "backward"] = "exact",
) -> pd.DataFrame:
    """Attach PE/PB without ever looking forward from a trading date.

    ``exact`` matches the historical research jobs.  ``backward`` is useful for a
    sparse valuation feed and records ``valuation_date`` so callers can audit its
    age.  Forward filling from a later disclosure date is intentionally impossible.
    """

    left = canonicalize_frame(daily)
    right = canonicalize_frame(valuation)
    require_columns(left, ("date",))
    require_columns(right, ("date", "pe_ttm", "pb_mrq"))

    join_keys = ["date"]
    if "symbol" in left.columns and "symbol" in right.columns:
        join_keys.insert(0, "symbol")
    value_columns = [*join_keys, "pe_ttm", "pb_mrq"]
    right = right[value_columns].drop_duplicates(join_keys, keep="last")
    right["valuation_date"] = right["date"]

    if method == "exact":
        return left.merge(right, on=join_keys, how="left", validate="many_to_one")
    if method != "backward":
        raise ValueError("method must be 'exact' or 'backward'")

    by = ["symbol"] if "symbol" in join_keys else None
    # merge_asof requires the ``on`` key to be globally monotonic, even with ``by``.
    left_sort = ["date", *(by or [])]
    right_sort = ["date", *(by or [])]
    return pd.merge_asof(
        left.sort_values(left_sort),
        right.sort_values(right_sort),
        on="date",
        by=by,
        direction="backward",
        allow_exact_matches=True,
    ).reset_index(drop=True)
