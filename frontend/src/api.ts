import type {
  BacktestRun,
  DataRefreshJob,
  DataStatus,
  ReplayState,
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

export function refreshData(dataset: 'spot', force = false): Promise<DataRefreshJob | null> {
  return optionalRequest<DataRefreshJob>('/api/data/refresh', { method: 'POST', body: JSON.stringify({ dataset, force }) })
}

export function fetchDataRefreshJob(jobId: string): Promise<DataRefreshJob | null> {
  return optionalRequest<DataRefreshJob>(`/api/data/jobs/${encodeURIComponent(jobId)}`)
}

export function fetchReviewSummary(): Promise<ReviewSummary> {
  return request<ReviewSummary>('/api/review/summary')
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
