import { useEffect, useMemo, useState } from 'react'
import {
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  CalendarRange,
  Database,
  LoaderCircle,
  RefreshCw,
  SlidersHorizontal,
  TrendingDown,
  TrendingUp,
  TriangleAlert,
} from 'lucide-react'
import { fetchDataStatus, fetchReturnRankings } from './api'
import type {
  DataStatus,
  ReturnRankingDirection,
  ReturnRankingMode,
  ReturnRankingResponse,
} from './types'

type RankingFilters = {
  mode: ReturnRankingMode
  direction: ReturnRankingDirection
  startDate: string
  endDate: string
  window: number
  limit: number
}

const WINDOW_OPTIONS = [1, 3, 5, 10, 20, 60, 120, 250]
const LIMIT_OPTIONS = [20, 50, 100]

const toLocalDate = (date: Date) => {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const createDefaultFilters = (): RankingFilters => {
  const end = new Date()
  const start = new Date(end)
  start.setDate(start.getDate() - 183)
  return {
    mode: 'rolling',
    direction: 'gainers',
    startDate: toLocalDate(start),
    endDate: toLocalDate(end),
    window: 5,
    limit: 50,
  }
}

const percent = (value: number) => `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`
const price = (value: number) => value.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const count = (value: number) => value.toLocaleString('zh-CN')

const filtersEqual = (left: RankingFilters, right: RankingFilters) => (
  left.mode === right.mode
  && left.direction === right.direction
  && (left.mode === 'rolling' || left.startDate === right.startDate)
  && left.endDate === right.endDate
  && (left.mode === 'range' || left.window === right.window)
  && left.limit === right.limit
)

const effectivePeriod = (result: ReturnRankingResponse) => ({
  start: 'effectiveStartDate' in result ? result.effectiveStartDate ?? '—' : result.startDate,
  end: 'effectiveEndDate' in result ? result.effectiveEndDate ?? '—' : result.endDate,
})

const rankingWarning = (result: ReturnRankingResponse, daily: DataStatus['datasets']['daily'] | null) => {
  const coverage = result.coverage
  if (coverage.message && (coverage.stale || coverage.isStale || coverage.complete === false)) return coverage.message
  if (coverage.stale || coverage.isStale) {
    const date = coverage.coverageDate ?? coverage.latestCompleteDate ?? coverage.latestDate
    return `本地日线尚未更新完整${date ? `，完整覆盖截至 ${date}` : ''}，榜单按当前可用数据计算。`
  }
  if (coverage.complete === false) {
    const ratio = coverage.coveragePct == null ? '' : `（${coverage.coveragePct.toFixed(1)}%）`
    return `所选截止日的全市场日线覆盖不完整${ratio}，请留意榜单样本范围。`
  }
  const dailyIncomplete = daily && (daily.complete === false || daily.status === 'partial')
  const dailyStale = daily && (daily.stale || daily.status === 'stale')
  if (dailyIncomplete || dailyStale) {
    const date = daily.coverageDate ?? daily.latestDate
    const expectation = daily.expectedLatestDate && daily.expectedLatestDate !== date ? `，应更新至 ${daily.expectedLatestDate}` : ''
    return daily.message ?? `本地全市场日线完整覆盖截至 ${date ?? '—'}${expectation}，当前榜单可能不完整。`
  }
  return ''
}

function RankingEmptyState({ error, onRetry }: { error?: string; onRetry?: () => void }) {
  return (
    <div className="ranking-empty-state">
      <i>{error ? <TriangleAlert size={21} /> : <Database size={21} />}</i>
      <h3>{error ? '榜单暂时无法生成' : '当前条件没有可排名的数据'}</h3>
      <p>{error ?? '可以调整截止日期、统计周期或榜单方向后重新生成。'}</p>
      {onRetry ? <button type="button" className="secondary-action" onClick={onRetry}><RefreshCw size={14} />重新请求</button> : null}
    </div>
  )
}

export default function ReturnRankingPage() {
  const [draft, setDraft] = useState<RankingFilters>(() => createDefaultFilters())
  const [applied, setApplied] = useState<RankingFilters>(() => createDefaultFilters())
  const [result, setResult] = useState<ReturnRankingResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [validation, setValidation] = useState('')
  const [dailyStatus, setDailyStatus] = useState<DataStatus['datasets']['daily'] | null>(null)

  const isDirty = !filtersEqual(draft, applied)

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    fetchReturnRankings({ ...applied, signal: controller.signal })
      .then(setResult)
      .catch((reason: Error) => {
        if (reason.name !== 'AbortError') {
          setResult(null)
          setError(reason.message || '行情排名接口请求失败。')
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [applied])

  useEffect(() => {
    fetchDataStatus().then((status) => setDailyStatus(status?.datasets.daily ?? null))
  }, [applied])

  const title = useMemo(() => {
    const period = applied.mode === 'rolling' ? `${applied.window}日` : '区间'
    const direction = applied.direction === 'gainers' ? '涨幅榜' : '跌幅榜'
    return `${period}${direction}`
  }, [applied])

  const applyFilters = (event?: React.FormEvent) => {
    event?.preventDefault()
    if (!draft.endDate || (draft.mode === 'range' && !draft.startDate)) {
      setValidation(draft.mode === 'rolling' ? '请选择截止日期。' : '请选择完整的开始日期和结束日期。')
      return
    }
    if (draft.mode === 'range' && draft.startDate > draft.endDate) {
      setValidation('开始日期不能晚于结束日期。')
      return
    }
    if (draft.mode === 'rolling' && (!Number.isInteger(draft.window) || draft.window < 1 || draft.window > 250)) {
      setValidation('统计周期请输入 1—250 之间的整数。')
      return
    }
    setValidation('')
    setApplied({ ...draft })
  }

  const retry = () => setApplied((current) => ({ ...current }))

  return (
    <div className="page-stack ranking-page">
      <section className="product-card ranking-filter-card">
        <div className="ranking-filter-heading">
          <div className="ranking-filter-title">
            <i><SlidersHorizontal size={18} /></i>
            <span><b>排名条件</b><small>N 日榜只比较截至所选日期的同一段行情，不混入更早区间。</small></span>
          </div>
          <div className="ranking-mode-control" aria-label="排名模式">
            <button type="button" className={draft.mode === 'rolling' ? 'active' : ''} onClick={() => setDraft((current) => ({ ...current, mode: 'rolling' }))}>N日排名</button>
            <button type="button" className={draft.mode === 'range' ? 'active' : ''} onClick={() => setDraft((current) => ({ ...current, mode: 'range' }))}>区间排名</button>
          </div>
        </div>

        <form className="ranking-filter-form" onSubmit={applyFilters}>
          <fieldset className="ranking-field ranking-direction-field">
            <legend>榜单方向</legend>
            <div className="ranking-direction-control">
              <button type="button" className={`gainers ${draft.direction === 'gainers' ? 'active' : ''}`} onClick={() => setDraft((current) => ({ ...current, direction: 'gainers' }))}><TrendingUp size={15} />涨幅榜</button>
              <button type="button" className={`losers ${draft.direction === 'losers' ? 'active' : ''}`} onClick={() => setDraft((current) => ({ ...current, direction: 'losers' }))}><TrendingDown size={15} />跌幅榜</button>
            </div>
          </fieldset>

          {draft.mode === 'rolling' ? (
            <fieldset className="ranking-field ranking-date-field ranking-asof-field">
              <legend>截止日期</legend>
              <div className="ranking-asof-control">
                <label><span>截至</span><input type="date" value={draft.endDate} onChange={(event) => setDraft((current) => ({ ...current, endDate: event.target.value }))} /></label>
              </div>
            </fieldset>
          ) : (
            <fieldset className="ranking-field ranking-date-field">
              <legend>日期范围</legend>
              <div className="ranking-date-control">
                <label><span>开始</span><input type="date" value={draft.startDate} onChange={(event) => setDraft((current) => ({ ...current, startDate: event.target.value }))} /></label>
                <ArrowRight size={14} aria-hidden="true" />
                <label><span>结束</span><input type="date" value={draft.endDate} onChange={(event) => setDraft((current) => ({ ...current, endDate: event.target.value }))} /></label>
              </div>
            </fieldset>
          )}

          {draft.mode === 'rolling' ? (
            <fieldset className="ranking-field ranking-window-field">
              <legend>统计周期</legend>
              <div className="ranking-window-control">
                <div className="ranking-window-options">
                  {WINDOW_OPTIONS.map((value) => <button type="button" key={value} className={draft.window === value ? 'active' : ''} onClick={() => setDraft((current) => ({ ...current, window: value }))}>{value}日</button>)}
                </div>
                <label><input aria-label="自定义统计周期" type="number" min="1" max="250" step="1" value={draft.window} onChange={(event) => setDraft((current) => ({ ...current, window: Number(event.target.value) }))} /><span>日</span></label>
              </div>
            </fieldset>
          ) : (
            <div className="ranking-field ranking-range-note">
              <span>区间口径</span>
              <p>按每只股票在所选范围内首个与最后一个可用收盘价计算。</p>
            </div>
          )}

          <fieldset className="ranking-field ranking-limit-field">
            <legend>显示数量</legend>
            <select value={draft.limit} onChange={(event) => setDraft((current) => ({ ...current, limit: Number(event.target.value) }))}>
              {LIMIT_OPTIONS.map((value) => <option key={value} value={value}>前 {value} 名</option>)}
            </select>
          </fieldset>

          <div className="ranking-submit-field">
            <button type="submit" className="primary-action" disabled={loading && !isDirty}>{loading && !isDirty ? <LoaderCircle className="spin" size={15} /> : <CalendarRange size={15} />}{loading && !isDirty ? '正在计算' : '生成榜单'}</button>
            {isDirty ? <small>条件已修改，点击后更新结果</small> : <small>当前条件已应用</small>}
          </div>
        </form>
        <div className="ranking-method-note">
          <span>{draft.mode === 'rolling' ? `按截至 ${draft.endDate || '—'} 的最近 ${draft.window || '—'} 个市场交易日统一排名。` : '按每只股票在所选完整区间内的首尾收盘价排名。'}</span>
          <b>收益率与振幅均基于前复权价格</b>
        </div>
      </section>

      {validation ? <div className="inline-message warning"><TriangleAlert size={14} />{validation}</div> : null}
      {result && rankingWarning(result, dailyStatus) ? <div className="inline-message warning"><TriangleAlert size={14} />{rankingWarning(result, dailyStatus)}</div> : null}

      <section className="product-card ranking-result-card" aria-busy={loading}>
        <div className="card-header ranking-result-header">
          <div><span className="card-eyebrow">RETURN LEADERBOARD</span><h2>{title}</h2><p>{result ? `${effectivePeriod(result).start} 至 ${effectivePeriod(result).end} · ${result.items.length} 条结果` : '等待行情排名结果'}</p></div>
          <div className="ranking-result-actions">
            {result ? <span className="result-count">日线完整覆盖截至 {dailyStatus?.coverageDate ?? result.coverage.coverageDate ?? result.coverage.latestCompleteDate ?? result.coverage.latestDate ?? '—'}</span> : null}
            <button type="button" className="icon-text-button" onClick={retry} disabled={loading}><RefreshCw className={loading ? 'spin' : ''} size={14} />刷新</button>
          </div>
        </div>

        {result ? (
          <div className="ranking-coverage" aria-label="数据覆盖情况">
            <div><span>符合股票范围</span><strong>{count(result.coverage.eligibleSecurities)}</strong><small>基础筛选后可参与</small></div>
            <div><span>实际评估股票</span><strong>{count(result.coverage.evaluatedSecurities)}</strong><small>产生有效收益记录</small></div>
            <div><span>{result.mode === 'rolling' ? '实际计算区间' : '完整统计区间'}</span><strong className="ranking-date-value">{effectivePeriod(result).end}</strong><small>{effectivePeriod(result).start} 起 · {result.mode === 'rolling' ? `${result.window ?? applied.window} 个交易日` : '首尾收盘价'}</small></div>
            <div><span>数据不足</span><strong>{count(result.coverage.insufficientDataSecurities)}</strong><small>{dailyStatus?.coveragePct == null && result.coverage.coveragePct == null ? `另排除 ${count(result.coverage.excludedSecurities)} 只` : `日线覆盖 ${(dailyStatus?.coveragePct ?? result.coverage.coveragePct ?? 0).toFixed(1)}%`}</small></div>
          </div>
        ) : null}

        {loading ? (
          <div className="ranking-loading" role="status"><LoaderCircle className="spin" size={21} /><span><b>正在计算全市场排名</b><small>{applied.mode === 'rolling' ? `读取截至所选日期的最近 ${applied.window} 个交易日。` : '按所选完整区间计算。'}</small></span></div>
        ) : error ? (
          <RankingEmptyState error={error} onRetry={retry} />
        ) : result?.items.length ? (
          <div className="product-table-wrap ranking-table-wrap">
            <table className="product-table ranking-table">
              <thead><tr><th>排名</th><th>股票</th><th className="numeric">{result.mode === 'rolling' ? `最近 ${result.window ?? applied.window} 日涨跌幅` : '区间涨跌幅'}</th><th>实际统计区间</th><th className="numeric">起止收盘价</th><th className="numeric">交易日</th><th className="numeric">区间振幅</th><th className="numeric">区间最高</th><th className="numeric">区间最低</th></tr></thead>
              <tbody>{result.items.map((item) => {
                const tone = item.returnPct > 0 ? 'positive' : item.returnPct < 0 ? 'negative' : 'flat'
                return (
                  <tr key={`${item.symbol}-${item.startDate}-${item.endDate}`}>
                    <td><span className={`ranking-position ${item.rank <= 3 ? `top-${item.rank}` : ''}`}>{item.rank}</span></td>
                    <td><div className="ranking-security"><b>{item.name ?? '名称缺失'}</b><code>{item.symbol}</code></div></td>
                    <td className={`numeric ranking-return ${tone}`}>{item.returnPct >= 0 ? <ArrowUpRight size={14} /> : <ArrowDownRight size={14} />}<strong>{percent(item.returnPct)}</strong></td>
                    <td><div className="ranking-period"><b>{item.startDate}</b><span>至</span><b>{item.endDate}</b></div></td>
                    <td className="numeric mono"><span className="ranking-price-pair">¥{price(item.startClose)}<i>→</i>¥{price(item.endClose)}</span></td>
                    <td className="numeric mono">{item.tradingDays}</td>
                    <td className="numeric mono">{item.amplitudePct.toFixed(2)}%</td>
                    <td className={`numeric mono ${item.highReturnPct > 0 ? 'positive' : item.highReturnPct < 0 ? 'negative' : ''}`}>{percent(item.highReturnPct)}</td>
                    <td className={`numeric mono ${item.lowReturnPct > 0 ? 'positive' : item.lowReturnPct < 0 ? 'negative' : ''}`}>{percent(item.lowReturnPct)}</td>
                  </tr>
                )
              })}</tbody>
            </table>
          </div>
        ) : (
          <RankingEmptyState />
        )}
      </section>
    </div>
  )
}
