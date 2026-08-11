import type {
  BacktestRun,
  DataRefreshJob,
  DataStatus,
  ReplayState,
  ReturnRankingDirection,
  ReturnRankingMode,
  ReturnRankingResponse,
  ReviewSummary,
  Security,
  StrategyDetail,
  StrategySummary,
  TrainingOutcome,
  TrainingSample,
  TrainingSession,
  TrainingSummary,
} from './types'

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => ({ detail: '请求失败' }))
    throw new Error(payload.detail ?? '请求失败')
  }
  return response.json() as Promise<T>
}

async function optionalRequest<T>(url: string, init?: RequestInit): Promise<T | null> {
  try {
    return await request<T>(url, init)
  } catch {
    return null
  }
}

export async function fetchSecurities(reveal: boolean): Promise<Security[]> {
  const payload = await request<{ items: Security[] }>(`/api/securities?reveal=${reveal}`)
  return payload.items
}

export function fetchReplay(options: {
  symbol: string
  date?: string
  offset?: -1 | 0 | 1
  window: string
  reveal: boolean
  signal?: AbortSignal
}): Promise<ReplayState> {
  const params = new URLSearchParams({
    symbol: options.symbol,
    window: options.window,
    reveal: String(options.reveal),
  })
  if (options.date) params.set('date', options.date)
  if (options.offset) params.set('offset', String(options.offset))
  return request<ReplayState>(`/api/replay?${params}`, { signal: options.signal })
}

export function submitTrade(payload: {
  symbol: string
  trade_date: string
  side: 'buy' | 'sell'
  quantity: number
  strategy_tag: string
  note: string
}): Promise<{ tradeId: number; message: string }> {
  return request('/api/trades', { method: 'POST', body: JSON.stringify(payload) })
}

export function voidLastTrade(): Promise<{ tradeId: number; message: string }> {
  return request('/api/trades/void-last', { method: 'POST' })
}

export function setInitialCash(value: number): Promise<{ message?: string }> {
  return request('/api/account/initial-cash', { method: 'POST', body: JSON.stringify({ value }) })
}

export function fetchDataStatus(): Promise<DataStatus | null> {
  return optionalRequest<DataStatus>('/api/data/status')
}

export function refreshData(dataset: 'spot' | 'daily', force = false): Promise<DataRefreshJob | null> {
  return optionalRequest<DataRefreshJob>('/api/data/refresh', { method: 'POST', body: JSON.stringify({ dataset, force }) })
}

export function fetchDataRefreshJob(jobId: string): Promise<DataRefreshJob | null> {
  return optionalRequest<DataRefreshJob>(`/api/data/jobs/${encodeURIComponent(jobId)}`)
}

export function fetchReviewSummary(): Promise<ReviewSummary> {
  return request<ReviewSummary>('/api/review/summary')
}

export function fetchReturnRankings(options: {
  mode: ReturnRankingMode
  direction: ReturnRankingDirection
  startDate: string
  endDate: string
  window: number
  limit: number
  signal?: AbortSignal
}): Promise<ReturnRankingResponse> {
  // N 日榜只有一个共同截止点。startDate 仅为兼容仍要求该参数的接口，
  // 真正的起始交易日由服务端按 endDate 和 window 统一解析。
  const startDate = options.mode === 'rolling' ? options.endDate : options.startDate
  const params = new URLSearchParams({
    mode: options.mode,
    direction: options.direction,
    startDate,
    endDate: options.endDate,
    window: String(options.window),
    limit: String(options.limit),
  })
  type RankingEnvelope = {
    parameters: Pick<ReturnRankingResponse, 'mode' | 'direction' | 'startDate' | 'endDate' | 'effectiveStartDate' | 'effectiveEndDate' | 'window' | 'limit'>
    coverage: ReturnRankingResponse['coverage']
    items: ReturnRankingResponse['items']
  }
  return request<ReturnRankingResponse | RankingEnvelope>(`/api/rankings/returns?${params}`, { signal: options.signal })
    .then((payload) => 'parameters' in payload ? {
      ...payload.parameters,
      coverage: payload.coverage,
      items: payload.items,
    } : payload)
}

// These endpoints belong to the strategy workspace. Keeping them optional lets the
// Web shell ship independently while older local data services remain compatible.
export async function fetchStrategies(): Promise<StrategySummary[]> {
  const payload = await optionalRequest<{ items: StrategySummary[] }>('/api/strategies')
  return payload?.items ?? []
}

export function fetchStrategyDetail(strategyId: string): Promise<StrategyDetail | null> {
  return optionalRequest<StrategyDetail>(`/api/strategies/${encodeURIComponent(strategyId)}`)
}

export function createBacktest(payload: {
  strategyId: string
  startDate?: string
  endDate?: string
  parameters?: Record<string, string | number | boolean>
  page?: number
  pageSize?: number
}): Promise<BacktestRun | null> {
  return optionalRequest<BacktestRun>('/api/backtests', { method: 'POST', body: JSON.stringify(payload) })
}

export function fetchBacktest(runId: string): Promise<BacktestRun | null> {
  return optionalRequest<BacktestRun>(`/api/backtests/${encodeURIComponent(runId)}`)
}

export function createTrainingSession(payload: {
  strategyId: string
  startDate?: string
  endDate?: string
  mode?: 'random' | 'chronological'
  seed?: number
}): Promise<TrainingSession | null> {
  return optionalRequest<TrainingSession>('/api/training/sessions', { method: 'POST', body: JSON.stringify(payload) })
}

export function fetchTrainingSample(sessionId: string, revealIdentity = false): Promise<TrainingSample | null> {
  return optionalRequest<TrainingSample>(`/api/training/sessions/${encodeURIComponent(sessionId)}/sample?revealIdentity=${revealIdentity}`)
}

export function submitTrainingDecision(sessionId: string, payload: {
  sampleId: string
  decision: 'buy' | 'skip'
  confidence: number
  reasons: string[]
  riskNote?: string
  note?: string
  positionPct?: number
}): Promise<{ message?: string } | null> {
  return optionalRequest(`/api/training/sessions/${encodeURIComponent(sessionId)}/decisions`, { method: 'POST', body: JSON.stringify(payload) })
}

export function fetchTrainingOutcome(sessionId: string): Promise<TrainingOutcome | null> {
  return optionalRequest<TrainingOutcome>(`/api/training/sessions/${encodeURIComponent(sessionId)}/outcome`)
}

export function advanceTrainingSession(sessionId: string): Promise<TrainingSample | null> {
  return optionalRequest<TrainingSample>(`/api/training/sessions/${encodeURIComponent(sessionId)}/advance`, { method: 'POST' })
}

export function fetchTrainingSummary(sessionId: string): Promise<TrainingSummary | null> {
  return optionalRequest<TrainingSummary>(`/api/training/sessions/${encodeURIComponent(sessionId)}/summary`)
}
