import { useCallback, useEffect, useState } from 'react'
import { AnimatePresence, LayoutGroup, MotionConfig, motion } from 'motion/react'
import {
  Bell,
  BookOpenCheck,
  CheckCircle2,
  Cpu,
  FileCheck2,
  FolderGit2,
  LayoutDashboard,
  LineChart,
  Minus,
  Moon,
  Palette,
  Radar,
  RefreshCw,
  Search,
  Send,
  Settings,
  ShieldCheck,
  Sparkles,
  Square,
  Sun,
  X,
} from 'lucide-react'
import { api, type AppSettingsPayload } from './lib/api'
import { MICRO_SPRING, MORPH_SPRING } from './lib/motion'
import { PALETTE_OPTIONS, type StudioPalette, type StudioTheme } from './lib/palettes'
import { cn } from './lib/utils'
import { AmbientBackdrop } from './components/AmbientBackdrop'
import { RibbonLogo } from './components/RibbonLogo'
import { GlassCard } from './components/primitives/GlassCard'
import { GlowButton } from './components/primitives/GlowButton'
import { StatusBadge } from './components/primitives/StatusBadge'
import { CommandPalette, type NavTab } from './components/ui/CommandPalette'
import { ToastStack, type ToastMessage } from './components/ui/Toast'
import { TodayView } from './views/TodayView'
import { ReviewView } from './views/ReviewView'
import { DataDashboardView } from './views/DataDashboardView'
import { QueueView } from './views/QueueView'
import { InsightsView } from './views/InsightsView'
import { InboxView } from './views/InboxView'
import { SettingsView } from './views/SettingsView'

export type { StudioTheme, StudioPalette } from './lib/palettes'
export type AppStage = 'welcome' | 'setup' | 'capabilities' | 'dashboard'

declare global {
  interface Window {
    jobAutoDesktop?: {
      isDesktopApp: boolean
      platform: string
      windowAction: (action: 'minimize' | 'maximize' | 'close-to-tray' | 'quit' | 'hide') => Promise<{ status?: string }>
      setClosePreference: (pref: 'ask' | 'tray' | 'quit') => Promise<{ closeAction?: string }>
      getClosePreference: () => Promise<{ closeAction?: string }>
      onCloseConfirmRequested: (cb: () => void) => () => void
    }
  }
}

const VALID_TABS: readonly NavTab[] = ['today', 'review', 'data', 'queue', 'insights', 'inbox', 'settings']
const ONBOARDING_STORAGE_KEY = 'job_auto_onboarding_done'
const THEME_STORAGE_KEY = 'job_auto_theme'
const PALETTE_STORAGE_KEY = 'job_auto_palette'

const NAV_ITEMS: { id: NavTab; label: string; shortLabel: string; icon: typeof LayoutDashboard }[] = [
  { id: 'today', label: '今日脉络', shortLabel: '今日', icon: LayoutDashboard },
  { id: 'review', label: '人工审阅', shortLabel: '审阅', icon: FileCheck2 },
  { id: 'data', label: '岗位大盘', shortLabel: '岗位', icon: Radar },
  { id: 'queue', label: '投递队列', shortLabel: '投递', icon: Send },
  { id: 'insights', label: '复盘洞察', shortLabel: '复盘', icon: LineChart },
  { id: 'inbox', label: '消息中心', shortLabel: '消息', icon: Bell },
  { id: 'settings', label: '引擎配置', shortLabel: '设置', icon: Settings },
]

const CAPABILITY_PILLARS = [
  {
    icon: Radar,
    title: '多源自动采岗与自定义规则初筛',
    desc: '对接官方招聘、校园专栏与内推线索，支持白名单、黑名单与城市权重实时打分。',
  },
  {
    icon: Cpu,
    title: '自由切换大模型 · 一岗一简历精修',
    desc: '兼容 Gemini、OpenAI 协议与本地模型，Fact-Check 严禁编造经历并生成 Diff 对照。',
  },
  {
    icon: ShieldCheck,
    title: '100% 本地 SQLite 数据主权与端到端中继',
    desc: '简历、凭据与投递档案全程留存本机；手机异地审阅经 AES-GCM 密钥加密传输。',
  },
  {
    icon: BookOpenCheck,
    title: '持久化浏览器半自动填表与状态回执',
    desc: '保留登录态协助填表并留待你确认最终提交，全流程追踪笔试、面试与复盘漏斗。',
  },
]

function parseTabFromHash(): NavTab | null {
  const raw = window.location.hash.replace(/^#\/?/, '').trim()
  return (VALID_TABS as readonly string[]).includes(raw) ? (raw as NavTab) : null
}

export function App() {
  const [theme, setTheme] = useState<StudioTheme>(() => {
    const saved = localStorage.getItem(THEME_STORAGE_KEY)
    return saved === 'dark' ? 'dark' : 'light'
  })
  const [palette, setPalette] = useState<StudioPalette>(() => {
    const saved = localStorage.getItem(PALETTE_STORAGE_KEY)
    if (saved === 'emerald' || saved === 'amber' || saved === 'graphite' || saved === 'cobalt') {
      return saved
    }
    return 'cobalt'
  })

  const [stage, setStage] = useState<AppStage>(() => {
    if (parseTabFromHash()) return 'dashboard'
    return localStorage.getItem(ONBOARDING_STORAGE_KEY) === '1' ? 'dashboard' : 'welcome'
  })
  const [activeTab, setActiveTab] = useState<NavTab>(() => parseTabFromHash() ?? 'today')
  const [cmdOpen, setCmdOpen] = useState(false)
  const [toasts, setToasts] = useState<ToastMessage[]>([])
  const [refreshSignal, setRefreshSignal] = useState(0)
  const [syncing, setSyncing] = useState(false)

  // Live metrics for TopBar badges, Sidebar indicators & TodayView
  const [pendingCount, setPendingCount] = useState(0)
  const [queueCount, setQueueCount] = useState(0)
  const [activeJobs, setActiveJobs] = useState(0)
  const [recent24h, setRecent24h] = useState(0)
  const [unreadCount, setUnreadCount] = useState(0)
  const [settingsSnap, setSettingsSnap] = useState<AppSettingsPayload | null>(null)

  // Onboarding setup inline progress states
  const [browserLaunchMorph, setBrowserLaunchMorph] = useState<'idle' | 'loading' | 'done'>('idle')

  // Desktop close / minimize-to-tray prompt state
  const [closeModalOpen, setCloseModalOpen] = useState(false)
  const [rememberCloseChoice, setRememberCloseChoice] = useState(true)

  const addToast = useCallback((text: string, tone: 'ok' | 'error' | 'info' = 'info') => {
    const id = Date.now() + Math.floor(Math.random() * 1000)
    setToasts((prev) => [...prev.slice(-3), { id, text, tone }])
    setTimeout(() => {
      setToasts((prev) => prev.filter((item) => item.id !== id))
    }, 3600)
  }, [])

  const handleThemeChange = useCallback((next: StudioTheme) => {
    setTheme(next)
    localStorage.setItem(THEME_STORAGE_KEY, next)
  }, [])

  const handlePaletteChange = useCallback((next: StudioPalette) => {
    setPalette(next)
    localStorage.setItem(PALETTE_STORAGE_KEY, next)
  }, [])

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    document.documentElement.dataset.palette = palette
  }, [theme, palette])

  const syncHubMetrics = useCallback(async () => {
    const [pkgRes, dashRes, appRes, notifRes, setRes] = await Promise.allSettled([
      api.fetchPackages({ decision: 'pending', job_type: 'all' }),
      api.fetchJobsDashboard({ status: 'active', limit: 1 }),
      api.fetchApplications({}),
      api.fetchNotifications(true),
      api.fetchSettings(),
    ])

    if (pkgRes.status === 'fulfilled') {
      setPendingCount(pkgRes.value.packages?.length ?? 0)
    }
    if (dashRes.status === 'fulfilled') {
      setActiveJobs(dashRes.value.summary?.active_jobs ?? 0)
      setRecent24h(dashRes.value.summary?.recent_24h ?? 0)
    }
    if (appRes.status === 'fulfilled') {
      setQueueCount(appRes.value.applications?.length ?? 0)
    }
    if (notifRes.status === 'fulfilled') {
      setUnreadCount(notifRes.value.unread_count ?? 0)
    }
    if (setRes.status === 'fulfilled') {
      const cfg = setRes.value
      setSettingsSnap(cfg)
      // Returning user guard: skip onboarding automatically if Master resume or LLM API Key already exists
      if (
        !parseTabFromHash() &&
        localStorage.getItem(ONBOARDING_STORAGE_KEY) !== '1' &&
        (cfg.master?.loaded || cfg.llm?.api_key_set)
      ) {
        localStorage.setItem(ONBOARDING_STORAGE_KEY, '1')
        setStage('dashboard')
      }
    }
  }, [])

  useEffect(() => {
    void syncHubMetrics()
  }, [syncHubMetrics])

  // Hash navigation sync
  useEffect(() => {
    const onHashChange = () => {
      const tab = parseTabFromHash()
      if (tab) {
        setStage('dashboard')
        setActiveTab(tab)
      }
    }
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  const navigateTab = useCallback((tab: NavTab) => {
    setStage('dashboard')
    setActiveTab(tab)
    if (window.location.hash !== `#${tab}`) {
      window.location.hash = `#${tab}`
    }
  }, [])

  const completeOnboarding = useCallback(
    (targetTab: NavTab = 'today') => {
      localStorage.setItem(ONBOARDING_STORAGE_KEY, '1')
      navigateTab(targetTab)
    },
    [navigateTab],
  )

  // Global keyboard shortcuts (Ctrl/Cmd+K, 1..7 when in dashboard)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setCmdOpen((open) => !open)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  // Listen to Electron close request -> render frosted modal
  useEffect(() => {
    const bridge = window.jobAutoDesktop
    if (!bridge?.onCloseConfirmRequested) return
    return bridge.onCloseConfirmRequested(() => {
      setCloseModalOpen(true)
    })
  }, [])

  const handleQuickAction = useCallback(
    async (action: 'seed' | 'expand' | 'batch_check' | 'archive_expired' | 'prepare_delivery') => {
      if (syncing) return
      setSyncing(true)
      try {
        if (action === 'seed') {
          const res = await api.seedDemoWorkspace()
          addToast(`已载入示例体验数据 (${res.packages_created ?? 0} 份待审包)`, 'ok')
        } else if (action === 'expand') {
          await api.triggerExpandOnly()
          addToast('增量岗位采集任务已完成', 'ok')
        } else if (action === 'batch_check') {
          const res = await api.batchFreeCompanyCheck(50)
          addToast(`已核验 ${res.processed ?? 0} 家企业风控信息`, 'ok')
        } else if (action === 'archive_expired') {
          const res = await api.archiveExpiredJobs()
          addToast(`已归档 ${res.archived ?? 0} 项过期岗位`, 'ok')
        } else if (action === 'prepare_delivery') {
          const res = await api.prepareDelivery()
          addToast(`已整理 ${res.prepared_count ?? 0} 份待投递包路径`, 'ok')
        }
        setRefreshSignal((n) => n + 1)
        await syncHubMetrics()
      } catch (err) {
        addToast(err instanceof Error ? err.message : '操作执行失败', 'error')
      } finally {
        setSyncing(false)
      }
    },
    [addToast, syncing, syncHubMetrics],
  )

  const handleSetupLaunchBrowser = async () => {
    if (browserLaunchMorph !== 'idle') return
    setBrowserLaunchMorph('loading')
    try {
      const res = await api.launchBrowser()
      if (res.error) {
        setBrowserLaunchMorph('idle')
        addToast(res.error, 'error')
        return
      }
      setBrowserLaunchMorph('done')
      addToast(res.message || '持久登录浏览器已就绪', 'ok')
      setTimeout(() => setBrowserLaunchMorph('idle'), 1200)
    } catch (err) {
      setBrowserLaunchMorph('idle')
      addToast(err instanceof Error ? err.message : '启动浏览器失败', 'error')
    }
  }

  const handleCloseDecision = async (choice: 'tray' | 'quit') => {
    const bridge = window.jobAutoDesktop
    setCloseModalOpen(false)
    if (!bridge) {
      addToast(choice === 'tray' ? 'Web 预览模式：已模拟收纳至系统托盘' : 'Web 预览模式：可在桌面客户端中完全退出', 'info')
      return
    }
    if (rememberCloseChoice) {
      await bridge.setClosePreference(choice)
    }
    await bridge.windowAction(choice === 'tray' ? 'close-to-tray' : 'quit')
  }

  const handleResetClosePref = async () => {
    const bridge = window.jobAutoDesktop
    if (bridge) {
      await bridge.setClosePreference('ask')
      addToast('已恢复每次关闭窗口时弹出询问', 'ok')
    } else {
      addToast('仅桌面端安装包会持久记忆关闭行为', 'info')
    }
  }

  const activeNavMeta = NAV_ITEMS.find((n) => n.id === activeTab) ?? NAV_ITEMS[0]
  const activePaletteMeta = PALETTE_OPTIONS.find((p) => p.id === palette) ?? PALETTE_OPTIONS[0]
  const llmLabel = settingsSnap?.llm?.primary_provider_label || settingsSnap?.llm?.primary_provider || 'AI 引擎'
  const llmModel = settingsSnap?.llm?.default_model || ''
  const llmKeySet = Boolean(settingsSnap?.llm?.api_key_set)
  const masterLoaded = Boolean(settingsSnap?.master?.loaded)
  const masterVersion = settingsSnap?.master?.version_tag || ''
  const relayEnabled = Boolean(settingsSnap?.cloud_relay?.enabled)
  const isDesktop = Boolean(window.jobAutoDesktop?.isDesktopApp)

  const cyclePalette = () => {
    const idx = PALETTE_OPTIONS.findIndex((p) => p.id === palette)
    const next = PALETTE_OPTIONS[(idx + 1) % PALETTE_OPTIONS.length]
    handlePaletteChange(next.id)
    addToast(`已切换配色：${next.name}`, 'info')
  }

  return (
    <MotionConfig reducedMotion="user">
      <LayoutGroup>
        <AmbientBackdrop theme={theme} palette={palette}>
          {/* Unified Full-Window Spatial Frosted Shell */}
          <motion.div
            layoutId="app-shell"
            transition={MORPH_SPRING}
            className="spatial-glass-shell specular-rim relative z-10 flex h-full w-full max-w-[1460px] overflow-hidden rounded-[24px] select-none"
          >
            {/* Left Vertical 64px SidebarRail (slides in outside welcome) */}
            <AnimatePresence initial={false}>
              {stage !== 'welcome' && (
                <motion.aside
                  key="sidebar-rail"
                  initial={{ x: -16, opacity: 0 }}
                  animate={{ x: 0, opacity: 1 }}
                  exit={{ x: -16, opacity: 0 }}
                  transition={MORPH_SPRING}
                  className="flex w-[64px] shrink-0 flex-col items-center justify-between border-r border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/60 py-3.5"
                >
                  {/* Top Ribbon Home Logo */}
                  <button
                    type="button"
                    title="返回今日脉络"
                    onClick={() => navigateTab('today')}
                    className="group relative flex h-10 w-10 cursor-pointer items-center justify-center rounded-xl transition-transform hover:scale-105"
                  >
                    <RibbonLogo size={32} />
                  </button>

                  {/* 7 Core Workspace Icons */}
                  <nav className="flex flex-1 flex-col items-center justify-center gap-1.5 py-2" aria-label="主工作区导航">
                    {NAV_ITEMS.map((item) => {
                      const Icon = item.icon
                      const isActive = stage === 'dashboard' && activeTab === item.id
                      const countBadge =
                        item.id === 'review' ? pendingCount : item.id === 'inbox' ? unreadCount : item.id === 'queue' ? queueCount : 0

                      return (
                        <button
                          key={item.id}
                          type="button"
                          title={item.label}
                          onClick={() => navigateTab(item.id)}
                          className={cn(
                            'group relative flex h-11 w-11 cursor-pointer flex-col items-center justify-center rounded-xl transition-colors',
                            isActive ? 'text-[var(--accent)]' : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]',
                          )}
                        >
                          {isActive && (
                            <motion.span
                              layoutId="sidebar-active-pill"
                              transition={MICRO_SPRING}
                              className="absolute inset-0 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] shadow-[inset_0_1px_0_rgba(255,255,255,0.65)]"
                            />
                          )}
                          <Icon strokeWidth={1.75} className="relative z-10 h-4.5 w-4.5" />
                          <span className="relative z-10 mt-0.5 text-[9px] font-medium leading-none">{item.shortLabel}</span>
                          {countBadge > 0 && (
                            <span className="absolute right-1.5 top-1.5 z-20 flex h-3.5 min-w-[14px] items-center justify-center rounded-full bg-[#FF8A00] px-1 text-[8.5px] font-bold text-white">
                              {countBadge > 99 ? '99+' : countBadge}
                            </span>
                          )}
                        </button>
                      )
                    })}
                  </nav>

                  {/* Bottom Spatial Controls */}
                  <div className="flex flex-col items-center gap-1.5">
                    <button
                      type="button"
                      title={`切换色板（当前：${activePaletteMeta.name}）`}
                      onClick={cyclePalette}
                      className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-xl text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)] hover:text-[var(--text-primary)]"
                    >
                      <Palette strokeWidth={1.75} className="h-4 w-4" />
                    </button>
                    <button
                      type="button"
                      title="重新打开引导视图"
                      onClick={() => setStage('welcome')}
                      className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-xl text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)] hover:text-[var(--text-primary)]"
                    >
                      <Sparkles strokeWidth={1.75} className="h-4 w-4" />
                    </button>
                  </div>
                </motion.aside>
              )}
            </AnimatePresence>

            {/* Right Main Column: TopBar + MainStage */}
            <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
              {/* Custom Spatial TopBar */}
              <header
                className="flex h-13 shrink-0 items-center justify-between border-b border-[var(--border-subtle)] px-5"
                style={{ WebkitAppRegion: isDesktop ? 'drag' : undefined } as React.CSSProperties}
              >
                <div
                  className="flex min-w-0 items-center gap-3"
                  style={{ WebkitAppRegion: isDesktop ? 'no-drag' : undefined } as React.CSSProperties}
                >
                  {stage === 'welcome' && <RibbonLogo size={26} />}
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-[13.5px] font-bold tracking-tight text-[var(--text-primary)]">
                        {stage === 'welcome'
                          ? 'Job-Auto · 个人求职智能体工作台'
                          : stage === 'setup'
                            ? '初始化工作区配置'
                            : stage === 'capabilities'
                              ? '本地引擎核心能力与安全基线'
                              : activeNavMeta.label}
                      </span>
                      <span className="hidden sm:inline-block rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 py-0.5 text-[10px] font-mono text-[var(--text-muted)]">
                        LOCAL SQLITE
                      </span>
                    </div>
                  </div>
                </div>

                <div
                  className="flex items-center gap-2"
                  style={{ WebkitAppRegion: isDesktop ? 'no-drag' : undefined } as React.CSSProperties}
                >
                  {/* Quick Command Trigger */}
                  {stage === 'dashboard' && (
                    <button
                      type="button"
                      onClick={() => setCmdOpen(true)}
                      className="hidden md:inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-1 text-[11px] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
                    >
                      <Search className="h-3 w-3" strokeWidth={1.75} />
                      <span>快速跳转</span>
                      <kbd className="rounded bg-[var(--bg-surface-2)] px-1 font-mono text-[9.5px]">Ctrl K</kbd>
                    </button>
                  )}

                  {/* Dynamic Top Status Badge */}
                  <AnimatePresence mode="popLayout">
                    {stage === 'dashboard' && pendingCount > 0 ? (
                      <StatusBadge key="pending-badge" tone="amber" pulse>
                        待审 {pendingCount} 项
                      </StatusBadge>
                    ) : stage === 'dashboard' ? (
                      <StatusBadge key="ready-badge" tone="emerald">
                        在招 {activeJobs} · 队列 {queueCount}
                      </StatusBadge>
                    ) : null}
                  </AnimatePresence>

                  {/* Incremental Sync Action */}
                  {stage === 'dashboard' && (
                    <GlowButton
                      tone="glass"
                      size="sm"
                      disabled={syncing}
                      onClick={() => void handleQuickAction('expand')}
                      className="hidden sm:inline-flex"
                    >
                      <RefreshCw strokeWidth={1.75} className={cn('h-3.5 w-3.5', syncing && 'animate-spin')} />
                      增量采岗
                    </GlowButton>
                  )}

                  {/* Light/Dark Polarity Switch */}
                  <button
                    type="button"
                    title={theme === 'dark' ? '切换至浅色空间' : '切换至深色空间'}
                    onClick={() => handleThemeChange(theme === 'dark' ? 'light' : 'dark')}
                    className="flex h-8 w-8 cursor-pointer items-center justify-center rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  >
                    {theme === 'dark' ? <Sun strokeWidth={1.75} className="h-3.5 w-3.5" /> : <Moon strokeWidth={1.75} className="h-3.5 w-3.5" />}
                  </button>

                  {/* Desktop Window Controls (or tray modal preview button in Desktop) */}
                  <div className="ml-1 flex items-center gap-1 border-l border-[var(--border-subtle)] pl-2">
                    {isDesktop && (
                      <>
                        <button
                          type="button"
                          title="最小化"
                          onClick={() => void window.jobAutoDesktop?.windowAction('minimize')}
                          className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-full text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)]"
                        >
                          <Minus strokeWidth={1.75} className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          title="最大化 / 还原"
                          onClick={() => void window.jobAutoDesktop?.windowAction('maximize')}
                          className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-full text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)]"
                        >
                          <Square strokeWidth={1.75} className="h-3 w-3" />
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      title={isDesktop ? '关闭或隐藏到系统托盘' : '关闭窗口偏好预览'}
                      onClick={() => setCloseModalOpen(true)}
                      className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-full text-[var(--text-secondary)] hover:bg-rose-500/15 hover:text-rose-500"
                    >
                      <X strokeWidth={1.75} className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </header>

              {/* Main Content Stage */}
              <main className="relative flex-1 overflow-y-auto overflow-x-hidden px-5 py-5 sm:px-7">
                <AnimatePresence mode="wait">
                  {/* STAGE 1: WELCOME (Full-window centered spatial card, unified sizing!) */}
                  {stage === 'welcome' && (
                    <motion.section
                      key="stage-welcome"
                      initial={{ opacity: 0, y: 10 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, transition: { duration: 0.14 } }}
                      transition={MORPH_SPRING}
                      className="flex min-h-full items-center justify-center py-6"
                    >
                      <GlassCard elevated concentricCorner="tl-br" className="w-full max-w-[660px] px-8 py-10 text-center sm:px-12">
                        <div className="mx-auto mb-6 flex justify-center">
                          <RibbonLogo size={78} floating />
                        </div>
                        <StatusBadge tone="accent" className="mx-auto mb-3">
                          本地闭环 · 一人一库一引擎
                        </StatusBadge>
                        <h1 className="text-[28px] font-bold tracking-tight text-[var(--text-primary)] sm:text-[32px]">
                          让每一次求职投递
                          <span className="text-[var(--accent)]">精准而有底气</span>
                        </h1>
                        <p className="mx-auto mt-3 max-w-[500px] text-[13.5px] leading-relaxed text-[var(--text-secondary)]">
                          自动搜集校招与实习线索、按自定义规则初筛、用自由切换的大模型一岗一精修简历与 Fact-Check 校对，所有数据 100% 留存本机。
                        </p>

                        <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
                          <GlowButton tone="primary" size="lg" onClick={() => setStage('setup')}>
                            开始三步初始化
                          </GlowButton>
                          <GlowButton tone="glass" size="lg" onClick={() => completeOnboarding('today')}>
                            直接进入工作台
                          </GlowButton>
                        </div>

                        <div className="mt-8 grid grid-cols-3 gap-3 border-t border-[var(--border-subtle)] pt-5 text-left">
                          <div>
                            <div className="text-[11.5px] font-semibold text-[var(--text-primary)]">多源采岗</div>
                            <div className="mt-0.5 text-[10.5px] text-[var(--text-muted)]">SQLite 本地高并发存储</div>
                          </div>
                          <div>
                            <div className="text-[11.5px] font-semibold text-[var(--text-primary)]">Fact-Check 防线</div>
                            <div className="mt-0.5 text-[10.5px] text-[var(--text-muted)]">严格溯源严禁编造经历</div>
                          </div>
                          <div>
                            <div className="text-[11.5px] font-semibold text-[var(--text-primary)]">持久浏览器护航</div>
                            <div className="mt-0.5 text-[10.5px] text-[var(--text-muted)]">半自动填表由你最终拍板</div>
                          </div>
                        </div>
                      </GlassCard>
                    </motion.section>
                  )}

                  {/* STAGE 2: SETUP BENTO (2 + 1 Grid inside same spatial shell) */}
                  {stage === 'setup' && (
                    <motion.section
                      key="stage-setup"
                      initial={{ opacity: 0, y: 12 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, transition: { duration: 0.14 } }}
                      transition={MORPH_SPRING}
                      className="mx-auto flex min-h-full max-w-[960px] flex-col justify-center gap-4 py-2"
                    >
                      <div className="flex flex-wrap items-end justify-between gap-3 px-1">
                        <div>
                          <StatusBadge tone="accent">首次使用引导 · 可随时跳过</StatusBadge>
                          <h2 className="mt-2 text-[22px] font-bold tracking-tight text-[var(--text-primary)]">
                            准备好你的本地求职环境
                          </h2>
                        </div>
                        <GlowButton tone="primary" size="md" onClick={() => completeOnboarding('today')}>
                          跳过引导 · 进入工作台
                        </GlowButton>
                      </div>

                      <div className="grid grid-cols-1 gap-4 md:grid-cols-12">
                        {/* Top-Left Card: Persistent Browser */}
                        <GlassCard watermark={FolderGit2} className="md:col-span-6 p-6">
                          <span className="text-[11px] font-mono uppercase tracking-wider text-[var(--accent)]">
                            Step 01 · 浏览器会话
                          </span>
                          <h3 className="mt-1.5 text-[16px] font-bold text-[var(--text-primary)]">
                            持久化登录态浏览器
                          </h3>
                          <p className="mt-1.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                            拉起受保护的持久化浏览器上下文，登录目标招聘平台或高校就业网一次即可长期复用会话，安全执行后续采集与填表。
                          </p>
                          <div className="mt-5 flex flex-wrap items-center gap-2.5">
                            <GlowButton
                              tone="primary"
                              size="sm"
                              morphState={browserLaunchMorph}
                              onClick={() => void handleSetupLaunchBrowser()}
                            >
                              拉起持久浏览器
                            </GlowButton>
                            <GlowButton tone="glass" size="sm" onClick={() => completeOnboarding('data')}>
                              稍后配置
                            </GlowButton>
                          </div>
                        </GlassCard>

                        {/* Top-Right Card: AI Engine & Master Resume */}
                        <GlassCard watermark={Cpu} className="md:col-span-6 p-6">
                          <span className="text-[11px] font-mono uppercase tracking-wider text-[var(--emerald)]">
                            Step 02 · 大模型与主简历
                          </span>
                          <h3 className="mt-1.5 text-[16px] font-bold text-[var(--text-primary)]">
                            自由选择模型与基准简历
                          </h3>
                          <p className="mt-1.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                            支持 Google Gemini、OpenAI 兼容及本地接口自由填写任意模型名；加载 Master 简历后自动生成差异比对与面试问答。
                          </p>
                          <div className="mt-5 flex flex-wrap items-center gap-2.5">
                            <GlowButton tone="accent" size="sm" onClick={() => completeOnboarding('settings')}>
                              前往引擎配置
                            </GlowButton>
                            <span className="text-[11px] text-[var(--text-muted)]">
                              {llmKeySet ? `当前已就绪: ${llmLabel}` : '支持运行时无缝切换'}
                            </span>
                          </div>
                        </GlassCard>

                        {/* Bottom Span Card: layoutId="setup-expand-card" */}
                        <GlassCard
                          layoutId="setup-expand-card"
                          interactive
                          concentricCorner="tr"
                          onClick={() => setStage('capabilities')}
                          className="md:col-span-12 p-6"
                        >
                          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                            <motion.div layout="position" className="min-w-0">
                              <div className="flex items-center gap-2">
                                <StatusBadge tone="emerald">全部功能本地免费开源 · 零云端抽成</StatusBadge>
                              </div>
                              <h3 className="mt-2 text-[17px] font-bold text-[var(--text-primary)]">
                                展开了解：全栈本地架构与零知识隐私护航能力 →
                              </h3>
                              <p className="mt-1 text-[12px] text-[var(--text-secondary)]">
                                点击卡片无缝展开全屏能力矩阵，查看采岗、Fact-Check 防线、加密中继与多色系空间体验。
                              </p>
                            </motion.div>
                            <motion.div layout="position" className="shrink-0">
                              <GlowButton tone="glass" size="md">
                                查看架构全景
                              </GlowButton>
                            </motion.div>
                          </div>
                        </GlassCard>
                      </div>
                    </motion.section>
                  )}

                  {/* STAGE 3: EXPANDED CAPABILITIES VIEW (Shared Element layoutId="setup-expand-card", NO price / NO ¥0) */}
                  {stage === 'capabilities' && (
                    <motion.section
                      key="stage-capabilities"
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0, transition: { duration: 0.14 } }}
                      className="relative min-h-[540px]"
                    >
                      <GlassCard
                        layoutId="setup-expand-card"
                        elevated
                        concentricCorner="tl-br"
                        className="p-6 sm:p-8"
                      >
                        <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
                          {/* Left Column */}
                          <motion.div
                            layout="position"
                            initial={{ opacity: 0, y: 8 }}
                            animate={{ opacity: 1, y: 0 }}
                            transition={{ ...MORPH_SPRING, delay: 0.08 }}
                            className="flex flex-col justify-between lg:col-span-5"
                          >
                            <div>
                              <StatusBadge tone="accent">Architecture Overview</StatusBadge>
                              <h2 className="mt-3 text-[26px] font-bold leading-tight tracking-tight text-[var(--text-primary)]">
                                一人一库的本地求职副驾驶
                              </h2>
                              <p className="mt-3 text-[13px] leading-relaxed text-[var(--text-secondary)]">
                                所有大模型调用直接发往你自备的服务商或本地端口；简历文件、投递进度与企业工商风险核验结果均保存在当前机器目录中。
                              </p>
                            </div>

                            <div className="mt-8 flex flex-wrap items-center gap-3">
                              <GlowButton tone="primary" size="lg" onClick={() => completeOnboarding('today')}>
                                立即进入今日驾驶舱
                              </GlowButton>
                              <GlowButton tone="glass" size="md" onClick={() => setStage('setup')}>
                                返回初始化卡片
                              </GlowButton>
                            </div>
                          </motion.div>

                          {/* Right Column: Staggered Capability Capsules */}
                          <motion.div
                            initial="hidden"
                            animate="visible"
                            variants={{
                              hidden: {},
                              visible: { transition: { staggerChildren: 0.04, delayChildren: 0.04 } },
                            }}
                            className="space-y-3 lg:col-span-7"
                          >
                            {CAPABILITY_PILLARS.map((cap, i) => {
                              const CapIcon = cap.icon
                              return (
                                <motion.div
                                  key={i}
                                  variants={{
                                    hidden: { opacity: 0, y: 12, scale: 0.98 },
                                    visible: { opacity: 1, y: 0, scale: 1, transition: MORPH_SPRING },
                                  }}
                                  className="flex items-start gap-3.5 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4"
                                >
                                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--accent-soft)] text-[var(--accent)] border border-[var(--accent-border)]">
                                    <CapIcon strokeWidth={1.75} className="h-4.5 w-4.5" />
                                  </div>
                                  <div>
                                    <h3 className="text-[13.5px] font-semibold text-[var(--text-primary)]">{cap.title}</h3>
                                    <p className="mt-0.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">{cap.desc}</p>
                                  </div>
                                </motion.div>
                              )
                            })}
                          </motion.div>
                        </div>
                      </GlassCard>
                    </motion.section>
                  )}

                  {/* STAGE 4: MAIN WORKBENCH DASHBOARD (All 7 Workspaces Preserved) */}
                  {stage === 'dashboard' && (
                    <motion.div
                      key={`tab-${activeTab}`}
                      initial={{ opacity: 0, y: 8 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, transition: { duration: 0.14 } }}
                      transition={MORPH_SPRING}
                      className="h-full"
                    >
                      {activeTab === 'today' && (
                        <TodayView
                          onToast={addToast}
                          onNavigate={navigateTab}
                          onRefreshHub={syncHubMetrics}
                          pendingCount={pendingCount}
                          queueCount={queueCount}
                          activeJobs={activeJobs}
                          recent24h={recent24h}
                          llmProviderLabel={llmLabel}
                          llmModel={llmModel}
                          llmKeySet={llmKeySet}
                          masterLoaded={masterLoaded}
                          masterVersion={masterVersion}
                          relayEnabled={relayEnabled}
                        />
                      )}
                      {activeTab === 'review' && (
                        <ReviewView
                          onToast={addToast}
                          onCountsChange={() => void syncHubMetrics()}
                          refreshSignal={refreshSignal}
                        />
                      )}
                      {activeTab === 'data' && <DataDashboardView onToast={addToast} theme={theme} />}
                      {activeTab === 'queue' && <QueueView onToast={addToast} />}
                      {activeTab === 'insights' && (
                        <InsightsView
                          onToast={addToast}
                          theme={theme}
                          onQuickAction={(action) => void handleQuickAction(action)}
                        />
                      )}
                      {activeTab === 'inbox' && (
                        <InboxView
                          onToast={addToast}
                          onNavigate={navigateTab}
                          onUnreadChange={setUnreadCount}
                        />
                      )}
                      {activeTab === 'settings' && (
                        <SettingsView
                          onToast={addToast}
                          theme={theme}
                          onThemeChange={handleThemeChange}
                          palette={palette}
                          onPaletteChange={handlePaletteChange}
                          onOpenOnboarding={() => setStage('welcome')}
                          onResetClosePref={() => void handleResetClosePref()}
                        />
                      )}
                    </motion.div>
                  )}
                </AnimatePresence>
              </main>
            </div>
          </motion.div>

          {/* Desktop Close / Tray Confirmation Glass Sheet */}
          <AnimatePresence>
            {closeModalOpen && (
              <motion.div
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="fixed inset-0 z-50 flex items-center justify-center bg-black/25 px-4 backdrop-blur-sm"
                onClick={() => setCloseModalOpen(false)}
              >
                <motion.div
                  initial={{ opacity: 0, scale: 0.94, y: 12 }}
                  animate={{ opacity: 1, scale: 1, y: 0 }}
                  exit={{ opacity: 0, scale: 0.96, y: 8 }}
                  transition={MORPH_SPRING}
                  onClick={(e) => e.stopPropagation()}
                  className="spatial-elevated-card specular-rim w-full max-w-[420px] rounded-[22px] p-6"
                >
                  <div className="flex items-start justify-between">
                    <div>
                      <StatusBadge tone="accent">关闭主窗口</StatusBadge>
                      <h3 className="mt-2.5 text-[17px] font-bold text-[var(--text-primary)]">
                        选择你偏好的关闭方式
                      </h3>
                    </div>
                    <button
                      type="button"
                      onClick={() => setCloseModalOpen(false)}
                      className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-full text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)]"
                    >
                      <X strokeWidth={1.75} className="h-4 w-4" />
                    </button>
                  </div>

                  <p className="mt-2 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
                    你可以将其最小化到系统托盘保留后台巡检与消息提醒，或者彻底退出桌面端与本地 API 引擎。
                  </p>

                  <label className="mt-4 flex cursor-pointer items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3.5 py-2.5 text-[12px] text-[var(--text-primary)]">
                    <input
                      type="checkbox"
                      checked={rememberCloseChoice}
                      onChange={(e) => setRememberCloseChoice(e.target.checked)}
                      className="h-3.5 w-3.5 rounded accent-[var(--accent)]"
                    />
                    <span>记住我的选择，下次点击关闭不再询问</span>
                  </label>

                  <div className="mt-5 flex flex-col gap-2">
                    <GlowButton tone="primary" size="md" onClick={() => void handleCloseDecision('tray')} className="w-full">
                      <CheckCircle2 className="h-4 w-4" strokeWidth={1.9} />
                      最小化到系统托盘护航
                    </GlowButton>
                    <GlowButton tone="glass" size="md" onClick={() => void handleCloseDecision('quit')} className="w-full">
                      彻底退出应用
                    </GlowButton>
                  </div>
                </motion.div>
              </motion.div>
            )}
          </AnimatePresence>

          {/* Ctrl+K Command Palette */}
          <CommandPalette
            open={cmdOpen}
            onClose={() => setCmdOpen(false)}
            onNavigate={navigateTab}
            onQuickAction={(action) => void handleQuickAction(action)}
          />

          {/* Floating Toast Stack */}
          <ToastStack items={toasts} />
        </AmbientBackdrop>
      </LayoutGroup>
    </MotionConfig>
  )
}

export default App
