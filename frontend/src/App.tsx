import { useEffect, useMemo, useState } from 'react'
import {
  BarChart3,
  BookOpenCheck,
  BrainCircuit,
  ChartCandlestick,
  ChevronRight,
  Database,
  FlaskConical,
  LayoutDashboard,
  Menu,
  Search,
  Settings,
  ShieldCheck,
  Target,
  X,
} from 'lucide-react'
import { fetchDataStatus, fetchStrategies } from './api'
import ReplayWorkspace from './ReplayWorkspace'
import ReturnRankingPage from './ReturnRankingPage'
import {
  BacktestLab,
  Dashboard,
  DataCenter,
  ReviewCenter,
  SettingsPage,
  StrategyCenter,
  StrategyDetailPage,
  TrainingLab,
} from './WorkspacePages'
import type { StrategySummary } from './types'

export type PageKey = 'dashboard' | 'ranking' | 'strategies' | 'backtest' | 'training' | 'replay' | 'review' | 'data' | 'settings'

const NAV_ITEMS: Array<{
  key: PageKey
  label: string
  description: string
  icon: typeof LayoutDashboard
}> = [
  { key: 'dashboard', label: '总览', description: '研究工作台', icon: LayoutDashboard },
  { key: 'ranking', label: '涨跌排名', description: '近期与区间榜单', icon: BarChart3 },
  { key: 'strategies', label: '策略中心', description: '规则与表现', icon: Target },
  { key: 'backtest', label: '回测实验室', description: '验证与对比', icon: FlaskConical },
  { key: 'training', label: '盲测训练', description: '训练决策能力', icon: BrainCircuit },
  { key: 'replay', label: '自由回放', description: '逐日模拟交易', icon: ChartCandlestick },
  { key: 'review', label: '交易复盘', description: '决策与绩效', icon: BookOpenCheck },
  { key: 'data', label: '数据中心', description: '数据覆盖与状态', icon: Database },
]

const TITLES: Record<PageKey, { eyebrow: string; title: string; subtitle: string }> = {
  dashboard: { eyebrow: 'WORKSPACE', title: '研究总览', subtitle: '把策略验证、盲测训练和交易复盘放在同一条工作流里。' },
  ranking: { eyebrow: 'MARKET RANKING', title: '涨跌排名', subtitle: '查看截至所选日期的近期涨跌幅，或比较完整区间表现。' },
  strategies: { eyebrow: 'STRATEGIES', title: '策略中心', subtitle: '管理策略规则，查看机械执行与人工筛选的差异。' },
  backtest: { eyebrow: 'BACKTEST', title: '回测实验室', subtitle: '按当时可见的数据运行回测，保存可重复的实验结果。' },
  training: { eyebrow: 'TRAINING', title: '盲测训练', subtitle: '隐藏未来走势，在真实历史信号上锁定你的判断。' },
  replay: { eyebrow: 'REPLAY', title: '自由回放', subtitle: '选择任意股票和日期，按收盘价完成模拟交易。' },
  review: { eyebrow: 'REVIEW', title: '交易复盘', subtitle: '从结果回到决策过程，识别稳定优势和重复错误。' },
  data: { eyebrow: 'DATA', title: '数据中心', subtitle: '查看行情、财务、估值与训练数据的可用状态。' },
  settings: { eyebrow: 'SETTINGS', title: '系统设置', subtitle: '管理模拟账户初始资金和交易费用口径。' },
}

const parseRoute = () => {
  const value = window.location.hash.replace(/^#\/?/, '') || 'dashboard'
  if (value.startsWith('strategy/')) return { page: 'strategies' as PageKey, strategyId: value.split('/')[1] }
  const [base, query = ''] = value.split('?')
  const isKnown = NAV_ITEMS.some((item) => item.key === base) || base === 'settings'
  return { page: isKnown ? base as PageKey : 'dashboard', strategyId: new URLSearchParams(query).get('strategy') }
}

export default function App() {
  const initialRoute = parseRoute()
  const [page, setPage] = useState<PageKey>(initialRoute.page)
  const [strategyId, setStrategyId] = useState<string | null>(initialRoute.strategyId)
  const [strategies, setStrategies] = useState<StrategySummary[]>([])
  const [strategiesLoading, setStrategiesLoading] = useState(true)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [dataService, setDataService] = useState<'checking' | 'connected' | 'error'>('checking')

  const reloadStrategies = () => {
    setStrategiesLoading(true)
    fetchStrategies().then(setStrategies).finally(() => setStrategiesLoading(false))
  }

  useEffect(reloadStrategies, [])

  useEffect(() => {
    fetchDataStatus().then((status) => setDataService(status ? 'connected' : 'error'))
  }, [])

  useEffect(() => {
    const onHashChange = () => {
      const route = parseRoute()
      setPage(route.page)
      setStrategyId(route.strategyId)
    }
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  const navigate = (nextPage: PageKey) => {
    window.location.hash = nextPage
    setMobileNavOpen(false)
  }

  const openStrategy = (id: string) => {
    window.location.hash = `strategy/${id}`
    setMobileNavOpen(false)
  }

  const activeNav = page
  const title = TITLES[activeNav]
  const selectedStrategy = useMemo(
    () => strategies.find((strategy) => strategy.id === strategyId) ?? null,
    [strategies, strategyId],
  )

  return (
    <div className="workspace-shell">
      <button className="mobile-nav-trigger" type="button" onClick={() => setMobileNavOpen(true)} aria-label="打开导航">
        <Menu size={20} />
      </button>

      <aside className={`sidebar ${mobileNavOpen ? 'mobile-open' : ''}`}>
        <div className="sidebar-brand">
          <div className="brand-mark" aria-hidden="true"><span /><span /><span /><span /></div>
          <div><strong>AlphaReplay</strong><small>策略回放实验室</small></div>
          <button type="button" className="mobile-nav-close" onClick={() => setMobileNavOpen(false)} aria-label="关闭导航"><X size={18} /></button>
        </div>

        <div className="sidebar-context">
          <span>本地研究空间</span>
          <strong><i /> A股历史数据库</strong>
        </div>

        <nav className="primary-nav" aria-label="主导航">
          <span className="nav-section-label">研究工作流</span>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon
            return (
              <button key={item.key} type="button" className={activeNav === item.key ? 'active' : ''} onClick={() => navigate(item.key)}>
                <Icon size={17} strokeWidth={1.8} />
                <span><b>{item.label}</b><small>{item.description}</small></span>
                {activeNav === item.key && <ChevronRight size={14} />}
              </button>
            )
          })}
        </nav>

        <div className="sidebar-footer">
          <div className="privacy-card"><ShieldCheck size={16} /><span><b>未来行情隔离</b><small>训练样本仅显示当时信息</small></span></div>
          <button type="button" className={activeNav === 'settings' ? 'active' : ''} onClick={() => navigate('settings')}><Settings size={16} />系统设置</button>
        </div>
      </aside>

      {mobileNavOpen && <button className="nav-scrim" type="button" onClick={() => setMobileNavOpen(false)} aria-label="关闭导航" />}

      <div className="workspace-stage">
        <header className="workspace-topbar">
          <div className="page-heading">
            <span>{title.eyebrow}</span>
            <div><h1>{page === 'strategies' && strategyId && selectedStrategy ? selectedStrategy.name : title.title}</h1><p>{page === 'strategies' && strategyId && selectedStrategy ? selectedStrategy.description : title.subtitle}</p></div>
          </div>
          <div className="topbar-actions">
            <button type="button" className="global-search" onClick={() => navigate('strategies')}><Search size={16} /><span>查找策略</span></button>
            <div className={`data-status ${dataService}`}><i /><span>数据服务<b>{dataService === 'connected' ? '已连接' : dataService === 'error' ? '连接异常' : '检查中'}</b></span></div>
          </div>
        </header>

        <main className={`workspace-main page-${activeNav}`}>
          {page === 'strategies' && strategyId ? (
            <StrategyDetailPage strategyId={strategyId} summary={selectedStrategy} onBack={() => navigate('strategies')} onNavigate={(target) => { window.location.hash = `${target}?strategy=${strategyId}` }} />
          ) : page === 'dashboard' ? (
            <Dashboard strategies={strategies} loading={strategiesLoading} onNavigate={navigate} onOpenStrategy={openStrategy} />
          ) : page === 'ranking' ? (
            <ReturnRankingPage />
          ) : page === 'strategies' ? (
            <StrategyCenter strategies={strategies} loading={strategiesLoading} onOpenStrategy={openStrategy} onRefresh={reloadStrategies} />
          ) : page === 'backtest' ? (
            <BacktestLab strategies={strategies} loading={strategiesLoading} initialStrategyId={strategyId} />
          ) : page === 'training' ? (
            <TrainingLab strategies={strategies} loading={strategiesLoading} initialStrategyId={strategyId} />
          ) : page === 'replay' ? (
            <ReplayWorkspace />
          ) : page === 'review' ? (
            <ReviewCenter onNavigate={navigate} />
          ) : page === 'data' ? (
            <DataCenter />
          ) : (
            <SettingsPage />
          )}
        </main>
      </div>
    </div>
  )
}
