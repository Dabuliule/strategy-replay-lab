# Strategy Replay Lab

**AlphaReplay** 是一个只通过 Web 使用的 A 股策略研究与盲测训练工作台。它把历史回测、逐日回放、模拟交易、人工判断训练和复盘统计放在同一个界面里；项目不再提供业务 CLI 或 Notebook。

## 已接入的策略

- 持续低换手缩量后首次放量转强
- 放量创 20 日新高收盘确认
- 低估值一年天量
- 低市盈率 KDJ 金叉买入 / 死叉卖出

每个策略共用同一套工作流：查看规则与参数、运行历史回测、浏览历史信号、进行未来行情隔离的盲测，并比较人工筛选与机械基准。

策略研究区分“信号观察标签”和“真实执行规则”：固定 1/3/5/10 日收益只用于观察信号质量；短线策略可按 T+1 检查硬止损、突破失败、盈利走弱与移动回撤，最长持有期仅作为时间止损。

## Web 功能

- 专业浅色研究工作台：总览、策略中心、回测实验室、盲测训练、自由回放、交易复盘、数据中心和设置
- 盲测训练：默认隐藏股票身份，只展示信号日及以前的 K 线；判断锁定后才返回身份和未来结果
- 四类判断结果：买对、买错、成功避险、错过上涨；训练会话和统计按策略隔离
- 自由回放：K 线、均线、成交量、MACD、KDJ，支持日期跳转和仅通过 `− / +` 缩放
- 收盘模拟成交：默认按股数，支持金额、仓位和自定义快捷按钮
- 涨跌排名：查看截至所选日期的最近 N 个交易日涨跌榜，或按明确起止日期查看完整区间涨跌榜
- 永久账本：T+1、100 股整数买入、部分卖出成本、交易费用、软撤销、CSV 导出和交易日志跳转
- 数据中心：检查日线、估值、实时快照、1分钟分时、研究数据库和交易账本；容器启动及每个交易日 15:30 会用免费源自动补齐前复权日线，所有后台进度都展示真实覆盖状态

费用口径为佣金万 0.9 免五、过户费万 0.1、卖出印花税万 5。

## 目录

```text
strategy-replay-lab/
├── frontend/        React + TypeScript Web 应用
├── backend/         FastAPI、策略、回测、训练、交易与数据服务
├── data/            本地行情、估值、策略资产和 SQLite 账本（不进入镜像）
├── Dockerfile
└── compose.yaml
```

历史行情位于 `data/cache/akshare/daily/qfq/`，历史估值位于 `data/cache/eastmoney/valuation/`，四套权威策略结果位于 `data/research/strategies/`。模拟交易账本仍是 `data/trading_journal.sqlite3`，训练和回测版本保存在 `data/runtime/strategy_replay.sqlite3`。

免费1分钟线位于 `data/cache/akshare/minute/1m/{股票代码}/{交易日}.parquet`。容器启动后会检查缺口；盘中对正在查看、持仓和最近关注的股票在每分钟结束后更新，交易日北京时间15:10起优先补齐当天全沪深主板数据。采集以新浪免费分时为主、东方财富为备用。免费接口只提供近期数据，系统不会把缺失的历史分时伪装成已下载；返回中开盘价为0的不完整记录也不会入库。

分钟文件统一使用 schema v1：`timestamp/trade_date/symbol/open/high/low/close/volume/amount/vwap/source/quality/is_complete/frequency/schema_version`。成交量单位统一为股，成交额为人民币元，时间为北京时间；Parquet 使用 Zstandard 压缩并带数据集、周期、单位和时区元数据。这组 OHLCVA 基础字段可直接计算均线、MACD、KDJ、量价、VWAP 和网格触发。

## Docker 运行

```bash
docker compose up -d --build
docker compose ps
```

访问 <http://127.0.0.1:8501>。前端在镜像构建阶段编译，宿主机 `data/` 以卷挂载，因此重建容器不会覆盖行情、训练记录或交易账本。

停止服务：

```bash
docker compose down
```

## 本地开发

后端：

```bash
cd backend
uv sync
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8501
```

前端使用另一个终端；Vite 会把 `/api` 代理到本地后端：

```bash
cd frontend
npm install
npm run dev
```

验证：

```bash
cd backend && uv run pytest && uv run ruff check .
cd frontend && npm run build
```

## 数据与可追溯性

- 信号特征只读取信号日当时可见的数据；未来区间只在评价阶段使用。
- 财务和估值策略必须使用点时数据，不能用当前值回填历史。
- 训练接口在判断锁定前不会返回未来收益、退出日期或股票身份。
- 回测参数、训练理由和决策一经保存都有独立版本，不用界面演示数字代替真实结果。

重构前的脚本、Notebook、阶段性报告和输出已完整压缩到 `data/backups/legacy_research_and_code_2026-08-04.tar.gz`；两份历史 Excel 成果保存在 `data/exports/legacy/`。
