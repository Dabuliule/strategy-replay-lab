from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Side = Literal["buy", "sell"]


@dataclass(frozen=True, slots=True)
class AShareFeeSchedule:
    """The single fee schedule used by replay, backtests, and training."""

    commission_rate: float = 0.00009
    transfer_fee_rate: float = 0.00001
    sell_stamp_duty_rate: float = 0.0005

    @property
    def buy_rate(self) -> float:
        return self.commission_rate + self.transfer_fee_rate

    @property
    def sell_rate(self) -> float:
        return self.commission_rate + self.transfer_fee_rate + self.sell_stamp_duty_rate


DEFAULT_FEE_SCHEDULE = AShareFeeSchedule()
COMMISSION_RATE = DEFAULT_FEE_SCHEDULE.commission_rate
TRANSFER_FEE_RATE = DEFAULT_FEE_SCHEDULE.transfer_fee_rate
SELL_STAMP_DUTY_RATE = DEFAULT_FEE_SCHEDULE.sell_stamp_duty_rate


def fee_rate(side: Side, schedule: AShareFeeSchedule = DEFAULT_FEE_SCHEDULE) -> float:
    if side == "buy":
        return schedule.buy_rate
    if side == "sell":
        return schedule.sell_rate
    raise ValueError("side must be 'buy' or 'sell'")


def transaction_fee(
    gross_amount: float,
    side: Side,
    schedule: AShareFeeSchedule = DEFAULT_FEE_SCHEDULE,
) -> float:
    if gross_amount < 0:
        raise ValueError("gross_amount must be non-negative")
    return float(gross_amount) * fee_rate(side, schedule)


def buy_cash_required(
    price: float,
    shares: int | float,
    schedule: AShareFeeSchedule = DEFAULT_FEE_SCHEDULE,
) -> float:
    gross = _gross_amount(price, shares)
    return gross + transaction_fee(gross, "buy", schedule)


def sell_cash_received(
    price: float,
    shares: int | float,
    schedule: AShareFeeSchedule = DEFAULT_FEE_SCHEDULE,
) -> float:
    gross = _gross_amount(price, shares)
    return gross - transaction_fee(gross, "sell", schedule)


def net_return(
    entry_price: float,
    exit_price: float,
    schedule: AShareFeeSchedule = DEFAULT_FEE_SCHEDULE,
) -> float:
    """Round-trip return after fees, independent of share count."""

    if entry_price <= 0 or exit_price < 0:
        raise ValueError("entry_price must be positive and exit_price non-negative")
    return exit_price * (1 - schedule.sell_rate) / (entry_price * (1 + schedule.buy_rate)) - 1


def _gross_amount(price: float, shares: int | float) -> float:
    if price < 0 or shares < 0:
        raise ValueError("price and shares must be non-negative")
    return float(price) * float(shares)
