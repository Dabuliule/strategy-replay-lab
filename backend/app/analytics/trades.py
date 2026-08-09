from __future__ import annotations

from collections import defaultdict, deque

import pandas as pd


def build_equity_curve(
    trades: pd.DataFrame,
    initial_cash: float,
    prices_by_symbol: dict[str, pd.DataFrame],
    end_date: pd.Timestamp,
) -> pd.DataFrame:
    columns = ["date", "cash", "market_value", "equity", "return_pct", "drawdown_pct"]
    if trades.empty:
        return pd.DataFrame(columns=columns)
    active = trades[trades["status"] == "active"].copy() if "status" in trades else trades.copy()
    active["trade_date"] = pd.to_datetime(active["trade_date"])
    active = active[active["trade_date"] <= pd.Timestamp(end_date)]
    if active.empty:
        return pd.DataFrame(columns=columns)
    start_date = active["trade_date"].min()
    all_dates: set[pd.Timestamp] = set(active["trade_date"])
    prepared: dict[str, pd.Series] = {}
    for symbol in active["symbol"].unique():
        frame = prices_by_symbol.get(symbol)
        if frame is None or frame.empty:
            continue
        selected = frame[frame["date"].between(start_date, pd.Timestamp(end_date))]
        series = selected.drop_duplicates("date", keep="last").set_index("date")["close"]
        prepared[symbol] = pd.to_numeric(series, errors="coerce")
        all_dates.update(series.index)
    all_dates.add(pd.Timestamp(end_date))
    index = pd.DatetimeIndex(sorted(all_dates))
    cash = (
        initial_cash
        + active.groupby("trade_date")["cash_delta"].sum().reindex(index, fill_value=0.0).cumsum()
    )
    market_value = pd.Series(0.0, index=index)
    for symbol, group in active.groupby("symbol"):
        signed = group["quantity"].where(group["side"] == "buy", -group["quantity"])
        quantities = signed.groupby(group["trade_date"]).sum().reindex(index, fill_value=0).cumsum()
        if symbol in prepared:
            market_value = market_value.add(
                quantities * prepared[symbol].reindex(index).ffill().bfill(), fill_value=0
            )
    equity = cash + market_value
    peak = equity.cummax()
    return pd.DataFrame(
        {
            "date": index,
            "cash": cash.to_numpy(),
            "market_value": market_value.to_numpy(),
            "equity": equity.to_numpy(),
            "return_pct": (equity / initial_cash - 1).to_numpy() * 100,
            "drawdown_pct": (equity / peak - 1).to_numpy() * 100,
        }
    )


def build_trade_statistics(trades: pd.DataFrame) -> dict[str, object]:
    active = trades[trades["status"] == "active"].copy() if "status" in trades else trades.copy()
    empty = {
        "total_trades": 0,
        "buy_trades": 0,
        "sell_trades": 0,
        "realized_pnl": 0.0,
        "total_fees": 0.0,
        "win_rate_pct": None,
        "average_win": None,
        "average_loss": None,
        "profit_loss_ratio": None,
        "profit_factor": None,
        "maximum_win": None,
        "maximum_loss": None,
        "average_holding_days": None,
        "strategy_tags": [],
    }
    if active.empty:
        return empty
    active["trade_date"] = pd.to_datetime(active["trade_date"])
    sells = active[active["side"] == "sell"]
    pnl = pd.to_numeric(sells["realized_pnl"], errors="coerce").dropna()
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    avg_win = float(wins.mean()) if not wins.empty else None
    avg_loss = float(losses.mean()) if not losses.empty else None
    lots: dict[str, deque[tuple[pd.Timestamp, int]]] = defaultdict(deque)
    weighted_days = matched = 0
    for row in active.sort_values(["trade_date", "id"]).itertuples(index=False):
        if row.side == "buy":
            lots[row.symbol].append((row.trade_date, int(row.quantity)))
            continue
        remaining = int(row.quantity)
        while remaining and lots[row.symbol]:
            buy_date, amount = lots[row.symbol][0]
            used = min(remaining, amount)
            weighted_days += used * max(0, (row.trade_date - buy_date).days)
            matched += used
            remaining -= used
            if used == amount:
                lots[row.symbol].popleft()
            else:
                lots[row.symbol][0] = (buy_date, amount - used)
    tags = []
    active["strategy_tag"] = active["strategy_tag"].fillna("").replace("", "未标记")
    for tag, group in active.groupby("strategy_tag", sort=False):
        tag_pnl = pd.to_numeric(
            group.loc[group["side"] == "sell", "realized_pnl"], errors="coerce"
        ).dropna()
        tags.append(
            {
                "tag": str(tag),
                "trades": len(group),
                "sell_trades": len(tag_pnl),
                "realized_pnl": float(tag_pnl.sum()) if not tag_pnl.empty else 0.0,
                "win_rate_pct": float((tag_pnl > 0).mean() * 100) if not tag_pnl.empty else None,
                "fees": float(group["total_fee"].sum()),
            }
        )
    return {
        "total_trades": len(active),
        "buy_trades": int((active["side"] == "buy").sum()),
        "sell_trades": len(sells),
        "realized_pnl": float(pnl.sum()) if not pnl.empty else 0.0,
        "total_fees": float(active["total_fee"].sum()),
        "win_rate_pct": float((pnl > 0).mean() * 100) if not pnl.empty else None,
        "average_win": avg_win,
        "average_loss": avg_loss,
        "profit_loss_ratio": avg_win / abs(avg_loss) if avg_win and avg_loss else None,
        "profit_factor": (
            float(wins.sum() / abs(losses.sum())) if not wins.empty and not losses.empty else None
        ),
        "maximum_win": float(wins.max()) if not wins.empty else None,
        "maximum_loss": float(losses.min()) if not losses.empty else None,
        "average_holding_days": weighted_days / matched if matched else None,
        "strategy_tags": sorted(tags, key=lambda item: item["realized_pnl"], reverse=True),
    }
