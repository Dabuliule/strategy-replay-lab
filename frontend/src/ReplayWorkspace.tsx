import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowDownRight,
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  BarChart3,
  CalendarDays,
  ChevronDown,
  CircleDollarSign,
  Download,
  Eye,
  EyeOff,
  History,
  Keyboard,
  LoaderCircle,
  LockKeyhole,
  Maximize2,
  Minimize2,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Shuffle,
  Trash2,
  WalletCards,
  X,
} from 'lucide-react'
import { fetchReplay, fetchSecurities, submitTrade, voidLastTrade } from './api'
import TradingChart from './TradingChart'
import type { ReplayState, Security, Trade } from './types'

type Side = 'buy' | 'sell'
type TradeMode = 'amount' | 'shares' | 'all' | 'position'
type QuickOrderKind = 'amount' | 'shares' | 'all' | 'position'
type QuickOrder = {
  id: string
  label: string
  side: Side
  kind: QuickOrderKind
  value: number
}
type LowerTab = 'positions' | 'journal' | 'statistics'

const QUICK_ORDERS_STORAGE_KEY = 'alpha-replay.quick-orders.v1'
const LEGACY_QUICK_ORDERS_STORAGE_KEY = 'wave-replay.quick-orders.v1'

const readQuickOrders = (): QuickOrder[] => {
  try {
    const saved = window.localStorage.getItem(QUICK_ORDERS_STORAGE_KEY)
      ?? window.localStorage.getItem(LEGACY_QUICK_ORDERS_STORAGE_KEY)
      ?? '[]'
    const parsed = JSON.parse(saved)
    if (!Array.isArray(parsed)) return []
    return parsed.filter((item): item is QuickOrder =>
      item && typeof item.id === 'string' && typeof item.label === 'string' &&
      (item.side === 'buy' || item.side === 'sell') &&
      ['amount', 'shares', 'all', 'position'].includes(item.kind) &&
      typeof item.value === 'number',
    ).slice(0, 12)
  } catch {
    return []
  }
}

const money = (value: number) =>
  new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY', minimumFractionDigits: 2 }).format(value)

const compact = (value: number | null, unit = '') => {
  if (value === null) return '—'
  if (Math.abs(value) >= 100_000_000) return `${(value / 100_000_000).toFixed(2)}亿${unit}`
  if (Math.abs(value) >= 10_000) return `${(value / 10_000).toFixed(1)}万${unit}`
  return `${value.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}${unit}`
}

const signed = (value: number, suffix = '%') => {
  const normalized = Object.is(value, -0) ? 0 : value
  return `${normalized >= 0 ? '+' : ''}${normalized.toFixed(2)}${suffix}`
}
const tone = (value: number) => (value > 0 ? 'up' : value < 0 ? 'down' : 'flat')

export default function ReplayWorkspace() {
  const [securities, setSecurities] = useState<Security[]>([])
  const [symbol, setSymbol] = useState('000001')
  const [symbolDraft, setSymbolDraft] = useState('000001')
  const [reveal, setReveal] = useState(false)
  const [windowSize, setWindowSize] = useState('250')
  const [replay, setReplay] = useState<ReplayState | null>(null)
  const replayRef = useRef<ReplayState | null>(null)
  const pendingReplayDateRef = useRef<string | null>(null)
  const dateInputRef = useRef<HTMLInputElement | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [toast, setToast] = useState('')
  const [side, setSide] = useState<Side>('buy')
  const [tradeMode, setTradeMode] = useState<TradeMode>('shares')
  const [amount, setAmount] = useState(100_000)
  const [shares, setShares] = useState(1_000)
  const [positionPercent, setPositionPercent] = useState(10)
  const [quickOrders, setQuickOrders] = useState<QuickOrder[]>(readQuickOrders)
  const [quickEditorOpen, setQuickEditorOpen] = useState(false)
  const [quickSide, setQuickSide] = useState<Side>('buy')
  const [quickKind, setQuickKind] = useState<QuickOrderKind>('shares')
  const [quickValue, setQuickValue] = useState(1_000)
  const [quickLabel, setQuickLabel] = useState('')
  const [activeQuickOrderId, setActiveQuickOrderId] = useState<string | null>(null)
  const [tag, setTag] = useState('持续低换手放量')
  const [note, setNote] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [lowerTab, setLowerTab] = useState<LowerTab>('positions')
  const [chartExpanded, setChartExpanded] = useState(false)
  const [datePickerOpen, setDatePickerOpen] = useState(false)

  useEffect(() => {
    window.localStorage.setItem(QUICK_ORDERS_STORAGE_KEY, JSON.stringify(quickOrders))
  }, [quickOrders])

  useEffect(() => {
    fetchSecurities(reveal).then(setSecurities).catch((reason: Error) => setError(reason.message))
  }, [reveal])

  const loadReplay = useCallback(
    async (options: { date?: string; offset?: -1 | 0 | 1 } = {}) => {
      setLoading(true)
      setError('')
      try {
        const state = await fetchReplay({
          symbol,
          date: options.date,
          offset: options.offset,
          window: windowSize,
          reveal,
        })
        replayRef.current = state
        setReplay(state)
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : '载入失败')
      } finally {
        setLoading(false)
      }
    },
    [reveal, symbol, windowSize],
  )

  useEffect(() => {
    const current = replayRef.current
    const requestedDate = pendingReplayDateRef.current ?? current?.date
    pendingReplayDateRef.current = null
    loadReplay({ date: requestedDate })
  }, [loadReplay, symbol])

  const notify = (message: string) => {
    setToast(message)
    window.setTimeout(() => setToast(''), 2600)
  }

  const advance = useCallback(
    async (offset: -1 | 1) => {
      if (!replay || loading) return
      await loadReplay({ date: replay.date, offset })
    },
    [loadReplay, loading, replay],
  )

  const jumpToDate = async (date: string) => {
    if (!date || loading) return
    await loadReplay({ date })
  }

  const closeDatePicker = () => {
    dateInputRef.current?.blur()
    setDatePickerOpen(false)
  }

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return
      if (event.key === 'ArrowLeft' && replay?.canPrevious) advance(-1)
      if (event.key === 'ArrowRight' && replay?.canNext) advance(1)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [advance, replay])

  const selectSymbol = (value: string) => {
    const match = value.match(/^\d{6}/)?.[0]
    if (!match || !securities.some((item) => item.symbol === match)) {
      setError('请输入已有的6位股票代码')
      return
    }
    setSymbol(match)
    setSymbolDraft(match)
  }

  const randomize = () => {
    if (!securities.length) return
    const next = securities[Math.floor(Math.random() * securities.length)].symbol
    setSymbol(next)
    setSymbolDraft(next)
    notify('已随机切换匿名样本')
  }

  const openJournalTrade = (trade: Trade) => {
    setSymbolDraft(trade.symbol)
    if (trade.symbol === symbol) {
      loadReplay({ date: trade.date })
    } else {
      pendingReplayDateRef.current = trade.date
      setSymbol(trade.symbol)
    }
    notify(`已跳转到 ${trade.date}`)
  }

  const calculation = useMemo(() => {
    if (!replay) return { quantity: 0, gross: 0, fee: 0, cashDelta: 0 }
    const price = replay.quote.close
    let quantity = shares
    if (side === 'buy' && (tradeMode === 'amount' || tradeMode === 'position')) {
      const feeFactor = 1 + replay.fees.commissionRate + replay.fees.transferRate
      const budget = tradeMode === 'amount' ? amount : replay.account.equity * positionPercent / 100
      quantity = Math.floor(budget / (price * feeFactor * 100)) * 100
    }
    if (side === 'buy' && tradeMode === 'all') quantity = replay.maxBuyQuantity
    if (side === 'sell' && tradeMode === 'amount') quantity = Math.floor(amount / (price * 100)) * 100
    if (side === 'sell' && tradeMode === 'position') {
      quantity = positionPercent >= 100
        ? replay.sellableQuantity
        : Math.floor(replay.sellableQuantity * positionPercent / 100 / 100) * 100
    }
    if (side === 'sell' && tradeMode === 'all') quantity = replay.sellableQuantity
    const gross = price * Math.max(0, quantity)
    const feeRate = replay.fees.commissionRate + replay.fees.transferRate + (side === 'sell' ? replay.fees.sellStampRate : 0)
    const fee = gross * feeRate
    return {
      quantity,
      gross,
      fee,
      cashDelta: side === 'buy' ? -(gross + fee) : gross - fee,
    }
  }, [amount, positionPercent, replay, shares, side, tradeMode])

  const defaultQuickLabel = (quickOrderSide: Side, kind: QuickOrderKind, value: number) => {
    const action = quickOrderSide === 'buy' ? '买' : '卖'
    if (kind === 'all') return quickOrderSide === 'buy' ? '全仓买入' : '全部卖出'
    if (kind === 'shares') return `${action}${Math.floor(value).toLocaleString()}股`
    if (kind === 'position') return `${action}${value}%仓`
    return `${action}${compact(value)}`
  }

  const quickValueValid = quickKind === 'all' || (
    Number.isFinite(quickValue) && quickValue > 0 &&
    (quickKind !== 'position' || quickValue <= 100) &&
    (quickKind !== 'shares' || (Number.isInteger(quickValue) && (quickSide === 'sell' || quickValue % 100 === 0)))
  )

  const addQuickOrder = () => {
    if (!quickValueValid) {
      setError(quickKind === 'position' ? '仓位比例必须在0到100%之间' : '买入股数必须是100股的整数倍')
      return
    }
    if (quickOrders.length >= 12) {
      setError('快捷按钮最多添加12个')
      return
    }
    const value = quickKind === 'all' ? 100 : quickValue
    setQuickOrders((current) => [...current, {
      id: `${Date.now()}-${Math.random().toString(16).slice(2)}`,
      label: quickLabel.trim() || defaultQuickLabel(quickSide, quickKind, value),
      side: quickSide,
      kind: quickKind,
      value,
    }])
    setQuickEditorOpen(false)
    setQuickLabel('')
    setError('')
  }

  const applyQuickOrder = (order: QuickOrder) => {
    setSide(order.side)
    setTradeMode(order.kind)
    setActiveQuickOrderId(order.id)
    if (order.kind === 'shares') setShares(order.value)
    if (order.kind === 'amount') setAmount(order.value)
    if (order.kind === 'position') setPositionPercent(order.value)
  }

  const removeQuickOrder = (id: string) => {
    setQuickOrders((current) => current.filter((order) => order.id !== id))
    if (activeQuickOrderId === id) {
      setActiveQuickOrderId(null)
      setTradeMode('shares')
    }
  }

  const setManualTrade = (nextSide: Side, mode: 'shares' | 'amount') => {
    setSide(nextSide)
    setTradeMode(mode)
    setActiveQuickOrderId(null)
  }

  const execute = async () => {
    if (!replay || calculation.quantity <= 0) return
    setSubmitting(true)
    setError('')
    try {
      const result = await submitTrade({
        symbol,
        trade_date: replay.date,
        side,
        quantity: calculation.quantity,
        strategy_tag: tag,
        note,
      })
      notify(result.message)
      setNote('')
      await loadReplay({ date: replay.date })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '交易失败')
    } finally {
      setSubmitting(false)
    }
  }

  const undo = async () => {
    try {
      const result = await voidLastTrade()
      notify(result.message)
      if (replay) await loadReplay({ date: replay.date })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '撤销失败')
    }
  }

  const disabledTrade = !replay || calculation.quantity <= 0 || submitting ||
    (side === 'buy' && -calculation.cashDelta > replay.account.cash) ||
    (side === 'sell' && calculation.quantity > replay.sellableQuantity)

  return (
    <div className="replay-page">
      <div className="replay-content">
        <section className="control-deck">
          <div className="security-picker">
            <label>证券代码</label>
            <div className="search-control">
              <Search size={15} />
              <input
                aria-label="证券代码"
                list="security-list"
                value={symbolDraft}
                onChange={(event) => setSymbolDraft(event.target.value)}
                onBlur={(event) => event.target.value !== symbol && selectSymbol(event.target.value)}
                onKeyDown={(event) => event.key === 'Enter' && selectSymbol(event.currentTarget.value)}
              />
              <datalist id="security-list">
                {securities.map((item) => <option key={item.symbol} value={`${item.symbol}${item.name ? ` · ${item.name}` : ''}`} />)}
              </datalist>
            </div>
          </div>

          <div className="replay-nav">
            <label>逐日回放</label>
            <div className="nav-cluster">
              <button aria-label="上一交易日" onClick={() => advance(-1)} disabled={!replay?.canPrevious || loading}><ArrowLeft size={16} /></button>
              <div className="date-jump">
                <CalendarDays size={13} />
                <input
                  ref={dateInputRef}
                  aria-label="跳转复盘日期"
                  type="date"
                  value={replay?.date ?? ''}
                  disabled={!replay || loading}
                  onFocus={() => setDatePickerOpen(true)}
                  onChange={(event) => jumpToDate(event.target.value)}
                  onBlur={() => setDatePickerOpen(false)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') jumpToDate(event.currentTarget.value)
                    if (event.key === 'Escape') closeDatePicker()
                  }}
                  title="直接选择复盘日期；非交易日自动回退到最近交易日"
                />
                <button
                  type="button"
                  className={`date-close ${datePickerOpen ? 'visible' : ''}`}
                  aria-label="关闭日期选择"
                  title="关闭日期选择"
                  tabIndex={datePickerOpen ? 0 : -1}
                  onMouseDown={(event) => {
                    event.preventDefault()
                    closeDatePicker()
                  }}
                >
                  <X size={12} />
                </button>
              </div>
              <button aria-label="下一交易日" className="next" onClick={() => advance(1)} disabled={!replay?.canNext || loading}><ArrowRight size={16} /></button>
            </div>
          </div>

          <div className="range-control">
            <label>图表区间</label>
            <div className="select-wrap">
              <select aria-label="图表区间" value={windowSize} onChange={(event) => setWindowSize(event.target.value)}>
                <option value="65">3个月</option><option value="125">半年</option><option value="250">1年</option>
                <option value="500">2年</option><option value="all">全部</option>
              </select><ChevronDown size={14} />
            </div>
          </div>

          <div className="control-actions">
            <button className="utility-button" onClick={randomize}><Shuffle size={15} />随机盲选</button>
            <button className={`identity-button ${reveal ? 'revealed' : ''}`} onClick={() => setReveal((value) => !value)}>
              {reveal ? <Eye size={15} /> : <EyeOff size={15} />}{reveal ? '身份已揭示' : '名称已隐藏'}
            </button>
          </div>
        </section>

        {error && <div className="error-banner"><span>{error}</span><button onClick={() => setError('')}>×</button></div>}

        {replay && (
          <>
            <section className="quote-deck">
              <div className="quote-id">
                <span className="eyebrow">ACTIVE SECURITY</span>
                <div><h1>{reveal ? replay.name : '匿名股票'}</h1><code>{replay.symbol}</code></div>
              </div>
              <div className={`hero-price ${tone(replay.quote.changePct)}`}>
                <strong>{replay.quote.close.toFixed(2)}</strong>
                <span>{signed(replay.quote.change, '')} / {signed(replay.quote.changePct)}</span>
              </div>
              <QuoteMetric label="今开" value={replay.quote.open.toFixed(2)} />
              <QuoteMetric label="最高" value={replay.quote.high.toFixed(2)} />
              <QuoteMetric label="最低" value={replay.quote.low.toFixed(2)} />
              <QuoteMetric label="成交额" value={compact(replay.quote.amount)} />
              <QuoteMetric label="换手率" value={replay.quote.turnoverRate === null ? '—' : `${replay.quote.turnoverRate.toFixed(2)}%`} />
              <div className="blind-badge"><LockKeyhole size={14} /><span>截至<br /><b>{replay.date}</b></span></div>
            </section>

            <section className="workspace">
              <article className={`chart-panel panel ${chartExpanded ? 'expanded' : ''}`}>
                <div className="panel-head">
                  <div><span className="section-code">MARKET / 01</span><h2>价格行为与技术结构</h2></div>
                  <div className="chart-head-actions">
                    <div className="indicator-readout">
                      <span>MA20 <b>{replay.bars.at(-1)?.ma20?.toFixed(2) ?? '—'}</b></span>
                      <span>MACD <b>{replay.bars.at(-1)?.macdHist?.toFixed(3) ?? '—'}</b></span>
                      <span>KDJ-J <b>{replay.bars.at(-1)?.kdjJ?.toFixed(1) ?? '—'}</b></span>
                    </div>
                    <button className="chart-size-button" onClick={() => setChartExpanded((value) => !value)}>
                      {chartExpanded ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
                      {chartExpanded ? '紧凑图表' : '展开图表'}
                    </button>
                  </div>
                </div>
                <div className="chart-wrap">
                  {loading && <div className="chart-loading"><LoaderCircle size={24} className="spin" />加载复盘切片</div>}
                  <TradingChart bars={replay.bars} trades={replay.chartTrades} scopeKey={`${symbol}-${windowSize}`} />
                  <div className="chart-label volume-label">VOL</div>
                  <div className="chart-label macd-label">MACD</div>
                  <div className="chart-label kdj-label">KDJ</div>
                </div>
                <div className="replay-hint"><Keyboard size={14} />键盘 ← / → 推进交易日<span />下一根K线不会预加载到页面</div>
              </article>

              <aside className={`order-panel panel ${chartExpanded ? 'expanded' : ''}`}>
                <div className="panel-head order-head">
                  <div><span className="section-code">ORDER / 02</span><h2>收盘模拟成交</h2></div>
                  <span className="close-only">CLOSE ONLY</span>
                </div>
                <div className="side-switch">
                  <button className={side === 'buy' ? 'active buy' : ''} onClick={() => setManualTrade('buy', 'shares')}><ArrowUpRight size={16} />买入</button>
                  <button className={side === 'sell' ? 'active sell' : ''} onClick={() => setManualTrade('sell', 'shares')}><ArrowDownRight size={16} />卖出</button>
                </div>

                <div className="quick-orders">
                  <div className="quick-orders-head">
                    <span>自定义快捷按钮</span>
                    <button type="button" onClick={() => setQuickEditorOpen((value) => !value)}><Plus size={12} />添加按钮</button>
                  </div>
                  {quickOrders.length ? (
                    <div className="quick-orders-grid">
                      {quickOrders.map((order) => (
                        <div className={`quick-order ${activeQuickOrderId === order.id ? 'active' : ''}`} key={order.id}>
                          <button type="button" className={`quick-order-use ${order.side}`} onClick={() => applyQuickOrder(order)}>{order.label}</button>
                          <button type="button" className="quick-order-remove" aria-label={`删除快捷按钮 ${order.label}`} title="删除" onClick={() => removeQuickOrder(order.id)}><Trash2 size={11} /></button>
                        </div>
                      ))}
                    </div>
                  ) : <div className="quick-orders-empty">还没有快捷按钮，按自己的交易习惯添加</div>}
                  {quickEditorOpen && (
                    <div className="quick-order-editor">
                      <div className="quick-editor-row">
                        <label>方向<select aria-label="快捷按钮方向" value={quickSide} onChange={(event) => setQuickSide(event.target.value as Side)}><option value="buy">买入</option><option value="sell">卖出</option></select></label>
                        <label>方式<select aria-label="快捷按钮方式" value={quickKind} onChange={(event) => setQuickKind(event.target.value as QuickOrderKind)}><option value="shares">固定股数</option><option value="amount">固定金额</option><option value="position">仓位比例</option><option value="all">全部可用</option></select></label>
                      </div>
                      {quickKind !== 'all' && <label className="quick-editor-field">{quickKind === 'shares' ? '数量（股）' : quickKind === 'amount' ? '金额（元）' : '仓位（%）'}<input aria-label="快捷按钮数值" type="number" min={quickKind === 'position' ? 1 : 0} max={quickKind === 'position' ? 100 : undefined} step={quickKind === 'shares' ? 100 : quickKind === 'position' ? 5 : 10_000} value={quickValue} onChange={(event) => setQuickValue(Number(event.target.value))} /></label>}
                      <label className="quick-editor-field">按钮名称（可选）<input aria-label="快捷按钮名称" maxLength={16} value={quickLabel} placeholder={defaultQuickLabel(quickSide, quickKind, quickKind === 'all' ? 100 : quickValue)} onChange={(event) => setQuickLabel(event.target.value)} /></label>
                      <div className="quick-editor-actions"><button type="button" onClick={() => setQuickEditorOpen(false)}>取消</button><button type="button" className="save" disabled={!quickValueValid} onClick={addQuickOrder}>保存按钮</button></div>
                    </div>
                  )}
                </div>

                <div className="execution-price"><span>成交日期<b>{replay.date}</b></span><span>成交价格<b>¥{replay.quote.close.toFixed(2)}</b></span></div>

                <div className="mode-switch">
                  <button className={tradeMode === 'shares' ? 'active' : ''} onClick={() => setManualTrade(side, 'shares')}>{side === 'buy' ? '按股数' : '指定数量'}</button>
                  <button className={tradeMode === 'amount' ? 'active' : ''} onClick={() => setManualTrade(side, 'amount')}>按金额</button>
                  {(tradeMode === 'all' || tradeMode === 'position') && <span className="quick-mode-indicator">快捷按钮模式</span>}
                </div>

                {tradeMode === 'amount' ? (
                  <NumberField label={side === 'buy' ? '计划投入' : '计划卖出金额'} value={amount} onChange={setAmount} suffix="元" step={10_000} />
                ) : tradeMode === 'shares' ? (
                  <NumberField label={side === 'buy' ? '买入数量' : '卖出数量'} value={shares} onChange={setShares} suffix="股" step={100} />
                ) : (
                  <div className="all-position">
                    <span>{tradeMode === 'all'
                      ? (side === 'buy' ? `使用全部可用资金 ${money(replay.account.cash)}` : '按T+1规则卖出全部可卖')
                      : (side === 'buy' ? `买入账户权益的 ${positionPercent}%` : `卖出当前可卖持仓的 ${positionPercent}%`)}</span>
                    <strong>{calculation.quantity.toLocaleString()}<small> 股</small></strong>
                  </div>
                )}

                <div className="order-summary">
                  <SummaryRow label="成交数量" value={`${calculation.quantity.toLocaleString()} 股`} />
                  <SummaryRow label="成交金额" value={money(calculation.gross)} />
                  <SummaryRow label="交易费用" value={money(calculation.fee)} muted />
                  <SummaryRow label={side === 'buy' ? '实际支出' : '实际到账'} value={money(Math.abs(calculation.cashDelta))} total />
                </div>

                <label className="form-label">交易标签</label>
                <select className="full-select" value={tag} onChange={(event) => setTag(event.target.value)}>
                  <option>持续低换手放量</option><option>技术突破</option><option>趋势跟随</option><option>止盈</option><option>止损</option><option>其他</option>
                </select>
                <label className="form-label">决策备注</label>
                <textarea value={note} onChange={(event) => setNote(event.target.value)} placeholder="写下此刻看到的信号与风险……" />

                <button className={`submit-order ${side}`} onClick={execute} disabled={disabledTrade}>
                  {submitting ? <LoaderCircle className="spin" size={17} /> : side === 'buy' ? <ArrowUpRight size={17} /> : <ArrowDownRight size={17} />}
                  确认{side === 'buy' ? '买入' : '卖出'} · 收盘成交
                </button>
                <div className="fee-note">佣金万0.9免五 · 过户费万0.1 · 卖出印花税万5</div>
              </aside>
            </section>

            <section className="account-strip">
              <AccountMetric icon={<CircleDollarSign size={17} />} label="账户权益" value={money(replay.account.equity)} change={replay.account.total_return_pct} />
              <AccountMetric icon={<WalletCards size={17} />} label="可用资金" value={money(replay.account.cash)} />
              <AccountMetric icon={<BarChart3 size={17} />} label="持仓市值" value={money(replay.account.market_value)} />
              <AccountMetric icon={<History size={17} />} label="累计盈亏" value={money(replay.account.total_pnl)} change={replay.account.total_return_pct} />
              <div className="account-actions"><a href="/api/trades.csv"><Download size={14} />导出记录</a><button onClick={undo}><RotateCcw size={14} />撤销最后一笔</button></div>
            </section>

            <section className="records-panel panel">
              <div className="records-tabs">
                <button className={lowerTab === 'positions' ? 'active' : ''} onClick={() => setLowerTab('positions')}>当前持仓 <span>{replay.positions.length}</span></button>
                <button className={lowerTab === 'journal' ? 'active' : ''} onClick={() => setLowerTab('journal')}>交易日志 <span>{replay.trades.length}</span></button>
                <button className={lowerTab === 'statistics' ? 'active' : ''} onClick={() => setLowerTab('statistics')}>交易统计</button>
              </div>
              {lowerTab === 'positions' && <PositionsTable replay={replay} reveal={reveal} />}
              {lowerTab === 'journal' && <JournalTable replay={replay} reveal={reveal} onSelectTrade={openJournalTrade} />}
              {lowerTab === 'statistics' && <StatisticsPanel replay={replay} />}
            </section>
          </>
        )}
      </div>
      {toast && <div className="toast"><ShieldCheck size={16} />{toast}</div>}
    </div>
  )
}

function QuoteMetric({ label, value }: { label: string; value: string }) {
  return <div className="quote-metric"><span>{label}</span><strong>{value}</strong></div>
}

function NumberField({ label, value, onChange, suffix, step }: { label: string; value: number; onChange: (value: number) => void; suffix: string; step: number }) {
  return <div className="number-field"><label>{label}</label><div><input aria-label={label} type="number" min="0" step={step} value={value} onChange={(event) => onChange(Math.max(0, Number(event.target.value)))} /><span>{suffix}</span></div></div>
}

function SummaryRow({ label, value, muted, total }: { label: string; value: string; muted?: boolean; total?: boolean }) {
  return <div className={`${muted ? 'muted' : ''} ${total ? 'total' : ''}`}><span>{label}</span><strong>{value}</strong></div>
}

function AccountMetric({ icon, label, value, change }: { icon: React.ReactNode; label: string; value: string; change?: number }) {
  return <div className={`account-metric ${change !== undefined ? 'has-change' : ''}`}><i>{icon}</i><span>{label}</span><strong title={value}>{value}</strong>{change !== undefined && <em className={tone(change)}>{signed(change)}</em>}</div>
}

function PositionsTable({ replay, reveal }: { replay: ReplayState; reveal: boolean }) {
  if (!replay.positions.length) return <EmptyState text="当前复盘时点没有持仓" />
  return <div className="table-wrap"><table><thead><tr><th>证券</th><th>持仓</th><th>成本 / 现价</th><th>市值</th><th>持仓盈亏</th><th>收益率</th></tr></thead><tbody>{replay.positions.map((item) => <tr key={item.symbol}><td><b>{item.symbol}</b><small>{reveal ? item.name : '匿名股票'}</small></td><td>{item.quantity.toLocaleString()}</td><td><b>{item.dilutedCost.toFixed(3)}</b><small>现价 {item.markPrice.toFixed(2)}</small></td><td>{money(item.marketValue)}</td><td className={tone(item.positionPnl)}>{money(item.positionPnl)}</td><td className={tone(item.returnPct ?? 0)}>{item.returnPct === null ? '—' : signed(item.returnPct)}</td></tr>)}</tbody></table></div>
}

function JournalTable({ replay, reveal, onSelectTrade }: { replay: ReplayState; reveal: boolean; onSelectTrade: (trade: Trade) => void }) {
  if (!replay.trades.length) return <EmptyState text="还没有交易记录，第一笔决策会永久保存在本地账本" />
  const handleKeyDown = (event: React.KeyboardEvent<HTMLTableRowElement>, trade: Trade) => {
    if (event.key !== 'Enter' && event.key !== ' ') return
    event.preventDefault()
    onSelectTrade(trade)
  }
  return <div className="table-wrap"><table><thead><tr><th>日期 / 证券</th><th>方向</th><th>收盘价</th><th>数量</th><th>成交额</th><th>费用</th><th>已实现盈亏</th><th>标签 / 备注</th></tr></thead><tbody>{replay.trades.map((trade) => <tr className="journal-row" key={trade.id} role="button" tabIndex={0} title={`跳转到 ${trade.date}`} onClick={() => onSelectTrade(trade)} onKeyDown={(event) => handleKeyDown(event, trade)}><td><b>{trade.date}</b><small>{trade.symbol} · {reveal ? trade.name : '匿名股票'}</small></td><td><span className={`side-pill ${trade.side}`}>{trade.side === 'buy' ? '买入' : '卖出'}</span></td><td>{trade.price.toFixed(2)}</td><td>{trade.quantity.toLocaleString()}</td><td>{money(trade.grossAmount)}</td><td>{money(trade.totalFee)}</td><td className={tone(trade.realizedPnl ?? 0)}>{trade.realizedPnl === null ? '—' : money(trade.realizedPnl)}</td><td><b>{trade.strategyTag}</b><small>{trade.note || '—'}</small></td></tr>)}</tbody></table></div>
}

function StatisticsPanel({ replay }: { replay: ReplayState }) {
  const stats = replay.statistics
  const moneyOrDash = (value: number | null) => value === null ? '—' : money(value)
  const pctOrDash = (value: number | null) => value === null ? '—' : `${value.toFixed(2)}%`
  const ratioOrDash = (value: number | null) => value === null ? '—' : value.toFixed(2)
  return <div className="statistics-panel">
    <div className="statistics-grid">
      <StatisticCard label="交易次数" value={stats.totalTrades.toLocaleString()} detail={`买 ${stats.buyTrades} / 卖 ${stats.sellTrades}`} />
      <StatisticCard label="已实现盈亏" value={money(stats.realizedPnl)} toneValue={stats.realizedPnl} />
      <StatisticCard label="卖出胜率" value={pctOrDash(stats.winRatePct)} toneValue={stats.winRatePct ?? 0} />
      <StatisticCard label="盈亏比" value={ratioOrDash(stats.profitLossRatio)} detail="平均盈利 / 平均亏损" />
      <StatisticCard label="盈利因子" value={ratioOrDash(stats.profitFactor)} detail="总盈利 / 总亏损" />
      <StatisticCard label="平均盈利" value={moneyOrDash(stats.averageWin)} toneValue={stats.averageWin ?? 0} />
      <StatisticCard label="平均亏损" value={moneyOrDash(stats.averageLoss)} toneValue={stats.averageLoss ?? 0} />
      <StatisticCard label="最大单笔盈利" value={moneyOrDash(stats.maximumWin)} toneValue={stats.maximumWin ?? 0} />
      <StatisticCard label="最大单笔亏损" value={moneyOrDash(stats.maximumLoss)} toneValue={stats.maximumLoss ?? 0} />
      <StatisticCard label="累计费用" value={money(stats.totalFees)} />
      <StatisticCard label="平均持仓" value={stats.averageHoldingDays === null ? '—' : `${stats.averageHoldingDays.toFixed(1)} 天`} detail="按卖出股数加权·自然日" />
      <StatisticCard label="最大回撤" value={signed(stats.maximumDrawdownPct)} toneValue={stats.maximumDrawdownPct} />
    </div>
    <div className="strategy-statistics">
      <h3>按交易标签统计</h3>
      {stats.strategyTags.length ? <div className="table-wrap"><table><thead><tr><th>交易标签</th><th>交易次数</th><th>卖出次数</th><th>已实现盈亏</th><th>卖出胜率</th><th>费用</th></tr></thead><tbody>{stats.strategyTags.map((item) => <tr key={item.tag}><td><b>{item.tag}</b></td><td>{item.trades}</td><td>{item.sellTrades}</td><td className={tone(item.realizedPnl)}>{money(item.realizedPnl)}</td><td className={tone(item.winRatePct === null ? 0 : item.winRatePct - 50)}>{pctOrDash(item.winRatePct)}</td><td>{money(item.fees)}</td></tr>)}</tbody></table></div> : <EmptyState text="暂无可统计的交易记录" />}
    </div>
  </div>
}

function StatisticCard({ label, value, detail, toneValue }: { label: string; value: string; detail?: string; toneValue?: number }) {
  return <div className="statistic-card"><span>{label}</span><strong className={toneValue === undefined ? '' : tone(toneValue)}>{value}</strong>{detail && <small>{detail}</small>}</div>
}

function EmptyState({ text }: { text: string }) {
  return <div className="empty-state"><RefreshCw size={18} /><span>{text}</span></div>
}
