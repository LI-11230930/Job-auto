import { Suspense, lazy, useCallback, useEffect, useState } from 'react'
import { ArrowLeft, Moon, RefreshCw, Search, Sun } from 'lucide-react'
import { api } from './lib/api'
import { cn } from './lib/utils'
import { AstrolabeHub, type HubMetrics } from './components/AstrolabeHub'
import { CommandPalette, type NavTab } from './components/ui/CommandPalette'
import { Kbd } from './components/ui/Kbd'
import { ToastStack, type ToastMessage } from './components/ui/Toast'

const ReviewView = lazy(() => import('./views/ReviewView').then((m) => ({ default: m.ReviewView })))
const DataDashboardView = lazy(() =>
  import('./views/DataDashboardView').then((m) => ({ default: m.DataDashboardView })),
)
const QueueView = lazy(() => import('./views/QueueView').then((m) => ({ default: m.QueueView })))
const InsightsView = lazy(() =>
  import('./views/InsightsView').then((m) => ({ default: m.InsightsView })),
)
const InboxView = lazy(() => import('./views/InboxView').then((m) => ({ default: m.InboxView })))
const SettingsView = lazy(() =>
  import('./views/SettingsView').then((m) => ({ default: m.SettingsView })),
)

export type StudioTheme = 'dark' | 'light'

const VALID_TABS: readonly NavTab[] = ['review', 'data', 'queue', 'insights', 'inbox', 'settings']

function parseHashTab(): NavTab | null {
  const raw = window.location.hash.replace(/^#\/?/, '').trim().toLowerCase()
  return (VALID_TABS as readonly string[]).includes(raw) ? (raw as NavTab) : null
}

export default function App() {
  const [activeTab, setActiveTab] = useState<NavTab | null>(() => parseHashTab())
  const [phase, setPhase] = useState<'hub' | 'entering' | 'detail' | 'returning'>(() =>
    parseHashTab() ? 'detail' : 'hub',
  )
  const [hubRising, setHubRising] = useState(false)

  const [theme, setTheme] = useState<StudioTheme>(() => {
    try {
      const saved = localStorage.getItem('job_auto_theme')
      return saved === 'light' ? 'light' : 'dark'
    } catch {
      return 'dark'
    }
  })

  const [cmdOpen, setCmdOpen] = useState(false)
  const [toasts, setToasts] = useState<ToastMessage[]>([])
  const [refreshSignal, setRefreshSignal] = useState(0)
  const [syncing, setSyncing] = useState(false)
  const [metrics, setMetrics] = useState<HubMetrics>({
    reviewCount: 0,
    topScore: 0,
    topCompany: '',
    activeJobs: 0,
    recent24h: 0,
    uniqueCompanies: 0,
    trendPoints: [],
    queueCount: 0,
    queueBreakdown: { todo: 0, submitted: 0, exam: 0, interview: 0 },
    convRate: 0,
    alertCount: 0,
    unreadCount: 0,
    modelLabel: 'Gemini 3.8 Flash',
  })

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    try {
      localStorage.setItem('job_auto_theme', theme)
    } catch {
      // ignore storage errors
    }
  }, [theme])

  const pushToast = useCallback((text: string, tone: 'ok' | 'error' | 'info' = 'info') => {
    const id = Date.now() + Math.floor(Math.random() * 1000)
    setToasts((prev) => [...prev.slice(-3), { id, text, tone }])
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id))
    }, 3200)
  }, [])

  const syncHubMetrics = useCallback(async () => {
    try {
      const [pkgRes, dashRes, appsRes, s5Res, notifRes, setRes] = await Promise.allSettled([
        api.fetchPackages({ decision: 'all', job_type: 'all' }),
        api.fetchJobsDashboard({ status: 'active', limit: 1 }),
        api.fetchApplications({}),
        api.fetchStage5Overview(7),
        api.fetchNotifications(true),
        api.fetchSettings(),
      ])

      setMetrics((prev) => {
        const next = { ...prev }
        if (pkgRes.status === 'fulfilled') {
          const pkgs = pkgRes.value.packages ?? []
          next.reviewCount = pkgs.length
          next.topScore = pkgs[0]?.score ? Number(pkgs[0].score) : 0
          next.topCompany = pkgs[0]?.company || ''
          next.queueCount = pkgRes.value.applications_count ?? prev.queueCount
        }
        if (dashRes.status === 'fulfilled') {
          const d = dashRes.value
          next.activeJobs = d.summary?.active_jobs ?? 0
          next.recent24h = d.summary?.recent_24h ?? 0
          next.uniqueCompanies = d.summary?.unique_companies ?? 0
          next.trendPoints = (d.breakdowns?.daily_trend ?? []).map((pt) => pt.count)
        }
        if (appsRes.status === 'fulfilled') {
          const apps = appsRes.value.applications ?? []
          next.queueCount = apps.length
          next.queueBreakdown = {
            todo: apps.filter((a) => a.status === '待提交').length,
            submitted: apps.filter((a) => a.status === '已投递').length,
            exam: apps.filter((a) => ['笔试中', '测评中', '待笔试'].includes(a.status)).length,
            interview: apps.filter((a) => ['面试中', '已Offer', 'Offer'].includes(a.status)).length,
          }
        }
        if (s5Res.status === 'fulfilled') {
          next.convRate = Number(s5Res.value.weekly_report?.funnel?.rates?.submission_rate_pct ?? 0)
          next.alertCount = Number(s5Res.value.reminders?.total_alerts ?? 0)
        }
        if (notifRes.status === 'fulfilled') {
          next.unreadCount = notifRes.value.unread_count ?? 0
        }
        if (setRes.status === 'fulfilled') {
          const model = setRes.value.llm?.default_model || 'gemini-3.8-flash'
          next.modelLabel = `${model} · 本地配置`
        }
        return next
      })
    } catch {
      // non-fatal hub sync
    }
  }, [])

  useEffect(() => {
    void syncHubMetrics()
  }, [syncHubMetrics, refreshSignal])

  const enterModule = useCallback((tab: NavTab) => {
    if (phase === 'entering' || phase === 'returning') return
    if (activeTab === tab && phase === 'detail') return
    setPhase('entering')
    setTimeout(() => {
      setActiveTab(tab)
      setPhase('detail')
      if (window.location.hash !== `#${tab}`) {
        window.history.replaceState(null, '', `#${tab}`)
      }
    }, 185)
  }, [activeTab, phase])

  const returnToHub = useCallback(() => {
    if (phase !== 'detail') return
    setPhase('returning')
    setTimeout(() => {
      setActiveTab(null)
      setPhase('hub')
      setHubRising(true)
      window.history.replaceState(null, '', window.location.pathname + window.location.search)
      void syncHubMetrics()
      setTimeout(() => setHubRising(false), 360)
    }, 185)
  }, [phase, syncHubMetrics])

  useEffect(() => {
    const onHashChange = () => {
      const target = parseHashTab()
      if (target) enterModule(target)
      else returnToHub()
    }
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [enterModule, returnToHub])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setCmdOpen((v) => !v)
        return
      }
      if (e.key === 'Escape' && !cmdOpen && phase === 'detail') {
        const tag = (e.target as HTMLElement | null)?.tagName
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
        returnToHub()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [cmdOpen, phase, returnToHub])

  const handleQuickAction = useCallback(
    async (action: 'seed' | 'expand' | 'batch_check' | 'archive_expired' | 'prepare_delivery') => {
      try {
        if (action === 'seed') {
          await api.seedDemoWorkspace()
          pushToast('已载入中性示例数据', 'ok')
          setRefreshSignal((s) => s + 1)
        } else if (action === 'expand') {
          setSyncing(true)
          pushToast('正在同步公开源与 Edge 标签页...', 'info')
          await api.triggerExpandOnly()
          pushToast('公开源与 Edge 采集完成', 'ok')
          setRefreshSignal((s) => s + 1)
        } else if (action === 'batch_check') {
          const r = await api.batchFreeCompanyCheck(50)
          pushToast(`免费背调完成：核验 ${r.processed} 家企业`, 'ok')
          setRefreshSignal((s) => s + 1)
        } else if (action === 'archive_expired') {
          const r = await api.archiveExpiredJobs()
          pushToast(`已归档 ${r.archived} 条过期岗位`, 'ok')
          setRefreshSignal((s) => s + 1)
        }
      } catch (err) {
        pushToast(err instanceof Error ? err.message : '执行失败', 'error')
      } finally {
        setSyncing(false)
      }
    },
    [pushToast],
  )

  const inHub = phase === 'hub' || phase === 'entering'

  return (
    <div className="astrolabe-backdrop flex h-screen w-screen flex-col overflow-hidden text-[var(--text-primary)]">
      {/* Minimal Hub Header (hidden inside module views so only "← 返回入口" remains) */}
      {inHub && (
        <header className="z-20 flex h-14 shrink-0 items-center justify-between px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[var(--accent)] shadow-xs">
              <span className="font-mono-num text-[14px] font-bold text-white">J</span>
            </div>
            <div className="leading-tight">
              <div className="flex items-center gap-1.5 text-[14px] font-semibold tracking-tight text-[var(--text-primary)]">
                Job-auto
                <span className="inline-flex h-1.5 w-1.5 rounded-full bg-[var(--emerald)]" title="本地离线 · 零第三方统计" />
              </div>
              <div className="text-[11px] text-[var(--text-muted)]">本地优先 · 智能求职桌面工作台</div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setCmdOpen(true)}
              className="inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              <Search className="h-3.5 w-3.5 text-[var(--accent)]" />
              <span className="hidden md:inline">快捷指令</span>
              <Kbd>Ctrl+K</Kbd>
            </button>

            <button
              type="button"
              onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
              aria-label={theme === 'dark' ? '切换浅色模式' : '切换深色模式'}
              title={theme === 'dark' ? '切换浅色模式' : '切换深色模式'}
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              {theme === 'dark' ? (
                <>
                  <Sun className="h-3.5 w-3.5 text-[var(--amber)]" />
                  <span className="hidden sm:inline">浅色</span>
                </>
              ) : (
                <>
                  <Moon className="h-3.5 w-3.5 text-[var(--accent)]" />
                  <span className="hidden sm:inline">深色</span>
                </>
              )}
            </button>

            <button
              type="button"
              disabled={syncing}
              onClick={() => void handleQuickAction('expand')}
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:border-[var(--border-strong)] cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={cn('h-3.5 w-3.5 text-[var(--emerald)]', syncing && 'animate-spin')} />
              <span className="hidden lg:inline">{syncing ? '同步中' : '增量同步'}</span>
            </button>
          </div>
        </header>
      )}

      {/* Main Spatial Viewport */}
      <main className="relative flex-1 min-h-0 w-full overflow-hidden">
        {inHub ? (
          <div className="h-full w-full px-6 pb-5 pt-1">
            <AstrolabeHub
              metrics={metrics}
              sinking={phase === 'entering'}
              rising={hubRising}
              onEnterModule={enterModule}
            />
          </div>
        ) : (
          <div className="mx-auto flex h-full w-full max-w-[1360px] flex-col px-6 pb-4 pt-3.5">
            {/* Ultra-Minimal Detail Top Bar: ONLY Return Entrance */}
            <div className="mb-3 flex shrink-0 items-center">
              <button
                type="button"
                onClick={returnToHub}
                className="inline-flex items-center gap-2 rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-1.5 text-[12.5px] font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] hover:bg-[var(--bg-surface-2)] hover:-translate-x-0.5 cursor-pointer"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                <span>返回入口</span>
              </button>
            </div>

            <div className={cn('flex-1 min-h-0 overflow-hidden', phase === 'returning' && 'is-sinking')}>
              <Suspense
                fallback={
                  <div className="flex h-full w-full items-center justify-center text-[13px] text-[var(--text-muted)]">
                    正在加载工作区...
                  </div>
                }
              >
                {activeTab === 'review' && (
                  <ReviewView
                    onToast={pushToast}
                    onCountsChange={() => void syncHubMetrics()}
                    refreshSignal={refreshSignal}
                  />
                )}
                {activeTab === 'data' && <DataDashboardView onToast={pushToast} theme={theme} />}
                {activeTab === 'queue' && <QueueView onToast={pushToast} />}
                {activeTab === 'insights' && (
                  <InsightsView
                    onToast={pushToast}
                    theme={theme}
                    onQuickAction={handleQuickAction}
                  />
                )}
                {activeTab === 'inbox' && (
                  <InboxView
                    onToast={pushToast}
                    onNavigate={(tab) => enterModule(tab)}
                    onUnreadChange={(n) => setMetrics((m) => ({ ...m, unreadCount: n }))}
                  />
                )}
                {activeTab === 'settings' && (
                  <SettingsView
                    onToast={pushToast}
                    theme={theme}
                    onThemeChange={setTheme}
                  />
                )}
              </Suspense>
            </div>
          </div>
        )}
      </main>

      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        onNavigate={(tab) => enterModule(tab)}
        onQuickAction={handleQuickAction}
      />
      <ToastStack items={toasts} />
    </div>
  )
}
