"""Point-in-time strategy kernels used by backtests and blind replay training."""

from .close_breakout_confirmation import (
    BreakoutExitConfig,
    CloseBreakoutConfig,
)
from .close_breakout_confirmation import (
    add_features as add_close_breakout_features,
)
from .close_breakout_confirmation import (
    evaluate_dynamic_exits as evaluate_close_breakout_dynamic_exits,
)
from .close_breakout_confirmation import (
    evaluate_signals as evaluate_close_breakout_signals,
)
from .close_breakout_confirmation import (
    signal_mask as close_breakout_signal_mask,
)
from .close_breakout_confirmation import (
    signal_stages as close_breakout_signal_stages,
)
from .fees import (
    DEFAULT_FEE_SCHEDULE,
    AShareFeeSchedule,
    buy_cash_required,
    net_return,
    sell_cash_received,
    transaction_fee,
)
from .low_pe_kdj import (
    LowPeKdjConfig,
    attach_point_in_time_pe,
)
from .low_pe_kdj import (
    add_features as add_low_pe_kdj_features,
)
from .low_pe_kdj import (
    entry_signal_mask as low_pe_kdj_entry_mask,
)
from .low_pe_kdj import (
    evaluate_signals as evaluate_low_pe_kdj_signals,
)
from .low_pe_kdj import (
    exit_signal_mask as low_pe_kdj_exit_mask,
)
from .low_valuation_volume_record import (
    LowValuationVolumeRecordConfig,
    attach_point_in_time_valuation,
)
from .low_valuation_volume_record import (
    add_features as add_low_valuation_volume_features,
)
from .low_valuation_volume_record import (
    evaluate_signals as evaluate_low_valuation_volume_signals,
)
from .low_valuation_volume_record import (
    exclusion_reasons as low_valuation_volume_exclusion_reasons,
)
from .low_valuation_volume_record import (
    signal_mask as low_valuation_volume_signal_mask,
)
from .persistent_low_turnover_breakout import (
    PersistentLowTurnoverConfig,
)
from .persistent_low_turnover_breakout import (
    add_features as add_persistent_low_turnover_features,
)
from .persistent_low_turnover_breakout import (
    evaluate_signals as evaluate_persistent_low_turnover_signals,
)
from .persistent_low_turnover_breakout import (
    signal_mask as persistent_low_turnover_signal_mask,
)

__all__ = [
    "AShareFeeSchedule",
    "BreakoutExitConfig",
    "CloseBreakoutConfig",
    "DEFAULT_FEE_SCHEDULE",
    "LowPeKdjConfig",
    "LowValuationVolumeRecordConfig",
    "PersistentLowTurnoverConfig",
    "add_close_breakout_features",
    "add_low_pe_kdj_features",
    "add_low_valuation_volume_features",
    "add_persistent_low_turnover_features",
    "attach_point_in_time_pe",
    "attach_point_in_time_valuation",
    "buy_cash_required",
    "close_breakout_signal_mask",
    "close_breakout_signal_stages",
    "evaluate_close_breakout_signals",
    "evaluate_close_breakout_dynamic_exits",
    "evaluate_low_pe_kdj_signals",
    "evaluate_low_valuation_volume_signals",
    "evaluate_persistent_low_turnover_signals",
    "low_pe_kdj_entry_mask",
    "low_pe_kdj_exit_mask",
    "low_valuation_volume_exclusion_reasons",
    "low_valuation_volume_signal_mask",
    "net_return",
    "persistent_low_turnover_signal_mask",
    "sell_cash_received",
    "transaction_fee",
]
