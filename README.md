# main-wave-selector

A 股数据获取与选股工具集。

## 安装

```bash
uv sync
```

## 获取数据

获取当前 A 股实时行情：

```bash
uv run main-wave fetch spot
```

获取一只或多只股票的日线数据：

```bash
uv run main-wave fetch daily --symbol 600519 --symbol 000001 --start 20240101
```

日线数据支持并行拉取，默认最多使用 8 个 worker，也可以手动指定：

```bash
uv run main-wave fetch daily --symbol 600519 --symbol 000001 --start 20240101 --workers 4
```

获取全部主板股票的日线数据：

```bash
uv run main-wave fetch main-board-daily --start 20240101 --no-proxy
```

主板全量日线同样支持并行拉取：

```bash
uv run main-wave fetch main-board-daily --start 20240101 --workers 8 --no-proxy
```

如需快速冒烟测试，只获取前几个主板股票：

```bash
uv run main-wave fetch main-board-daily --start 20240101 --limit 20 --no-proxy
```

默认情况下，数据会以 Parquet 文件缓存到 `data/cache/akshare/`，并导出到 `data/raw/`。

如果本地代理影响 Eastmoney/AkShare 访问，可以绕过代理环境变量：

```bash
uv run main-wave fetch spot --no-proxy
```

## 可视化数据

打开并运行 `notebooks/a_share_visualization.ipynb`。它会加载 `data/raw/` 下最新的 Parquet 文件，并包含以下图表：

- 单只股票收盘价、MA5、MA20，以及成交量/成交额
- 日收益率分布
- 多只股票归一化表现对比
- 实时行情涨幅榜和成交额榜

如需使用主升浪筛选流程，打开并运行 `notebooks/main_wave_candidates.ipynb`。

也可以将候选股票写入 CSV：

```bash
uv run main-wave select main-wave --top 50
```

短线交易候选默认输出 3 只，适用于次日极小红开执行：

```bash
uv run main-wave select short-term
```

短线策略口径：

- T 日收盘选出 `close > ma20 > ma60`、`ma20` 向上、接近 120 日高点的主板非 ST 股票
- 20 日涨幅默认在 `10%` 到 `30%`，避免过弱或过热
- T 日涨幅默认不超过 `5%`
- T+1 只在极小红开时买入：`0% < 开盘涨幅 <= 0.5%`
- T+2 开盘如果盈利就卖；否则最多持有到 T+4 收盘
- 买入和卖出都符合 A 股 T+1 交易约束

回测短线策略：

```bash
uv run main-wave backtest short-term
```

指定数据文件并导出交易明细：

```bash
uv run main-wave backtest short-term \
  --daily-file data/raw/daily/qfq/main_board_20250101_20260527.parquet \
  --spot-file data/raw/spot/2026-05-27_main_board.parquet \
  --output reports/backtests/short_term_trades.csv
```

完整的主板主升浪筛选流程：

```bash
uv run main-wave fetch main-board-daily --start 20240101 --no-proxy
uv run main-wave select main-wave --top 50
```

## 输出结构

实时行情字段会标准化为：

- `symbol`
- `name`
- `price`
- `change_pct`
- `change`
- `volume`
- `amount`
- `turnover_rate`
- `pe`
- `pb`

日线数据字段会标准化为：

- `date`
- `symbol`
- `open`
- `close`
- `high`
- `low`
- `volume`
- `amount`
- `amplitude`
- `change_pct`
- `change`
- `turnover_rate`
