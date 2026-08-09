from __future__ import annotations

import sqlite3
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from app.core.fees import COMMISSION_RATE, SELL_STAMP_DUTY_RATE, TRANSFER_FEE_RATE

PRICE_SEQUENCE = {"open": 0, "close": 1}


class TradeValidationError(ValueError):
    pass


@dataclass(frozen=True)
class TradePreview:
    side: str
    price: float
    quantity: int
    gross_amount: float
    commission: float
    transfer_fee: float
    stamp_duty: float
    total_fee: float
    cash_delta: float


@dataclass
class _Lot:
    trade_date: date
    quantity: int
    unit_cost: float


def calculate_trade(side: str, price: float, quantity: int) -> TradePreview:
    side = side.lower()
    if side not in {"buy", "sell"}:
        raise TradeValidationError("side must be buy or sell")
    if price <= 0 or quantity <= 0 or int(quantity) != quantity:
        raise TradeValidationError("价格和数量必须为正数")
    quantity = int(quantity)
    gross = float(price) * quantity
    commission = gross * COMMISSION_RATE
    transfer_fee = gross * TRANSFER_FEE_RATE
    stamp_duty = gross * SELL_STAMP_DUTY_RATE if side == "sell" else 0.0
    total_fee = commission + transfer_fee + stamp_duty
    cash_delta = -(gross + total_fee) if side == "buy" else gross - total_fee
    return TradePreview(
        side,
        float(price),
        quantity,
        gross,
        commission,
        transfer_fee,
        stamp_duty,
        total_fee,
        cash_delta,
    )


def quantity_for_budget(budget: float, price: float) -> int:
    if budget <= 0 or price <= 0:
        return 0
    fee_inclusive_lot = price * (1 + COMMISSION_RATE + TRANSFER_FEE_RATE) * 100
    return int(budget // fee_inclusive_lot) * 100


class TradingJournal:
    """SQLite trading ledger compatible with the original replay API."""

    def __init__(self, path: Path, default_initial_cash: float = 1_000_000.0) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize(default_initial_cash)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self, default_initial_cash: float) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS account (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    initial_cash REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    trade_date TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    name TEXT NOT NULL,
                    side TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
                    price_type TEXT NOT NULL CHECK (price_type IN ('open', 'close')),
                    price REAL NOT NULL,
                    quantity INTEGER NOT NULL,
                    gross_amount REAL NOT NULL,
                    commission REAL NOT NULL,
                    transfer_fee REAL NOT NULL,
                    stamp_duty REAL NOT NULL,
                    total_fee REAL NOT NULL,
                    cash_delta REAL NOT NULL,
                    realized_pnl REAL,
                    strategy_tag TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    voided_at TEXT,
                    void_reason TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_trades_active_date
                    ON trades(status, trade_date, id);
                CREATE INDEX IF NOT EXISTS idx_trades_symbol
                    ON trades(symbol, status, trade_date, id);
                """
            )
            connection.execute(
                "INSERT OR IGNORE INTO account(id, initial_cash, created_at) VALUES (1, ?, ?)",
                (float(default_initial_cash), datetime.now().isoformat(timespec="seconds")),
            )

    @property
    def initial_cash(self) -> float:
        with self._connect() as connection:
            row = connection.execute("SELECT initial_cash FROM account WHERE id=1").fetchone()
        return float(row["initial_cash"])

    def set_initial_cash(self, value: float) -> None:
        if value <= 0:
            raise TradeValidationError("初始资金必须大于0")
        if not self.list_trades().empty:
            raise TradeValidationError("已有交易记录，不能修改初始资金")
        with self._connect() as connection:
            connection.execute("UPDATE account SET initial_cash=? WHERE id=1", (value,))

    def list_trades(
        self,
        include_voided: bool = False,
        symbol: str | None = None,
        as_of: date | pd.Timestamp | None = None,
    ) -> pd.DataFrame:
        clauses: list[str] = []
        parameters: list[object] = []
        if not include_voided:
            clauses.append("status='active'")
        if symbol is not None:
            clauses.append("symbol=?")
            parameters.append(str(symbol).zfill(6))
        if as_of is not None:
            clauses.append("trade_date<=?")
            parameters.append(pd.Timestamp(as_of).date().isoformat())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = (
            f"SELECT * FROM trades {where} ORDER BY trade_date, "
            "CASE price_type WHEN 'open' THEN 0 ELSE 1 END, id"
        )
        with self._connect() as connection:
            frame = pd.read_sql_query(query, connection, params=parameters)
        if not frame.empty:
            frame["trade_date"] = pd.to_datetime(frame["trade_date"])
            frame["created_at"] = pd.to_datetime(frame["created_at"])
        return frame

    def cash_balance(self, as_of: date | pd.Timestamp | None = None) -> float:
        trades = self.list_trades(as_of=as_of)
        return self.initial_cash + (float(trades["cash_delta"].sum()) if not trades.empty else 0)

    def position_quantity(self, symbol: str, as_of: date | pd.Timestamp | None = None) -> int:
        trades = self.list_trades(symbol=symbol, as_of=as_of)
        if trades.empty:
            return 0
        signed = trades["quantity"].where(trades["side"] == "buy", -trades["quantity"])
        return int(signed.sum())

    def sellable_quantity(self, symbol: str, trade_date: date | pd.Timestamp) -> int:
        target = pd.Timestamp(trade_date).date()
        trades = self.list_trades(symbol=symbol, as_of=target)
        if trades.empty:
            return 0
        bought_before = trades.loc[
            (trades["side"] == "buy") & (trades["trade_date"].dt.date < target), "quantity"
        ].sum()
        sold = trades.loc[trades["side"] == "sell", "quantity"].sum()
        return max(0, int(bought_before - sold))

    def execute_trade(
        self,
        *,
        trade_date: date | pd.Timestamp,
        symbol: str,
        name: str,
        side: str,
        price_type: str,
        price: float,
        quantity: int,
        strategy_tag: str = "",
        note: str = "",
    ) -> int:
        normalized_date = pd.Timestamp(trade_date).date()
        symbol = str(symbol).zfill(6)
        side = side.lower()
        price_type = price_type.lower()
        if price_type not in PRICE_SEQUENCE:
            raise TradeValidationError("成交价类型只能是open或close")
        if side == "buy" and quantity % 100 != 0:
            raise TradeValidationError("A股买入数量必须是100股的整数倍")
        self._validate_chronology(symbol, normalized_date, price_type)
        preview = calculate_trade(side, price, quantity)
        realized_pnl: float | None = None
        if side == "buy":
            if -preview.cash_delta > self.cash_balance(normalized_date) + 1e-8:
                raise TradeValidationError("可用资金不足")
        else:
            sellable = self.sellable_quantity(symbol, normalized_date)
            if quantity > sellable:
                raise TradeValidationError(f"可卖数量不足；按T+1规则最多可卖{sellable}股")
            realized_pnl = preview.cash_delta - self._fifo_cost_basis(
                symbol, quantity, normalized_date
            )
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO trades(
                    created_at,trade_date,symbol,name,side,price_type,price,quantity,
                    gross_amount,commission,transfer_fee,stamp_duty,total_fee,cash_delta,
                    realized_pnl,strategy_tag,note
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    now,
                    normalized_date.isoformat(),
                    symbol,
                    name,
                    side,
                    price_type,
                    preview.price,
                    preview.quantity,
                    preview.gross_amount,
                    preview.commission,
                    preview.transfer_fee,
                    preview.stamp_duty,
                    preview.total_fee,
                    preview.cash_delta,
                    realized_pnl,
                    strategy_tag.strip(),
                    note.strip(),
                ),
            )
            return int(cursor.lastrowid)

    def void_last_trade(self, reason: str = "用户撤销") -> int:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id FROM trades WHERE status='active' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row is None:
                raise TradeValidationError("没有可撤销的交易")
            trade_id = int(row["id"])
            connection.execute(
                "UPDATE trades SET status='voided',voided_at=?,void_reason=? WHERE id=?",
                (datetime.now().isoformat(timespec="seconds"), reason, trade_id),
            )
        return trade_id

    def positions(self, as_of: date | pd.Timestamp | None = None) -> pd.DataFrame:
        columns = [
            "symbol",
            "name",
            "quantity",
            "average_cost",
            "cost_basis",
            "diluted_cost",
            "diluted_cost_basis",
            "cycle_buy_cost",
        ]
        trades = self.list_trades(as_of=as_of)
        if trades.empty:
            return pd.DataFrame(columns=columns)
        lots = self._remaining_lots(trades)
        cash_states = self._open_position_cash_states(trades)
        names = trades.drop_duplicates("symbol", keep="last").set_index("symbol")["name"]
        rows = []
        for symbol, symbol_lots in sorted(lots.items()):
            quantity = sum(lot.quantity for lot in symbol_lots)
            if quantity <= 0:
                continue
            cost_basis = sum(lot.quantity * lot.unit_cost for lot in symbol_lots)
            diluted_basis, cycle_cost = cash_states[symbol]
            rows.append(
                {
                    "symbol": symbol,
                    "name": names.get(symbol, symbol),
                    "quantity": quantity,
                    "average_cost": cost_basis / quantity,
                    "cost_basis": cost_basis,
                    "diluted_cost": diluted_basis / quantity,
                    "diluted_cost_basis": diluted_basis,
                    "cycle_buy_cost": cycle_cost,
                }
            )
        return pd.DataFrame(rows, columns=columns)

    def account_snapshot(
        self, mark_prices: dict[str, float], as_of: date | pd.Timestamp | None = None
    ) -> dict[str, float]:
        positions = self.positions(as_of=as_of)
        market_value = sum(
            float(mark_prices.get(row.symbol, 0)) * int(row.quantity)
            for row in positions.itertuples(index=False)
        )
        cash = self.cash_balance(as_of)
        equity = cash + market_value
        return {
            "cash": cash,
            "market_value": market_value,
            "equity": equity,
            "total_pnl": equity - self.initial_cash,
            "total_return_pct": (equity / self.initial_cash - 1) * 100,
        }

    def _validate_chronology(self, symbol: str, trade_date: date, price_type: str) -> None:
        trades = self.list_trades(symbol=symbol)
        if trades.empty:
            return
        last = trades.iloc[-1]
        last_date = last["trade_date"].date()
        if trade_date < last_date or (
            trade_date == last_date
            and PRICE_SEQUENCE[price_type] < PRICE_SEQUENCE[str(last["price_type"])]
        ):
            raise TradeValidationError(f"{symbol}的交易记录必须按该股票自身时间顺序录入")

    def _fifo_cost_basis(self, symbol: str, quantity: int, only_before: date) -> float:
        lots = self._remaining_lots(self.list_trades(symbol=symbol)).get(symbol, deque())
        available = deque(
            _Lot(lot.trade_date, lot.quantity, lot.unit_cost)
            for lot in lots
            if lot.trade_date < only_before
        )
        remaining = quantity
        cost_basis = 0.0
        while remaining and available:
            lot = available.popleft()
            used = min(remaining, lot.quantity)
            cost_basis += used * lot.unit_cost
            remaining -= used
        if remaining:
            raise TradeValidationError("历史持仓不足，无法计算卖出成本")
        return cost_basis

    @staticmethod
    def _remaining_lots(trades: pd.DataFrame) -> dict[str, deque[_Lot]]:
        lots: dict[str, deque[_Lot]] = defaultdict(deque)
        for row in trades.itertuples(index=False):
            symbol_lots = lots[row.symbol]
            if row.side == "buy":
                symbol_lots.append(
                    _Lot(
                        row.trade_date.date(),
                        int(row.quantity),
                        (float(row.gross_amount) + float(row.total_fee)) / int(row.quantity),
                    )
                )
                continue
            remaining = int(row.quantity)
            while remaining and symbol_lots:
                lot = symbol_lots[0]
                used = min(remaining, lot.quantity)
                lot.quantity -= used
                remaining -= used
                if lot.quantity == 0:
                    symbol_lots.popleft()
            if remaining:
                raise RuntimeError(f"交易账本出现负持仓: {row.symbol}")
        return lots

    @staticmethod
    def _open_position_cash_states(trades: pd.DataFrame) -> dict[str, tuple[float, float]]:
        quantities: dict[str, int] = defaultdict(int)
        invested: dict[str, float] = defaultdict(float)
        buy_costs: dict[str, float] = defaultdict(float)
        for row in trades.itertuples(index=False):
            symbol = row.symbol
            if row.side == "buy":
                if quantities[symbol] == 0:
                    invested[symbol] = buy_costs[symbol] = 0.0
                outflow = -float(row.cash_delta)
                quantities[symbol] += int(row.quantity)
                invested[symbol] += outflow
                buy_costs[symbol] += outflow
            else:
                quantities[symbol] -= int(row.quantity)
                invested[symbol] -= float(row.cash_delta)
                if quantities[symbol] == 0:
                    invested[symbol] = buy_costs[symbol] = 0.0
        return {
            symbol: (invested[symbol], buy_costs[symbol])
            for symbol, quantity in quantities.items()
            if quantity > 0
        }
