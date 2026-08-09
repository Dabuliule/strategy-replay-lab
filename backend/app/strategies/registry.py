from __future__ import annotations

from app.strategies.models import ParameterDefinition as P
from app.strategies.models import StrategySpec


class StrategyRegistry:
    def __init__(self, specs: tuple[StrategySpec, ...]) -> None:
        self._specs = {spec.id: spec for spec in specs}

    def all(self) -> tuple[StrategySpec, ...]:
        return tuple(self._specs.values())

    def get(self, strategy_id: str) -> StrategySpec:
        try:
            return self._specs[strategy_id]
        except KeyError as error:
            raise KeyError(f"未知策略: {strategy_id}") from error


registry = StrategyRegistry(
    (
        StrategySpec(
            id="persistent_low_turnover_breakout",
            name="持续低换手缩量后首次放量转强",
            short_name="低换手放量",
            description="在长期低换手、持续缩量且股价未被明显炒作后，捕捉第一次放量转强。",
            rules=(
                "沪深主板、非ST，上市超过120个交易日",
                "昨日20日平均换手率不高于1.5%，低换手日占比至少90%",
                "5/20日量比不高于0.90，20/60日量比不高于0.80",
                "过去120日涨幅、振幅和最大单日涨幅处于约束范围",
                "信号日放量超过昨日5日均量1.5倍且涨幅超过2%",
            ),
            signal_file="trades.csv",
            summary_file="summary.csv",
            yearly_file="yearly.csv",
            signal_date_column="signal_date",
            symbol_column="symbol",
            name_column="name",
            entry_price_column="entry_close",
            primary_horizon=252,
            outcome_columns={
                5: "return_5d_pct",
                20: "return_20d_pct",
                60: "return_60d_pct",
                120: "return_120d_pct",
                252: "return_252d_pct",
            },
            exit_date_columns={
                5: "exit_5d_date",
                20: "exit_20d_date",
                60: "exit_60d_date",
                120: "exit_120d_date",
                252: "exit_252d_date",
            },
            point_in_time_metrics=(
                "signal_change_pct",
                "signal_amount",
                "prior_turnover_ma20",
                "prior_low_turnover_share20",
                "prior_volume_5_to_20",
                "prior_volume_20_to_60",
                "prior_return120_pct",
                "prior_range120_pct",
                "prior_max_daily_rise120_pct",
                "breakout_volume_multiple",
            ),
            parameters=(
                P(
                    "horizon",
                    "持有交易日",
                    "select",
                    252,
                    options=tuple(
                        {"label": label, "value": value}
                        for label, value in (
                            ("5日", 5),
                            ("20日", 20),
                            ("60日", 60),
                            ("120日", 120),
                            ("约1年", 252),
                        )
                    ),
                ),
                P("minVolumeMultiple", "最低放量倍数", "number", 1.5, 1.5, 8.0, 0.1),
                P("maxTurnover20", "20日平均换手率上限", "number", 1.5, 0.2, 1.5, 0.1),
                P("maxRange120", "120日振幅上限", "number", 40.0, 10.0, 40.0, 1.0),
            ),
        ),
        StrategySpec(
            id="close_breakout_confirmation",
            name="放量创20日新高收盘确认",
            short_name="放量新高",
            description="振幅紧凑后放量突破20日收盘新高，并要求收盘接近最高价。",
            rules=(
                "沪深主板、非ST、上市超过120个交易日",
                "信号日涨幅3%至7%，收盘创20日新高",
                "成交量超过5日均量1.5倍，收盘距离最高价小于1.5%",
                "上影线占全天振幅小于20%",
                "过去10日振幅小于15%，过去20日涨幅小于20%",
                "20日均线走平或向上",
                "收盘买入后按T+1执行：硬止损、突破失败或盈利走弱时退出",
                "最长持有期只是时间止损，不是固定持有目标",
            ),
            signal_file="events.csv",
            summary_file="summary.csv",
            yearly_file="yearly.csv",
            signal_date_column="signal_date",
            symbol_column="symbol",
            name_column="name",
            entry_price_column="entry_close",
            primary_horizon=0,
            outcome_columns={
                0: "dynamic_net_return_pct",
                1: "net_return_1d_pct",
                3: "net_return_3d_pct",
                5: "net_return_5d_pct",
                10: "net_return_10d_pct",
            },
            exit_date_columns={
                0: "dynamic_exit_date",
                1: "exit_1d_date",
                3: "exit_3d_date",
                5: "exit_5d_date",
                10: "exit_10d_date",
            },
            exit_price_columns={
                0: "dynamic_exit_price",
                1: "exit_1d_close",
                3: "exit_3d_close",
                5: "exit_5d_close",
                10: "exit_10d_close",
            },
            outcome_labels={
                0: "走弱信号退出",
                1: "仅观察1个交易日",
                3: "仅观察3个交易日",
                5: "仅观察5个交易日",
                10: "仅观察10个交易日",
            },
            point_in_time_metrics=(
                "day_return_pct",
                "prior_20d_close_high",
                "volume_ratio_vs_prior_5d",
                "close_to_high_pct",
                "upper_shadow_share_pct",
                "range_10d_pct",
                "return_20d_pct",
                "ma20",
                "ma20_slope_pct",
            ),
            parameters=(
                P(
                    "horizon",
                    "评价与退出口径",
                    "select",
                    0,
                    options=tuple(
                        {"label": label, "value": value}
                        for label, value in (
                            ("按走弱信号退出（默认）", 0),
                            ("仅观察1日", 1),
                            ("仅观察3日", 3),
                            ("仅观察5日", 5),
                            ("仅观察10日", 10),
                        )
                    ),
                ),
                P("hardStopPct", "硬止损（%）", "number", 8.0, 1.0, 30.0, 0.5),
                P("profitActivationPct", "盈利保护启动（%）", "number", 5.0, 0.0, 30.0, 0.5),
                P("trailingDrawdownPct", "最高收盘回撤（%）", "number", 3.0, 1.0, 20.0, 0.5),
                P("maxHoldingDays", "最长持有交易日", "integer", 10, 1, 60, 1),
                P("exitOnBreakoutFailure", "跌回突破位退出", "boolean", True),
                P("exitOnMa5Weakness", "盈利后跌破MA5退出", "boolean", True),
                P("exitOnTrailingDrawdown", "盈利后回撤退出", "boolean", True),
                P("minDayReturn", "最低涨幅", "number", 3.0, 3.0, 7.0, 0.1),
                P("maxDayReturn", "最高涨幅", "number", 7.0, 3.0, 7.0, 0.1),
                P("minVolumeMultiple", "最低放量倍数", "number", 1.5, 1.5, 8.0, 0.1),
                P("maxRange10", "10日振幅上限", "number", 15.0, 3.0, 15.0, 0.5),
                P("maxReturn20", "20日涨幅上限", "number", 20.0, 0.0, 20.0, 1.0),
            ),
        ),
        StrategySpec(
            id="low_valuation_volume_record",
            name="低估值一年天量",
            short_name="低估值天量",
            description="低PE、低PB公司出现超过过去一年最高成交量的放量阳线。",
            rules=(
                "沪深主板、非ST且估值数据可用",
                "0 < PE(TTM) ≤ 20，0 < PB ≤ 2",
                "成交量至少为过去250日最大成交量的1.5倍",
                "信号日上涨且收阳",
            ),
            signal_file="events.csv",
            summary_file="summary.csv",
            yearly_file="yearly_250d.csv",
            signal_date_column="signal_date",
            symbol_column="symbol",
            name_column="name",
            entry_price_column="entry_close",
            primary_horizon=250,
            outcome_columns={
                20: "return_20d_pct",
                60: "return_60d_pct",
                120: "return_120d_pct",
                250: "return_250d_pct",
            },
            exit_date_columns={
                20: "exit_20d_date",
                60: "exit_60d_date",
                120: "exit_120d_date",
                250: "exit_250d_date",
            },
            exit_price_columns={
                20: "exit_20d_close",
                60: "exit_60d_close",
                120: "exit_120d_close",
                250: "exit_250d_close",
            },
            point_in_time_metrics=(
                "signal_open",
                "signal_change_pct",
                "signal_amount",
                "signal_turnover_rate",
                "prior_volume_max_250",
                "volume_vs_prior_max",
                "pe_ttm",
                "pb_mrq",
            ),
            base_filter={"eligible": True},
            parameters=(
                P(
                    "horizon",
                    "持有交易日",
                    "select",
                    250,
                    options=tuple(
                        {"label": label, "value": value}
                        for label, value in (
                            ("20日", 20),
                            ("60日", 60),
                            ("120日", 120),
                            ("约1年", 250),
                        )
                    ),
                ),
                P("maxPe", "PE上限", "number", 20.0, 1.0, 20.0, 1.0),
                P("maxPb", "PB上限", "number", 2.0, 0.2, 2.0, 0.1),
                P("minVolumeMultiple", "相对一年最大量倍数", "number", 1.5, 1.5, 5.0, 0.1),
            ),
        ),
        StrategySpec(
            id="low_pe_kdj",
            name="低市盈率KDJ金叉/死叉",
            short_name="低PE KDJ",
            description="在低市盈率股票中于KDJ金叉收盘买入，死叉收盘卖出。",
            rules=(
                "沪深主板、非ST、上市超过120个交易日",
                "信号日PE(TTM)为正且不高于设定阈值",
                "K线上K值由下向上穿越D值时买入",
                "K值由上向下穿越D值时卖出",
            ),
            signal_file="signals.csv",
            summary_file="trade_summary.csv",
            yearly_file="portfolio_yearly.csv",
            signal_date_column="entry_date",
            symbol_column="symbol",
            name_column="name",
            entry_price_column="entry_price",
            primary_horizon=0,
            outcome_columns={0: "net_return_pct"},
            outcome_labels={0: "KDJ死叉退出"},
            exit_date_columns={0: "exit_date"},
            exit_price_columns={0: "exit_price"},
            point_in_time_metrics=("entry_pe_ttm", "entry_k", "entry_d", "entry_j"),
            parameters=(
                P(
                    "maxPe",
                    "PE上限",
                    "select",
                    20.0,
                    options=tuple(
                        {"label": f"PE ≤ {int(value)}", "value": value}
                        for value in (10.0, 15.0, 20.0, 30.0)
                    ),
                ),
            ),
        ),
    )
)
