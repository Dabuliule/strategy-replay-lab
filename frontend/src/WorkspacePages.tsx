import { useEffect, useMemo, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  BadgeCheck,
  BarChart3,
  BookOpenCheck,
  BrainCircuit,
  CalendarRange,
  Check,
  CheckCircle2,
  ChevronDown,
  CircleDollarSign,
  Clock3,
  Database,
  Eye,
  EyeOff,
  FileSearch,
  Filter,
  FlaskConical,
  Gauge,
  History,
  LineChart,
  LoaderCircle,
  LockKeyhole,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  SkipForward,
  Sparkles,
  Target,
  TrendingDown,
  TrendingUp,
  TriangleAlert,
  WalletCards,
  X,
} from 'lucide-react'
import type { PageKey } from './App'
import {
  advanceTrainingSession,
  createBacktest,
  createTrainingSession,
  fetchBacktest,
  fetchDataRefreshJob,
  fetchDataStatus,
  fetchReplay,
  fetchReviewSummary,
  fetchStrategyDetail,
  fetchTrainingOutcome,
  fetchTrainingSample,
  fetchTrainingSummary,
  refreshData,
  setInitialCash,
  submitTrainingDecision,
} from './api'
import TradingChart from './TradingChart'
import type {
  BacktestRun,
  DataRefreshJob,
  DataStatus,
  ReplayState,
  ReviewSummary,
  StrategyDetail,
  StrategyParameter,
  StrategySummary,
  TrainingOutcome,
  TrainingSample,
  TrainingSummary,
} from './types'

const number = (value: number | null | undefined, suffix = '') => value == null
  ? '—'
  : `${value.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}${suffix}`

const percent = (value: number | null | undefined) => value == null
  ? '—'
  : `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`

const plainPercent = (value: number | null | undefined) => value == null ? '—' : `${value.toFixed(2)}%`

const metricTone = (value: number | null | undefined) => value == null ? '' : value > 0 ? 'positive' : value < 0 ? 'negative' : ''

const OUTCOME_LABELS: Record<string, string> = {
  boughtUp: '买对',
  boughtDown: '买错',
  skippedDown: '成功避险',
  skippedUp: '错过上涨',
  unavailable: '结果不可评估',
}

const JOB_STATUS_LABELS: Record<DataRefreshJob['status'], string> = {
  queued: '等待执行',
  running: '正在更新',
  completed: '更新完成',
  failed: '更新失败',
}

function EmptyState({ icon: Icon = FileSearch, title, description, action }: {
  icon?: typeof FileSearch
  title: string
  description: string
  action?: React.ReactNode
}) {
  return (
    <div className="product-empty-state">
      <div className="empty-icon"><Icon size={20} /></div>
      <h3>{title}</h3>
      <p>{description}</p>
      {action}
    </div>
  )
}

function StatusPill({ status }: { status: StrategySummary['status'] }) {
  const label = status === 'ready' ? '可用' : status === 'draft' ? '整理中' : '已归档'
  return <span className={`status-pill ${status}`}><i />{label}</span>
}

function SkeletonRows({ count = 4 }: { count?: number }) {
  return <div className="skeleton-list">{Array.from({ length: count }, (_, index) => <span key={index} />)}</div>
}

export function Dashboard({ strategies, loading, onNavigate, onOpenStrategy }: {
  strategies: StrategySummary[]
  loading: boolean
  onNavigate: (page: PageKey) => void
  onOpenStrategy: (id: string) => void
}) {
  const signalCount = strategies.reduce((sum, item) => sum + (item.signalCount ?? 0), 0)
  const trainedCount = strategies.reduce((sum, item) => sum + item.trainedCount, 0)
  const readyCount = strategies.filter((item) => item.status === 'ready').length

  return (
    <div className="page-stack dashboard-page">
      <section className="hero-workspace-card">
        <div>
          <span className="hero-kicker"><Sparkles size={14} />策略研究闭环</span>
          <h2>验证机械策略，训练你自己的判断。</h2>
          <p>先用历史数据建立基准，再隐藏未来走势做盲测。系统会同时记录买对、买错、成功避险和错过机会。</p>
          <div className="hero-actions">
            <button className="primary-action" type="button" onClick={() => onNavigate('training')}><Play size={15} />开始一次盲测训练</button>
            <button className="secondary-action" type="button" onClick={() => onNavigate('strategies')}>查看策略目录<ArrowRight size={15} /></button>
          </div>
        </div>
        <div className="workflow-visual" aria-label="策略工作流">
          <div><span>01</span><i><Target size={18} /></i><strong>定义策略</strong><small>规则可追溯</small></div>
          <b />
          <div><span>02</span><i><FlaskConical size={18} /></i><strong>历史验证</strong><small>建立机械基准</small></div>
          <b />
          <div><span>03</span><i><BrainCircuit size={18} /></i><strong>盲测决策</strong><small>训练真实判断</small></div>
        </div>
      </section>

      <section className="metric-grid dashboard-metrics">
        <MetricCard icon={Target} label="策略总数" value={loading ? '…' : number(strategies.length)} note={`${readyCount} 个可直接研究`} />
        <MetricCard icon={BarChart3} label="历史信号" value={loading ? '…' : signalCount ? number(signalCount) : '—'} note="来自已接入策略" />
        <MetricCard icon={BrainCircuit} label="已训练样本" value={loading ? '…' : trainedCount ? number(trainedCount) : '0'} note="你的锁定判断" />
        <MetricCard icon={ShieldCheck} label="训练模式" value="未来隔离" note="默认隐藏股票身份" accent />
      </section>

      <div className="dashboard-grid">
        <section className="product-card strategy-overview-card">
          <div className="card-header">
            <div><span className="card-eyebrow">STRATEGY LIBRARY</span><h2>策略研究进度</h2><p>从回测基准进入人工盲测。</p></div>
            <button type="button" className="text-button" onClick={() => onNavigate('strategies')}>全部策略<ArrowRight size={14} /></button>
          </div>
          {loading ? <SkeletonRows /> : strategies.length ? (
            <div className="compact-strategy-list">
              {strategies.slice(0, 5).map((strategy) => (
                <button type="button" key={strategy.id} onClick={() => onOpenStrategy(strategy.id)}>
                  <div className="strategy-monogram">{strategy.shortName.slice(0, 2)}</div>
                  <span><strong>{strategy.name}</strong><small>{strategy.description}</small></span>
                  <div className="strategy-progress"><small>训练样本</small><b>{strategy.trainedCount}</b></div>
                  <div className="strategy-progress"><small>历史信号</small><b>{number(strategy.signalCount)}</b></div>
                  <StatusPill status={strategy.status} />
                  <ArrowRight size={15} />
                </button>
              ))}
            </div>
          ) : <EmptyState title="还没有可用策略" description="后端策略目录准备完成后会自动显示在这里。" />}
        </section>

        <aside className="product-card next-step-card">
          <div className="card-header"><div><span className="card-eyebrow">NEXT STEP</span><h2>推荐工作流</h2></div></div>
          <ol className="next-step-list">
            <li className={strategies.length ? 'done' : 'active'}><i>{strategies.length ? <Check size={14} /> : '1'}</i><span><b>选择策略</b><small>确认规则与适用场景</small></span></li>
            <li className="active"><i>2</i><span><b>建立回测基准</b><small>确认胜率、分布与失败案例</small></span></li>
            <li><i>3</i><span><b>完成30次盲测</b><small>比较人工判断和机械策略</small></span></li>
            <li><i>4</i><span><b>复盘错误类型</b><small>沉淀自己的否决清单</small></span></li>
          </ol>
          <button className="secondary-action full" type="button" onClick={() => onNavigate('backtest')}>进入回测实验室<ArrowRight size={15} /></button>
        </aside>
      </div>
    </div>
  )
}

function MetricCard({ icon: Icon, label, value, note, accent }: {
  icon: typeof Target
  label: string
  value: string
  note: string
  accent?: boolean
}) {
  return <article className={`metric-card ${accent ? 'accent' : ''}`}><i><Icon size={17} /></i><span>{label}</span><strong>{value}</strong><small>{note}</small></article>
}

export function StrategyCenter({ strategies, loading, onOpenStrategy, onRefresh }: {
  strategies: StrategySummary[]
  loading: boolean
  onOpenStrategy: (id: string) => void
  onRefresh: () => void
}) {
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<'all' | StrategySummary['status']>('all')
  const visible = strategies.filter((strategy) => {
    const matchesQuery = !query || `${strategy.name}${strategy.shortName}${strategy.description}`.toLowerCase().includes(query.toLowerCase())
    return matchesQuery && (status === 'all' || strategy.status === status)
  })

  return (
    <div className="page-stack">
      <section className="section-toolbar">
        <div className="segmented-control">
          {(['all', 'ready', 'draft', 'archived'] as const).map((value) => <button type="button" key={value} className={status === value ? 'active' : ''} onClick={() => setStatus(value)}>{value === 'all' ? '全部策略' : value === 'ready' ? '可用' : value === 'draft' ? '整理中' : '已归档'}</button>)}
        </div>
        <div className="toolbar-actions">
          <label className="table-search"><Search size={15} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索策略名称或描述" /></label>
          <button type="button" className="icon-text-button" onClick={onRefresh}><RefreshCw size={15} />刷新</button>
        </div>
      </section>

      <section className="product-card data-card">
        <div className="card-header">
          <div><span className="card-eyebrow">RESEARCH CATALOG</span><h2>策略目录</h2><p>每个策略共享统一的规则、回测、训练和案例入口。</p></div>
          <span className="result-count">{loading ? '载入中' : `${visible.length} 个策略`}</span>
        </div>
        {loading ? <SkeletonRows count={5} /> : visible.length ? (
          <div className="product-table-wrap">
            <table className="product-table strategy-table">
              <thead><tr><th>策略</th><th>状态</th><th>回测区间</th><th>历史信号</th><th>主要周期</th><th>已训练</th><th aria-label="操作" /></tr></thead>
              <tbody>{visible.map((strategy) => (
                <tr key={strategy.id} onClick={() => onOpenStrategy(strategy.id)}>
                  <td><div className="table-strategy-name"><i>{strategy.shortName.slice(0, 2)}</i><span><b>{strategy.name}</b><small>{strategy.description}</small></span></div></td>
                  <td><StatusPill status={strategy.status} /></td>
                  <td className="mono">{strategy.period.start && strategy.period.end ? `${strategy.period.start} — ${strategy.period.end}` : '—'}</td>
                  <td className="mono strong">{number(strategy.signalCount)}</td>
                  <td>{strategy.primaryHorizonLabel || '—'}</td>
                  <td><span className="training-count"><BrainCircuit size={13} />{strategy.trainedCount}</span></td>
                  <td><button type="button" className="row-action" onClick={(event) => { event.stopPropagation(); onOpenStrategy(strategy.id) }}>查看<ArrowRight size={14} /></button></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <EmptyState title="没有符合条件的策略" description="尝试清除搜索词或切换状态筛选。" action={<button type="button" className="secondary-action" onClick={() => { setQuery(''); setStatus('all') }}>清除筛选</button>} />}
      </section>
    </div>
  )
}

export function StrategyDetailPage({ strategyId, summary, onBack, onNavigate }: {
  strategyId: string
  summary: StrategySummary | null
  onBack: () => void
  onNavigate: (page: PageKey) => void
}) {
  const [detail, setDetail] = useState<StrategyDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [activeTab, setActiveTab] = useState<'overview' | 'parameters' | 'backtest' | 'training' | 'signals' | 'compare'>('overview')
  const [latestRun, setLatestRun] = useState<BacktestRun | null>(null)
  const [trainingSummary, setTrainingSummary] = useState<TrainingSummary | null>(null)

  useEffect(() => {
    setLoading(true)
    fetchStrategyDetail(strategyId).then((next) => {
      setDetail(next)
      if (next?.trainingSummary) setTrainingSummary(next.trainingSummary)
    }).finally(() => setLoading(false))
  }, [strategyId])

  useEffect(() => {
    const runId = window.localStorage.getItem(`alpha-replay.latest-backtest.${strategyId}`)
    const sessionId = window.localStorage.getItem(`alpha-replay.latest-training.${strategyId}`)
    if (runId) fetchBacktest(runId).then(setLatestRun)
    if (sessionId) fetchTrainingSummary(sessionId).then(setTrainingSummary)
  }, [strategyId])

  const strategy = detail ?? summary
  if (loading) return <div className="product-card detail-loading"><LoaderCircle className="spin" size={22} />正在载入策略定义</div>
  if (!strategy) return <EmptyState icon={TriangleAlert} title="无法读取策略" description="策略接口尚未返回该策略的定义。" action={<button className="secondary-action" type="button" onClick={onBack}><ArrowLeft size={14} />返回策略中心</button>} />

  const backtest = detail?.backtestSummary
  return (
    <div className="page-stack strategy-detail-page">
      <div className="detail-nav"><button type="button" onClick={onBack}><ArrowLeft size={15} />返回策略中心</button><span>策略版本 <b>当前</b></span></div>
      <section className="strategy-detail-hero product-card">
        <div className="strategy-detail-main">
          <div className="strategy-icon-large"><Target size={23} /></div>
          <div><div className="detail-title-row"><h2>{strategy.name}</h2><StatusPill status={strategy.status} /></div><p>{strategy.description}</p><div className="detail-meta"><span><CalendarRange size={14} />{strategy.period.start && strategy.period.end ? `${strategy.period.start} 至 ${strategy.period.end}` : '回测区间待运行'}</span><span><BarChart3 size={14} />{number(strategy.signalCount)} 个历史信号</span><span><BrainCircuit size={14} />{strategy.trainedCount} 次盲测</span></div></div>
        </div>
        <div className="detail-actions"><button type="button" className="secondary-action" onClick={() => onNavigate('backtest')}><FlaskConical size={15} />运行新回测</button><button type="button" className="primary-action" onClick={() => onNavigate('training')}><Play size={15} />开始盲测</button></div>
      </section>
      <nav className="strategy-detail-tabs" aria-label="策略详情">
        {([
          ['overview', '概览'], ['parameters', '参数'], ['backtest', '回测'], ['training', '训练'], ['signals', '历史信号'], ['compare', '人工 vs 机械'],
        ] as const).map(([key, label]) => <button type="button" key={key} className={activeTab === key ? 'active' : ''} onClick={() => setActiveTab(key)}>{label}</button>)}
      </nav>

      {activeTab === 'overview' && <>
        <section className="metric-grid strategy-result-grid">
          <MetricCard icon={BarChart3} label="样本数量" value={number((latestRun?.summary ?? backtest)?.samples)} note={(latestRun?.summary ?? backtest) ? `${(latestRun?.summary ?? backtest)!.stocks} 只股票` : '运行回测后生成'} />
          <MetricCard icon={BadgeCheck} label="机械胜率" value={plainPercent((latestRun?.summary ?? backtest)?.winRatePct)} note={strategy.primaryHorizonLabel || '主要持有周期'} />
          <MetricCard icon={LineChart} label="平均收益" value={percent((latestRun?.summary ?? backtest)?.meanReturnPct)} note={`中位数 ${percent((latestRun?.summary ?? backtest)?.medianReturnPct)}`} />
          <MetricCard icon={Gauge} label="盈亏因子" value={number((latestRun?.summary ?? backtest)?.profitFactor)} note="盈利总额 / 亏损总额" />
        </section>
        <section className="product-card rules-card"><div className="card-header"><div><span className="card-eyebrow">ENTRY RULES</span><h2>策略规则</h2><p>回测和训练使用同一份条件定义。</p></div></div>{detail?.rules.length ? <ol className="rule-list">{detail.rules.map((rule, index) => <li key={`${rule}-${index}`}><i>{index + 1}</i><span>{rule}</span></li>)}</ol> : <EmptyState title="规则正在整理" description="策略详情接口尚未返回规则文本。" />}</section>
      </>}

      {activeTab === 'parameters' && <section className="product-card parameter-card standalone"><div className="card-header"><div><span className="card-eyebrow">PARAMETERS</span><h2>默认参数</h2><p>新回测和训练会从这些默认值开始。</p></div></div>{strategy.defaultParameters.length ? <dl>{strategy.defaultParameters.map((parameter) => <div key={parameter.key}><dt>{parameter.label}</dt><dd>{String(parameter.default)}</dd></div>)}</dl> : <EmptyState title="固定规则策略" description="当前版本没有可调参数。" />}{detail?.availableHorizons.length ? <div className="horizon-list"><span>可评估周期</span><div>{detail.availableHorizons.map((day) => <b key={day}>{day}日</b>)}</div></div> : null}</section>}

      {activeTab === 'backtest' && <section className="product-card tab-content-card">{(latestRun?.summary ?? backtest) ? <><div className="card-header"><div><span className="card-eyebrow">LATEST BACKTEST</span><h2>最近回测基准</h2></div><button className="primary-action" type="button" onClick={() => onNavigate('backtest')}><FlaskConical size={14} />运行新回测</button></div><div className="metric-grid embedded-metrics"><MetricCard icon={BarChart3} label="样本" value={number((latestRun?.summary ?? backtest)?.samples)} note="真实历史信号" /><MetricCard icon={BadgeCheck} label="胜率" value={plainPercent((latestRun?.summary ?? backtest)?.winRatePct)} note={strategy.primaryHorizonLabel} /><MetricCard icon={TrendingUp} label="最佳" value={percent((latestRun?.summary ?? backtest)?.bestReturnPct)} note="单个样本" /><MetricCard icon={TrendingDown} label="最差" value={percent((latestRun?.summary ?? backtest)?.worstReturnPct)} note="单个样本" /></div></> : <EmptyState icon={FlaskConical} title="还没有回测结果" description="运行第一版机械回测，建立训练对照基准。" action={<button className="primary-action" type="button" onClick={() => onNavigate('backtest')}>运行回测</button>} />}</section>}

      {activeTab === 'training' && <section className="product-card tab-content-card">{trainingSummary ? <><div className="card-header"><div><span className="card-eyebrow">TRAINING SUMMARY</span><h2>最近训练表现</h2></div><button className="primary-action" type="button" onClick={() => onNavigate('training')}><Play size={14} />继续训练</button></div><div className="metric-grid embedded-metrics"><MetricCard icon={BrainCircuit} label="已判断" value={number(trainingSummary.decided)} note={`${trainingSummary.bought} 买入 / ${trainingSummary.skipped} 放弃`} /><MetricCard icon={BadgeCheck} label="判断准确率" value={plainPercent(trainingSummary.decisionAccuracyPct)} note="四象限分类" /><MetricCard icon={TrendingUp} label="买入胜率" value={plainPercent(trainingSummary.buyWinRatePct)} note="人工选择样本" /><MetricCard icon={ShieldCheck} label="避险率" value={plainPercent(trainingSummary.avoidRatePct)} note="放弃后下跌" /></div></> : <EmptyState icon={BrainCircuit} title="还没有训练记录" description="完成一次盲测后，这里会显示真实判断统计。" action={<button className="primary-action" type="button" onClick={() => onNavigate('training')}>开始训练</button>} />}</section>}

      {activeTab === 'signals' && <section className="product-card data-card"><div className="card-header"><div><span className="card-eyebrow">HISTORICAL SIGNALS</span><h2>最近回测的历史信号</h2></div>{latestRun && <span className="result-count">共 {latestRun.signals.total} 条</span>}</div>{latestRun?.signals.items.length ? <div className="product-table-wrap"><table className="product-table"><thead><tr><th>日期</th><th>股票</th><th>买入价</th><th>收益</th></tr></thead><tbody>{latestRun.signals.items.map((signal) => <tr key={signal.sampleId}><td className="mono">{signal.signalDate}</td><td><b>{signal.symbol}</b><small>{signal.name ?? '—'}</small></td><td className="mono">¥{signal.entryPrice.toFixed(2)}</td><td className={metricTone(signal.outcomeReturnPct)}>{percent(signal.outcomeReturnPct)}</td></tr>)}</tbody></table></div> : <EmptyState title="没有可展示的信号明细" description="从回测实验室运行一次回测后，会保存最近结果并在这里展示。" action={<button className="primary-action" type="button" onClick={() => onNavigate('backtest')}>运行回测</button>} />}</section>}

      {activeTab === 'compare' && <section className="product-card tab-content-card"><div className="card-header"><div><span className="card-eyebrow">HUMAN VS MECHANICAL</span><h2>人工判断与机械策略</h2><p>只比较同一策略下已锁定的真实训练判断。</p></div></div>{trainingSummary && (latestRun?.summary ?? backtest) ? <div className="compare-grid"><div><span>机械策略</span><strong>{plainPercent((latestRun?.summary ?? backtest)?.winRatePct)}</strong><small>全部信号胜率</small></div><b>VS</b><div><span>人工筛选</span><strong>{plainPercent(trainingSummary.buyWinRatePct)}</strong><small>你选择买入的胜率</small></div><div className="comparison-note"><BadgeCheck size={16} /><span>判断准确率 <b>{plainPercent(trainingSummary.decisionAccuracyPct)}</b> · 成功避险率 <b>{plainPercent(trainingSummary.avoidRatePct)}</b></span></div></div> : <EmptyState title="需要回测与训练两组真实数据" description="先运行机械回测，再完成盲测训练，系统才会进行有效对比。" />}</section>}
    </div>
  )
}

export function BacktestLab({ strategies, loading, initialStrategyId }: { strategies: StrategySummary[]; loading: boolean; initialStrategyId?: string | null }) {
  const [strategyId, setStrategyId] = useState(initialStrategyId ?? '')
  const [detail, setDetail] = useState<StrategyDetail | null>(null)
  const [startDate, setStartDate] = useState('2006-01-01')
  const [endDate, setEndDate] = useState('2026-07-31')
  const [parameters, setParameters] = useState<Record<string, string | number | boolean>>({})
  const [run, setRun] = useState<BacktestRun | null>(null)
  const [running, setRunning] = useState(false)
  const [message, setMessage] = useState('')

  useEffect(() => {
    if (initialStrategyId && strategies.some((item) => item.id === initialStrategyId)) setStrategyId(initialStrategyId)
    else if (!strategyId && strategies[0]) setStrategyId(strategies[0].id)
  }, [initialStrategyId, strategies, strategyId])

  useEffect(() => {
    if (!strategyId) return
    fetchStrategyDetail(strategyId).then((nextDetail) => {
      setDetail(nextDetail)
      setParameters(Object.fromEntries((nextDetail?.defaultParameters ?? []).map((item) => [item.key, item.default])))
    })
  }, [strategyId])

  const executeBacktest = async () => {
    if (!strategyId) return
    setRunning(true)
    setMessage('')
    setRun(null)
    const result = await createBacktest({ strategyId, startDate, endDate, parameters, page: 1, pageSize: 50 })
    if (result) {
      setRun(result)
      window.localStorage.setItem(`alpha-replay.latest-backtest.${strategyId}`, result.runId)
    }
    else setMessage('回测服务暂时不可用，请确认后端数据服务已经启动。')
    setRunning(false)
  }

  return (
    <div className="backtest-layout">
      <aside className="product-card backtest-config">
        <div className="card-header"><div><span className="card-eyebrow">EXPERIMENT SETUP</span><h2>实验设置</h2><p>所有参数会随结果一起保存。</p></div></div>
        <label className="product-field"><span>选择策略</span><div className="field-select"><select disabled={loading} value={strategyId} onChange={(event) => setStrategyId(event.target.value)}>{strategies.map((strategy) => <option key={strategy.id} value={strategy.id}>{strategy.name}</option>)}</select><ChevronDown size={14} /></div></label>
        <div className="field-row">
          <label className="product-field"><span>开始日期</span><input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} /></label>
          <label className="product-field"><span>结束日期</span><input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} /></label>
        </div>
        <div className="config-divider"><span>策略参数</span></div>
        {detail?.defaultParameters.length ? detail.defaultParameters.map((parameter) => <ParameterField key={parameter.key} parameter={parameter} value={parameters[parameter.key] ?? parameter.default} onChange={(value) => setParameters((current) => ({ ...current, [parameter.key]: value }))} />) : <p className="config-note"><LockKeyhole size={14} />当前策略使用固定规则，没有额外参数。</p>}
        <div className="backtest-integrity"><ShieldCheck size={15} /><span><b>收盘确认 · T+1退出</b><small>入场不读未来数据，退出从下一交易日逐日检查</small></span></div>
        <button className="primary-action full run-backtest" type="button" onClick={executeBacktest} disabled={!strategyId || running}>{running ? <LoaderCircle className="spin" size={16} /> : <Play size={15} />}{running ? '正在运行回测…' : '运行回测'}</button>
      </aside>

      <div className="backtest-results">
        {!run ? (
          <section className="product-card backtest-waiting">
            {running ? <EmptyState icon={LoaderCircle} title="正在计算历史信号" description="回测完成后会显示收益分布、年度表现和全部信号。" /> : <EmptyState icon={FlaskConical} title="配置并运行一次回测" description={message || '选择策略和日期范围。结果来自后端真实历史数据，不使用演示数字。'} />}
          </section>
        ) : (
          <>
            <section className="metric-grid backtest-metric-grid">
              <MetricCard icon={BarChart3} label="样本数" value={number(run.summary.samples)} note={`${run.summary.stocks} 只股票`} />
              <MetricCard icon={BadgeCheck} label="胜率" value={plainPercent(run.summary.winRatePct)} note={run.summary.evaluationLabel || '收益大于0的样本'} />
              <MetricCard icon={TrendingUp} label="平均收益" value={percent(run.summary.meanReturnPct)} note={`${run.summary.evaluationLabel || '当前口径'} · 中位数 ${percent(run.summary.medianReturnPct)}`} />
              <MetricCard icon={Gauge} label="盈亏因子" value={number(run.summary.profitFactor)} note="收益风险质量" />
            </section>
            <section className="product-card result-range-card">
              <div><span>最佳样本</span><strong className={metricTone(run.summary.bestReturnPct)}>{percent(run.summary.bestReturnPct)}</strong></div><i /><div><span>最差样本</span><strong className={metricTone(run.summary.worstReturnPct)}>{percent(run.summary.worstReturnPct)}</strong></div><i /><div><span>运行编号</span><strong className="mono compact-value">{run.runId}</strong></div>
            </section>
            <section className="product-card data-card">
              <div className="card-header"><div><span className="card-eyebrow">SIGNALS</span><h2>历史信号</h2><p>本页显示前 {run.signals.pageSize} 条，共 {run.signals.total} 条。</p></div></div>
              {run.signals.items.length ? <div className="product-table-wrap"><table className="product-table"><thead><tr><th>信号日期</th><th>股票</th><th>买入价</th><th>策略收益</th><th>退出</th><th>信号指标</th></tr></thead><tbody>{run.signals.items.map((signal) => <tr key={signal.sampleId}><td className="mono">{signal.signalDate}</td><td><b>{signal.symbol}</b><small>{signal.name ?? '—'}</small></td><td className="mono">¥{signal.entryPrice.toFixed(2)}</td><td><strong className={metricTone(signal.outcomeReturnPct)}>{percent(signal.outcomeReturnPct)}</strong></td><td><b>{signal.exitReason ?? run.summary.evaluationLabel ?? '—'}</b><small>{signal.exitDate ?? '—'}{signal.holdingDays ? ` · ${signal.holdingDays}日` : ''}</small></td><td><div className="metric-chips">{Object.entries(signal.metrics).slice(0, 3).map(([key, value]) => <span key={key}>{key} <b>{String(value)}</b></span>)}</div></td></tr>)}</tbody></table></div> : <EmptyState title="这组参数没有产生信号" description="修改日期范围或策略参数后再运行。" />}
            </section>
          </>
        )}
      </div>
    </div>
  )
}

function ParameterField({ parameter, value, onChange }: { parameter: StrategyParameter; value: string | number | boolean; onChange: (value: string | number | boolean) => void }) {
  if (parameter.type === 'boolean') return <label className="toggle-field"><span><b>{parameter.label}</b><small>点击切换该项策略规则</small></span><input type="checkbox" checked={Boolean(value)} onChange={(event) => onChange(event.target.checked)} /><i /></label>
  if (parameter.type === 'select') return <label className="product-field"><span>{parameter.label}</span><div className="field-select"><select value={String(value)} onChange={(event) => onChange(event.target.value)}>{parameter.options?.map((option) => <option key={String(option.value)} value={String(option.value)}>{option.label}</option>)}</select><ChevronDown size={14} /></div></label>
  const numeric = parameter.type === 'number' || parameter.type === 'integer'
  return <label className="product-field"><span>{parameter.label}</span><input type={numeric ? 'number' : 'text'} min={parameter.min} max={parameter.max} step={parameter.type === 'integer' ? 1 : undefined} value={String(value)} onChange={(event) => onChange(numeric ? Number(event.target.value) : event.target.value)} /></label>
}

const DECISION_REASONS = ['估值合理', '业绩稳定', '现金流健康', '行业景气', '形态清晰', '量价配合', '大盘环境正常', '暂无明显利空']

export function TrainingLab({ strategies, loading, initialStrategyId }: { strategies: StrategySummary[]; loading: boolean; initialStrategyId?: string | null }) {
  const [strategyId, setStrategyId] = useState(initialStrategyId ?? '')
  const [mode, setMode] = useState<'random' | 'chronological'>('random')
  const [sessionId, setSessionId] = useState('')
  const [sample, setSample] = useState<TrainingSample | null>(null)
  const [outcome, setOutcome] = useState<TrainingOutcome | null>(null)
  const [summary, setSummary] = useState<TrainingSummary | null>(null)
  const [starting, setStarting] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [decision, setDecision] = useState<'buy' | 'skip'>('buy')
  const [confidence, setConfidence] = useState(3)
  const [positionPct, setPositionPct] = useState(10)
  const [reasons, setReasons] = useState<string[]>([])
  const [riskNote, setRiskNote] = useState('')
  const [note, setNote] = useState('')
  const [identityRevealed, setIdentityRevealed] = useState(false)
  const [message, setMessage] = useState('')

  useEffect(() => {
    if (initialStrategyId && strategies.some((item) => item.id === initialStrategyId)) setStrategyId(initialStrategyId)
    else if (!strategyId && strategies[0]) setStrategyId(strategies[0].id)
  }, [initialStrategyId, strategies, strategyId])

  const selectedStrategy = strategies.find((item) => item.id === strategyId)

  const startSession = async () => {
    if (!strategyId) return
    setStarting(true)
    setMessage('')
    const session = await createTrainingSession({ strategyId, mode })
    const id = session?.sessionId ?? session?.id
    if (typeof id === 'string' && id) {
      setSessionId(id)
      window.localStorage.setItem(`alpha-replay.latest-training.${strategyId}`, id)
      const nextSample = await fetchTrainingSample(id, false)
      setSample(nextSample)
      if (!nextSample) setMessage('训练会话已创建，但暂时无法读取第一个样本。')
    } else setMessage('训练服务暂时不可用，请确认历史信号已经准备完成。')
    setStarting(false)
  }

  const revealIdentity = async () => {
    if (!sessionId || !outcome) return
    const revealed = await fetchTrainingSample(sessionId, true)
    if (revealed) {
      setSample(revealed)
      setIdentityRevealed(true)
    } else setMessage('身份暂时无法揭示，请稍后重试。')
  }

  const lockDecision = async () => {
    if (!sessionId || !sample) return
    setSubmitting(true)
    setMessage('')
    const result = await submitTrainingDecision(sessionId, {
      sampleId: sample.sample.sampleId,
      decision,
      confidence,
      reasons,
      riskNote: riskNote || undefined,
      note: note || undefined,
      positionPct: decision === 'buy' ? positionPct : undefined,
    })
    if (result) {
      const nextOutcome = await fetchTrainingOutcome(sessionId)
      setOutcome(nextOutcome)
      setSummary(await fetchTrainingSummary(sessionId))
      if (!nextOutcome) setMessage('判断已锁定，但暂时无法读取结果。')
    } else setMessage('判断未能保存，请稍后重试。')
    setSubmitting(false)
  }

  const advance = async () => {
    if (!sessionId) return
    setSubmitting(true)
    const next = await advanceTrainingSession(sessionId) ?? await fetchTrainingSample(sessionId, false)
    if (next) {
      setSample(next)
      setOutcome(null)
      setReasons([])
      setRiskNote('')
      setNote('')
      setConfidence(3)
      setDecision('buy')
      setIdentityRevealed(false)
      setMessage('')
    } else setMessage('训练已经完成，或没有更多可用样本。')
    setSubmitting(false)
  }

  if (!sample) return (
    <div className="training-start-layout">
      <section className="product-card training-intro">
        <div className="training-shield"><BrainCircuit size={30} /></div>
        <span className="card-eyebrow">BLIND DECISION TRAINING</span>
        <h2>站在信号当天，先判断，再看答案。</h2>
        <p>系统只展示信号日及以前的数据。你需要先选择买入或放弃，填写信心和理由，锁定后才能看到后续结果。</p>
        <div className="training-principles"><span><LockKeyhole size={16} /><b>未来走势隐藏</b></span><span><EyeOff size={16} /><b>股票身份默认隐藏</b></span><span><BookOpenCheck size={16} /><b>判断永久记录</b></span></div>
      </section>
      <aside className="product-card training-setup">
        <div className="card-header"><div><span className="card-eyebrow">NEW SESSION</span><h2>新建训练</h2><p>每个策略独立统计表现。</p></div></div>
        <label className="product-field"><span>训练策略</span><div className="field-select"><select disabled={loading} value={strategyId} onChange={(event) => setStrategyId(event.target.value)}>{strategies.map((strategy) => <option key={strategy.id} value={strategy.id}>{strategy.name}</option>)}</select><ChevronDown size={14} /></div></label>
        <label className="product-field"><span>抽样方式</span><div className="field-select"><select value={mode} onChange={(event) => setMode(event.target.value as typeof mode)}><option value="random">随机抽样（推荐）</option><option value="chronological">按时间顺序</option></select><ChevronDown size={14} /></div></label>
        <div className="session-preview"><span><Target size={15} />当前策略</span><strong>{selectedStrategy?.name ?? '等待策略目录'}</strong><small>{selectedStrategy?.signalCount ? `${selectedStrategy.signalCount.toLocaleString()} 个历史信号可用于抽样` : '历史信号数量以训练接口为准'}</small></div>
        {message && <div className="inline-message warning"><TriangleAlert size={15} />{message}</div>}
        <button type="button" className="primary-action full" disabled={!strategyId || starting} onClick={startSession}>{starting ? <LoaderCircle className="spin" size={16} /> : <Play size={15} />}{starting ? '正在准备样本…' : '开始训练'}</button>
      </aside>
    </div>
  )

  const current = sample.sample
  const progress = sample.total ? sample.index / sample.total * 100 : 0
  return (
    <div className="training-workbench">
      <section className="training-session-bar">
        <div><span>训练策略</span><strong>{selectedStrategy?.name ?? strategyId}</strong></div>
        <div className="training-progress"><span><b>样本 {sample.index}</b> / {sample.total}</span><i><b style={{ width: `${Math.min(100, progress)}%` }} /></i></div>
        <button type="button" disabled={!outcome} title={outcome ? '揭示股票身份' : '锁定判断后才能揭示身份'} className={identityRevealed || current.identityRevealed ? 'revealed' : ''} onClick={revealIdentity}>{identityRevealed || current.identityRevealed ? <Eye size={15} /> : <EyeOff size={15} />}{identityRevealed || current.identityRevealed ? `${current.symbol ?? ''} ${current.name ?? ''}` : outcome ? '揭示股票身份' : '锁定后可揭示'}</button>
      </section>

      <div className="training-main-grid">
        <section className="product-card training-chart-card">
          <div className="training-quote-bar"><div><span>匿名历史样本</span><strong>{current.entryPrice.toFixed(2)}</strong><small>信号日收盘价</small></div><div><span>信号日期</span><strong>{current.signalDate}</strong><small>此日期之后的走势已隔离</small></div><div className="blind-seal"><LockKeyhole size={15} />未来行情隔离中</div></div>
          <div className="training-chart-wrap"><TradingChart bars={current.bars} trades={[]} scopeKey={`training-${current.sampleId}`} /></div>
          <div className="training-chart-footer"><span><ShieldCheck size={14} />图表仅包含信号日及之前的数据</span><span>使用右上角 − / + 缩放</span></div>
        </section>

        <aside className="product-card decision-card">
          <div className="card-header"><div><span className="card-eyebrow">YOUR DECISION</span><h2>{outcome ? '本次判断结果' : '锁定你的判断'}</h2></div>{outcome ? <CheckCircle2 size={19} className="success-icon" /> : <LockKeyhole size={17} />}</div>
          {!outcome ? (
            <>
              <div className="decision-switch"><button type="button" className={decision === 'buy' ? 'active buy' : ''} onClick={() => setDecision('buy')}><TrendingUp size={17} />买入</button><button type="button" className={decision === 'skip' ? 'active skip' : ''} onClick={() => setDecision('skip')}><X size={17} />放弃</button></div>
              {decision === 'buy' && <label className="position-slider"><span>计划仓位<b>{positionPct}%</b></span><input type="range" min="5" max="100" step="5" value={positionPct} onChange={(event) => setPositionPct(Number(event.target.value))} /><div><small>轻仓 5%</small><small>满仓 100%</small></div></label>}
              <div className="confidence-field"><span>判断信心</span><div>{[1, 2, 3, 4, 5].map((level) => <button type="button" key={level} className={confidence === level ? 'active' : ''} onClick={() => setConfidence(level)}>{level}</button>)}</div><small>{confidence <= 2 ? '把握较低' : confidence === 3 ? '中性判断' : '把握较高'}</small></div>
              <div className="reason-field"><span>判断依据（可多选）</span><div>{DECISION_REASONS.map((reason) => <button type="button" key={reason} className={reasons.includes(reason) ? 'active' : ''} onClick={() => setReasons((currentReasons) => currentReasons.includes(reason) ? currentReasons.filter((item) => item !== reason) : [...currentReasons, reason])}>{reasons.includes(reason) && <Check size={12} />}{reason}</button>)}</div></div>
              <label className="decision-textarea"><span>主要风险</span><textarea value={riskNote} onChange={(event) => setRiskNote(event.target.value)} placeholder="当时最担心什么？" /></label>
              <label className="decision-textarea"><span>决策备注</span><textarea value={note} onChange={(event) => setNote(event.target.value)} placeholder="写下当时的判断，答案揭晓后不可修改。" /></label>
              {message && <div className="inline-message warning"><TriangleAlert size={14} />{message}</div>}
              <button type="button" className="primary-action full lock-decision" disabled={submitting} onClick={lockDecision}>{submitting ? <LoaderCircle className="spin" size={16} /> : <LockKeyhole size={15} />}锁定判断并揭晓</button>
            </>
          ) : (
            <div className="outcome-panel">
              <div className={`outcome-hero ${metricTone(outcome.outcomeReturnPct)}`}><span>{outcome.outcomeLabel}</span><strong>{percent(outcome.outcomeReturnPct)}</strong><small>{OUTCOME_LABELS[outcome.classification] ?? outcome.classification}</small></div>
              <dl><div><dt>你的判断</dt><dd className={decision === 'buy' ? 'buy' : 'skip'}>{decision === 'buy' ? '买入' : '放弃'}</dd></div><div><dt>退出日期</dt><dd>{outcome.exitDate ?? '—'}</dd></div><div><dt>退出价格</dt><dd>{outcome.exitPrice == null ? '—' : `¥${outcome.exitPrice.toFixed(2)}`}</dd></div><div><dt>判断信心</dt><dd>{confidence} / 5</dd></div></dl>
              {summary && <div className="session-stats"><span><b>{summary.decided}</b>已判断</span><span><b>{plainPercent(summary.decisionAccuracyPct)}</b>判断准确率</span><span><b>{plainPercent(summary.buyWinRatePct)}</b>买入胜率</span></div>}
              <button type="button" className="primary-action full" disabled={submitting} onClick={advance}>{submitting ? <LoaderCircle className="spin" size={16} /> : <SkipForward size={16} />}下一个样本</button>
            </div>
          )}
        </aside>
      </div>

      <section className="product-card signal-context-card">
        <div className="card-header"><div><span className="card-eyebrow">SIGNAL CONTEXT</span><h2>信号当时的信息</h2><p>这里只显示可由历史数据在当时计算出的指标。</p></div></div>
        <div className="signal-metric-grid">{Object.entries(current.signalMetrics).length ? Object.entries(current.signalMetrics).map(([key, value]) => <div key={key}><span>{key}</span><strong>{value == null ? '—' : String(value)}</strong></div>) : <EmptyState title="暂无信号指标" description="样本服务尚未返回该信号的计算指标。" />}</div>
      </section>
    </div>
  )
}

export function ReviewCenter({ onNavigate }: { onNavigate: (page: PageKey) => void }) {
  const [review, setReview] = useState<ReviewSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  useEffect(() => {
    fetchReviewSummary().then(setReview).catch((reason: Error) => setError(reason.message)).finally(() => setLoading(false))
  }, [])
  const statistics = review?.trading
  return (
    <div className="page-stack review-page">
      <section className="review-hero product-card">
        <div><span className="card-eyebrow">DECISION REVIEW</span><h2>收益告诉你结果，复盘解释为什么。</h2><p>自由回放中的交易日志已经完整保存。训练统计会进一步把结果分成买对、买错、成功避险和错过机会。</p></div>
        <button type="button" className="primary-action" onClick={() => onNavigate('replay')}><History size={15} />查看模拟交易日志</button>
      </section>
      {loading ? <section className="product-card"><SkeletonRows count={4} /></section> : error ? <section className="product-card"><EmptyState icon={TriangleAlert} title="无法读取交易账本" description={error} /></section> : review && statistics ? <>
        <section className="metric-grid review-metrics">
          <MetricCard icon={WalletCards} label="账户权益" value={`¥${review.account.equity.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}`} note={`持仓市值 ¥${review.account.market_value.toLocaleString('zh-CN', { maximumFractionDigits: 0 })}`} />
          <MetricCard icon={BarChart3} label="已实现盈亏" value={`¥${statistics.realizedPnl.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}`} note={`${statistics.sellTrades} 次卖出`} />
          <MetricCard icon={BadgeCheck} label="交易胜率" value={plainPercent(statistics.winRatePct)} note={`${statistics.totalTrades} 笔真实模拟记录`} />
          <MetricCard icon={TrendingDown} label="最大回撤" value={plainPercent(statistics.maximumDrawdownPct)} note={`累计费用 ¥${statistics.totalFees.toFixed(2)}`} />
        </section>
        <div className="review-module-grid">
          <section className="product-card review-module"><i><Gauge size={19} /></i><h3>盈亏质量</h3><p>平均盈利 {statistics.averageWin == null ? '—' : `¥${statistics.averageWin.toFixed(2)}`} · 平均亏损 {statistics.averageLoss == null ? '—' : `¥${statistics.averageLoss.toFixed(2)}`}</p><strong>{statistics.profitFactor == null ? '—' : statistics.profitFactor.toFixed(2)}<small> 盈亏因子</small></strong></section>
          <section className="product-card review-module"><i><Clock3 size={19} /></i><h3>持有行为</h3><p>平均持有时间根据已经完成的买卖配对计算。</p><strong>{statistics.averageHoldingDays == null ? '—' : statistics.averageHoldingDays.toFixed(1)}<small> 个交易日</small></strong></section>
          <section className="product-card review-module"><i><BrainCircuit size={19} /></i><h3>判断训练</h3><p>已锁定 {review.training.decided} 次判断，准确率 {plainPercent(review.training.decisionAccuracyPct)}。</p><button type="button" onClick={() => onNavigate('training')}>进入盲测训练<ArrowRight size={14} /></button></section>
        </div>
        <section className="product-card data-card"><div className="card-header"><div><span className="card-eyebrow">BY STRATEGY TAG</span><h2>按交易标签统计</h2></div></div>{statistics.strategyTags.length ? <div className="product-table-wrap"><table className="product-table"><thead><tr><th>标签</th><th>交易数</th><th>卖出数</th><th>已实现盈亏</th><th>胜率</th><th>费用</th></tr></thead><tbody>{statistics.strategyTags.map((item) => <tr key={item.tag}><td><b>{item.tag}</b></td><td className="mono">{item.trades}</td><td className="mono">{item.sellTrades}</td><td className={metricTone(item.realizedPnl)}>¥{item.realizedPnl.toFixed(2)}</td><td>{plainPercent(item.winRatePct)}</td><td>¥{item.fees.toFixed(2)}</td></tr>)}</tbody></table></div> : <EmptyState icon={BookOpenCheck} title="还没有交易标签统计" description="在自由回放中完成交易后会自动按标签汇总。" />}</section>
      </> : null}
    </div>
  )
}

export function DataCenter() {
  const [status, setStatus] = useState<DataStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [job, setJob] = useState<DataRefreshJob | null>(null)

  const loadStatus = () => {
    setLoading(true); setError('')
    fetchDataStatus().then((payload) => payload ? setStatus(payload) : setError('数据状态接口暂时不可用。')).finally(() => setLoading(false))
  }
  useEffect(loadStatus, [])
  useEffect(() => {
    if (!status) return
    const active = status.datasets.daily.status === 'running' || status.datasets.minute1m.status === 'running' || status.datasets.minute1m.liveStatus === 'running'
    const timer = window.setTimeout(() => {
      fetchDataStatus().then((payload) => payload && setStatus(payload))
    }, active ? 5000 : 15000)
    return () => window.clearTimeout(timer)
  }, [status])
  useEffect(() => {
    if (!job || !['queued', 'running'].includes(job.status)) return
    const timer = window.setTimeout(async () => {
      const next = await fetchDataRefreshJob(job.jobId)
      if (next) {
        setJob(next)
        if (next.status === 'completed') loadStatus()
      }
    }, 1500)
    return () => window.clearTimeout(timer)
  }, [job])

  const refreshSpot = async () => {
    setError('')
    const next = await refreshData('spot', true)
    if (next) setJob(next)
    else setError('实时行情刷新请求失败，没有修改任何数据。')
  }

  const refreshDaily = async () => {
    setError('')
    const next = await refreshData('daily')
    if (next) setJob(next)
    else setError('日线补齐请求失败，没有修改任何数据。')
  }

  const jobRunning = job?.status === 'queued' || job?.status === 'running'
  const jobTitle = job?.dataset === 'daily' ? '日线补齐任务' : '实时行情任务'

  return (
    <div className="page-stack data-center-page">
      <section className="data-principle product-card"><div><Database size={24} /><span><b>数据状态来自本地服务</b><small>页面只展示接口返回的真实覆盖范围，不使用演示数字。</small></span></div><div className="data-header-actions"><button type="button" className="icon-text-button" onClick={loadStatus} disabled={loading}><RefreshCw className={loading ? 'spin' : ''} size={14} />刷新状态</button><button type="button" className="icon-text-button" onClick={refreshDaily} disabled={jobRunning || status?.datasets.daily.status === 'running'}><LineChart size={14} />补齐日线</button><button type="button" className="primary-action" onClick={refreshSpot} disabled={jobRunning}><Database size={14} />更新实时快照</button></div></section>
      {error && <div className="inline-message warning"><TriangleAlert size={14} />{error}</div>}
      {job && <div className={`data-job ${job.status}`}><LoaderCircle className={['queued','running'].includes(job.status) ? 'spin' : ''} size={15} /><span><b>{jobTitle}：{JOB_STATUS_LABELS[job.status]}</b><small>{job.message ?? `任务编号 ${job.jobId}`}</small></span></div>}
      {loading && !status ? <section className="product-card"><SkeletonRows count={4} /></section> : status ? <>
        <div className="data-source-grid">
          <DailyDataSourceCard dataset={status.datasets.daily} />
          <DataSourceCard icon={CircleDollarSign} title="历史估值" dataset={status.datasets.valuation} detail={`${status.datasets.valuation.securities.toLocaleString()} 只股票 · ${status.datasets.valuation.files.toLocaleString()} 个文件`} />
          <DataSourceCard icon={BarChart3} title="实时快照" dataset={status.datasets.spot} detail={`${status.datasets.spot.securities.toLocaleString()} 只股票 · ${status.datasets.spot.snapshots.toLocaleString()} 份快照`} />
          <MinuteDataSourceCard dataset={status.datasets.minute1m} />
          <article className="product-card data-source-card"><div><i><BookOpenCheck size={18} /></i><span className={`status-pill ${status.journal.exists ? 'ready' : 'draft'}`}><i />{status.journal.exists ? '账本可用' : '尚未创建'}</span></div><h3>决策与交易账本</h3><p>有效 {status.journal.trades.toLocaleString()} 笔 · 历史 {status.journal.totalTrades.toLocaleString()} 笔 · 训练 {status.research.decisions.toLocaleString()} 次</p><small>软撤销 {status.journal.voidedTrades.toLocaleString()} 笔 · 最近交易 {status.journal.lastTradeDate ?? '—'}</small></article>
        </div>
        <section className="metric-grid data-research-metrics"><MetricCard icon={FlaskConical} label="回测运行" value={number(status.research.backtestRuns)} note="已保存实验" /><MetricCard icon={BrainCircuit} label="训练会话" value={number(status.research.trainingSessions)} note="按策略独立" /><MetricCard icon={BookOpenCheck} label="锁定判断" value={number(status.research.decisions)} note="不可事后修改" /><MetricCard icon={History} label="交易账本" value={number(status.journal.trades)} note="模拟成交记录" /></section>
      </> : null}
      <section className="product-card data-policy-card"><div className="card-header"><div><span className="card-eyebrow">DATA POLICY</span><h2>时间可见性规则</h2></div></div><div className="policy-list"><div><i>1</i><span><b>行情数据</b><small>信号日收盘买入，只使用该日收盘后已确定的数据。</small></span></div><div><i>2</i><span><b>财务数据</b><small>以实际公告日作为可见时间，不按报告期倒填。</small></span></div><div><i>3</i><span><b>公司公告</b><small>收盘后发布的信息不能用于当天收盘决策。</small></span></div><div><i>4</i><span><b>训练隔离</b><small>锁定判断前，后续K线、结果分类和股票身份默认隐藏。</small></span></div></div></section>
    </div>
  )
}

function DataSourceCard({ icon: Icon, title, dataset, detail }: { icon: typeof LineChart; title: string; dataset: { status: string; latestDate: string | null }; detail: string }) {
  const ready = dataset.status === 'ready' || dataset.status === 'available' || dataset.status === 'ok'
  const statusLabel = ready ? '数据可用' : dataset.status === 'missing' ? '数据缺失' : '需要检查'
  return <article className="product-card data-source-card"><div><i><Icon size={18} /></i><span className={`status-pill ${ready ? 'ready' : 'draft'}`}><i />{statusLabel}</span></div><h3>{title}</h3><p>{detail}</p><small>最新日期 {dataset.latestDate ?? '—'}</small></article>
}

function DailyDataSourceCard({ dataset }: { dataset: DataStatus['datasets']['daily'] }) {
  const ready = dataset.status === 'ready' || dataset.status === 'available' || dataset.status === 'ok'
  const running = dataset.status === 'running'
  const incomplete = dataset.stale || dataset.complete === false || dataset.status === 'stale' || dataset.status === 'partial'
  const statusLabel = running ? '正在更新' : incomplete ? '数据待补齐' : ready ? '数据可用' : dataset.status === 'missing' ? '数据缺失' : '需要检查'
  const coverageDate = dataset.coverageDate ?? dataset.latestDate
  const total = dataset.totalSecurities ?? dataset.securities
  const covered = dataset.coveredSecurities ?? dataset.securities
  const coverage = dataset.coveragePct == null
    ? `${dataset.securities.toLocaleString()} 只股票 · ${dataset.files.toLocaleString()} 个文件`
    : `完整覆盖 ${covered.toLocaleString()} / ${total.toLocaleString()} 只 · ${dataset.coveragePct.toFixed(1)}%`
  const dateNote = dataset.expectedLatestDate && dataset.expectedLatestDate !== coverageDate
    ? `完整日期 ${coverageDate ?? '—'} · 应更新至 ${dataset.expectedLatestDate}`
    : `完整覆盖日期 ${coverageDate ?? '—'}`
  return <article className="product-card data-source-card daily-data-card">
    <div><i><LineChart size={18} /></i><span className={`status-pill ${(ready && !incomplete) || running ? 'ready' : 'draft'}`}><i />{statusLabel}</span></div>
    <h3>前复权日线</h3>
    <p>{coverage}</p>
    {dataset.message ? <small className="daily-status-message">{dataset.message}</small> : null}
    <small>{dateNote}{dataset.latestDate && dataset.latestDate !== coverageDate ? ` · 单票最晚 ${dataset.latestDate}` : ''}</small>
  </article>
}

function MinuteDataSourceCard({ dataset }: { dataset: DataStatus['datasets']['minute1m'] }) {
  const running = dataset.status === 'running'
  const ready = dataset.status === 'ready'
  const progress = dataset.totalSymbols
    ? Math.min(100, dataset.processedSymbols / dataset.totalSymbols * 100)
    : 0
  const statusLabel = running
    ? '后台采集中'
    : ready
      ? '自动采集已启用'
      : dataset.status === 'disabled'
        ? '自动采集已关闭'
        : dataset.status === 'failed'
          ? '上轮采集失败'
          : '等待首次采集'
  const coverage = running
    ? `本轮已处理 ${dataset.processedSymbols.toLocaleString()} 只 · 新增 ${dataset.rowsAdded.toLocaleString()} 行`
    : `${dataset.securities.toLocaleString()} 只股票 · ${dataset.files.toLocaleString()} 个交易日文件 · ${dataset.rows.toLocaleString()} 行`
  const liveSummary = `盘中关注 ${dataset.watchedSymbols.length} 只 · ${dataset.liveMessage}`
  return <article className="product-card data-source-card minute-data-card">
    <div><i><Clock3 size={18} /></i><span className={`status-pill ${running || ready ? 'ready' : 'draft'}`}><i />{statusLabel}</span></div>
    <h3>1分钟分时线</h3>
    <p>{coverage}</p>
    {running ? <div className="minute-sync-progress"><span style={{ width: `${progress}%` }} /></div> : null}
    <small className="minute-live-summary">{liveSummary}</small>
    <small>{running ? `${dataset.message} · ${progress.toFixed(1)}%` : `${dataset.message} · 最新日期 ${dataset.latestDate ?? '—'}`}</small>
  </article>
}

export function SettingsPage() {
  const [replay, setReplay] = useState<ReplayState | null>(null)
  const [initialCash, setInitialCashValue] = useState(1_000_000)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const loadAccount = () => fetchReplay({ symbol: '000001', window: '65', reveal: true }).then((state) => {
    setReplay(state)
    setInitialCashValue(Math.max(0, state.account.equity - state.account.total_pnl))
  }).catch((reason: Error) => setError(reason.message))
  useEffect(() => { loadAccount() }, [])

  const save = async () => {
    if (!Number.isFinite(initialCash) || initialCash <= 0) { setError('初始资金必须大于0。'); return }
    setSaving(true); setError(''); setMessage('')
    try {
      const result = await setInitialCash(initialCash)
      setMessage(result.message ?? '初始资金已经更新。')
      await loadAccount()
    } catch (reason) { setError(reason instanceof Error ? reason.message : '保存失败') }
    finally { setSaving(false) }
  }

  return <div className="settings-grid">
    <section className="product-card settings-card"><div className="card-header"><div><span className="card-eyebrow">SIMULATION ACCOUNT</span><h2>模拟账户</h2><p>所有自由回放交易共用这一个本地账户。</p></div></div><div className="settings-body"><label className="product-field settings-field"><span>初始资金（元）</span><input type="number" min="1" step="10000" value={initialCash} onChange={(event) => setInitialCashValue(Number(event.target.value))} /></label><div className="account-setting-preview"><span>当前账户权益<b>{replay ? `¥${replay.account.equity.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}` : '—'}</b></span><span>累计盈亏<b className={metricTone(replay?.account.total_pnl)}>{replay ? `¥${replay.account.total_pnl.toFixed(2)}` : '—'}</b></span></div><div className="settings-warning"><TriangleAlert size={15} /><span><b>修改前请确认</b><small>初始资金影响收益率基准，但不会伪造或删除历史交易。</small></span></div>{error && <div className="inline-message warning">{error}</div>}{message && <div className="inline-message success"><CheckCircle2 size={14} />{message}</div>}<button type="button" className="primary-action" disabled={saving} onClick={save}>{saving ? <LoaderCircle className="spin" size={15} /> : <Check size={15} />}保存账户设置</button></div></section>
    <aside className="product-card fee-settings"><div className="card-header"><div><span className="card-eyebrow">TRADING FEES</span><h2>交易费用口径</h2><p>当前模拟成交采用以下固定费率。</p></div></div><dl><div><dt>佣金</dt><dd>{replay ? `万${(replay.fees.commissionRate * 10000).toFixed(1)}` : '万0.9'}<small>免五</small></dd></div><div><dt>过户费</dt><dd>{replay ? `万${(replay.fees.transferRate * 10000).toFixed(1)}` : '万0.1'}</dd></div><div><dt>卖出印花税</dt><dd>{replay ? `万${(replay.fees.sellStampRate * 10000).toFixed(1)}` : '万5'}<small>仅卖出收取</small></dd></div></dl><div className="fee-example"><CircleDollarSign size={16} /><span><b>按成交额比例精确计算</b><small>费用会计入持仓成本和已实现盈亏。</small></span></div></aside>
  </div>
}
