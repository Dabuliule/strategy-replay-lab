export type Bar = {
  date: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  amount: number | null
  changePct: number | null
  turnoverRate: number | null
  ma5: number | null
  ma10: number | null
  ma20: number | null
  ma60: number | null
  volumeMa5: number | null
  volumeMa20: number | null
  macdDif: number | null
  macdDea: number | null
  macdHist: number | null
  kdjK: number | null
  kdjD: number | null
  kdjJ: number | null
}

export type Quote = {
  close: number
  change: number
  changePct: number
  open: number
  high: number
  low: number
  amount: number | null
  turnoverRate: number | null
}

export type Position = {
  symbol: string
  name: string | null
  quantity: number
  averageCost: number
  dilutedCost: number
  markPrice: number
  marketValue: number
  unrealizedPnl: number
  positionPnl: number
  returnPct: number | null
}

export type Trade = {
  id: number
  date: string
  symbol: string
  name: string | null
  side: 'buy' | 'sell'
  price: number
  quantity: number
  grossAmount: number
  totalFee: number
  realizedPnl: number | null
  strategyTag: string
  note: string
}

export type StrategyTagStatistics = {
  tag: string
  trades: number
  sellTrades: number
  realizedPnl: number
  winRatePct: number | null
  fees: number
}

export type TradeStatistics = {
  totalTrades: number
  buyTrades: number
  sellTrades: number
  realizedPnl: number
  totalFees: number
  winRatePct: number | null
  averageWin: number | null
  averageLoss: number | null
  profitLossRatio: number | null
  profitFactor: number | null
  maximumWin: number | null
  maximumLoss: number | null
  averageHoldingDays: number | null
  maximumDrawdownPct: number
  strategyTags: StrategyTagStatistics[]
}

export type ReplayState = {
  symbol: string
  name: string | null
  identityRevealed: boolean
  date: string
  canPrevious: boolean
  canNext: boolean
  bars: Bar[]
  quote: Quote
  account: {
    cash: number
    market_value: number
    equity: number
    total_pnl: number
    total_return_pct: number
  }
  positions: Position[]
  trades: Trade[]
  chartTrades: Trade[]
  statistics: TradeStatistics
  maxBuyQuantity: number
  sellableQuantity: number
  fees: {
    commissionRate: number
    transferRate: number
    sellStampRate: number
  }
}

export type Security = { symbol: string; name: string | null }

export type ReturnRankingMode = 'rolling' | 'range'

export type ReturnRankingDirection = 'gainers' | 'losers'

export type ReturnRankingItem = {
  rank: number
  symbol: string
  name: string | null
  startDate: string
  endDate: string
  startClose: number
  endClose: number
  returnPct: number
  tradingDays: number
  amplitudePct: number
  highReturnPct: number
  lowReturnPct: number
}

export type ReturnRankingResponse = {
  mode: ReturnRankingMode
  direction: ReturnRankingDirection
  startDate: string
  endDate: string
  effectiveStartDate?: string | null
  effectiveEndDate?: string | null
  window: number | null
  limit: number
  coverage: {
    eligibleSecurities: number
    evaluatedSecurities: number
    excludedSecurities: number
    insufficientDataSecurities: number
    candidateSegments: number
    earliestDate: string | null
    latestDate: string | null
    marketSessionCount?: number | null
    coverageDate?: string | null
    latestCompleteDate?: string | null
    coveragePct?: number | null
    complete?: boolean
    stale?: boolean
    isStale?: boolean
    message?: string | null
  }
  items: ReturnRankingItem[]
}

export type StrategyStatus = 'ready' | 'draft' | 'archived'

export type StrategySummary = {
  id: string
  name: string
  shortName: string
  description: string
  status: StrategyStatus
  period: { start: string | null; end: string | null }
  signalCount: number | null
  trainedCount: number
  primaryHorizonLabel: string
  defaultParameters: StrategyParameter[]
}

export type StrategyParameter = {
  key: string
  label: string
  type: 'number' | 'integer' | 'select' | 'boolean' | 'text'
  default: string | number | boolean
  min?: number
  max?: number
  options?: Array<{ label: string; value: string | number }>
}

export type StrategyDetail = StrategySummary & {
  rules: string[]
  availableHorizons: number[]
  backtestSummary: BacktestSummary | null
  trainingSummary?: TrainingSummary
}

export type BacktestSummary = {
  samples: number
  stocks: number
  winRatePct: number | null
  meanReturnPct: number | null
  medianReturnPct: number | null
  profitFactor: number | null
  bestReturnPct: number | null
  worstReturnPct: number | null
  evaluationLabel?: string
}

export type BacktestSignal = {
  sampleId: string
  signalDate: string
  symbol: string
  name: string | null
  entryPrice: number
  outcomeReturnPct: number | null
  exitDate?: string | null
  exitPrice?: number | null
  exitReason?: string | null
  holdingDays?: number | null
  metrics: Record<string, string | number | boolean | null>
}

export type BacktestRun = {
  runId: string
  strategyId: string
  createdAt: string
  parameters: Record<string, string | number | boolean>
  summary: BacktestSummary
  yearly: Array<Record<string, string | number | null>>
  signals: {
    items: BacktestSignal[]
    page: number
    pageSize: number
    total: number
  }
}

export type TrainingSummary = {
  decided: number
  bought: number
  skipped: number
  buyWinRatePct: number | null
  avoidRatePct: number | null
  decisionAccuracyPct: number | null
  buyMeanReturnPct: number | null
  categories: {
    boughtUp: number
    boughtDown: number
    skippedUp: number
    skippedDown: number
  }
}

export type TrainingSession = {
  id?: string
  sessionId?: string
  strategyId: string
  [key: string]: unknown
}

export type TrainingSample = {
  sessionId: string
  index: number
  total: number
  sample: {
    sampleId: string
    signalDate: string
    symbol: string | null
    name: string | null
    entryPrice: number
    bars: Bar[]
    signalMetrics: Record<string, string | number | boolean | null>
    identityRevealed: boolean
    decisionLocked: boolean
  }
}

export type TrainingOutcome = {
  outcomeReturnPct: number
  outcomeLabel: string
  classification: string
  exitDate: string | null
  exitPrice: number | null
  exitReason?: string | null
}

export type ReviewSummary = {
  asOf: string | null
  account: ReplayState['account']
  positions: Position[]
  trading: TradeStatistics
  training: {
    decided: number
    decisionAccuracyPct: number | null
    categories: TrainingSummary['categories']
    strategies: Array<TrainingSummary & { strategyId: string; sessions: number }>
  }
}

export type DataStatus = {
  datasets: {
    daily: {
      status: string
      securities: number
      files: number
      latestDate: string | null
      expectedLatestDate?: string | null
      universeDate?: string | null
      universeStale?: boolean
      coverageDate?: string | null
      coveredSecurities?: number
      totalSecurities?: number
      coveragePct?: number | null
      complete?: boolean
      stale?: boolean
      message?: string | null
      runId?: string | null
      processedSymbols?: number
      succeededSymbols?: number
      failedSymbols?: number
      ambiguousSymbols?: number
      failureSamples?: Array<{ symbol: string; error: string }>
      nextRunAt?: string | null
    }
    valuation: { status: string; securities: number; files: number; latestDate: string | null }
    spot: { status: string; snapshots: number; securities: number; latestDate: string | null }
    minute1m: {
      status: 'disabled' | 'pending' | 'running' | 'ready' | 'failed' | 'interrupted'
      enabled: boolean
      frequency: '1m'
      schemaVersion: number
      schemaColumns: string[]
      provider: string
      scope: string
      securities: number
      files: number
      rows: number
      sizeBytes: number
      latestDate: string | null
      runId: string | null
      startedAt: string | null
      finishedAt: string | null
      nextRunAt: string | null
      totalSymbols: number
      processedSymbols: number
      succeededSymbols: number
      failedSymbols: number
      emptySymbols: number
      rowsAdded: number
      message: string
      failureSamples: Array<{ symbol: string; error: string }>
      watchedSymbols: string[]
      liveStatus: 'waiting' | 'running' | 'ready' | 'failed'
      liveLastStartedAt: string | null
      liveLastFinishedAt: string | null
      liveLastSuccessAt: string | null
      liveMessage: string
    }
  }
  journal: {
    exists: boolean
    trades: number
    totalTrades: number
    voidedTrades: number
    lastTradeDate: string | null
    sizeBytes: number
  }
  research: { backtestRuns: number; trainingSessions: number; decisions: number }
}

export type DataRefreshJob = {
  jobId: string
  dataset: string
  status: 'queued' | 'running' | 'completed' | 'failed'
  createdAt: string
  startedAt: string | null
  finishedAt: string | null
  message: string | null
  result: unknown
}
