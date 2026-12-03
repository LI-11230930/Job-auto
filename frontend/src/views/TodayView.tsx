import { useCallback, useEffect, useState } from 'react'
import { motion } from 'motion/react'
import {
  ArrowRight,
  CheckCircle2,
  Cpu,
  Globe,
  RefreshCw,
  Send,
  ShieldCheck,
  Smartphone,
  Sparkles,
} from 'lucide-react'
import {
  api,
  type ApplicationItem,
  type DashboardJobItem,
  type JobsDashboardResponse,
  type PackageSummary,
} from '../lib/api'
import { MICRO_SPRING, MORPH_SPRING } from '../lib/motion'
import { cn } from '../lib/utils'
import { GlassCard } from '../components/primitives/GlassCard'
import { GlowButton } from '../components/primitives/GlowButton'
import { StatusBadge } from '../components/primitives/StatusBadge'
import { CompanyAvatar } from '../components/ui/CompanyAvatar'
import type { NavTab } from '../components/ui/CommandPalette'

interface TodayViewProps {
  onToast: (text: string, tone?: 'ok' | 'error' | 'info') => void
  onNavigate: (tab: NavTab) => void
  onRefreshHub: () => Promise<void>
  pendingCount: number
  queueCount: number
  activeJobs: number
  recent24h: number
  llmProviderLabel: string
  llmModel: string
  llmKeySet: boolean
  masterLoaded: boolean
  masterVersion: string
  relayEnabled: boolean
}

function AnimatedCheckNode() {
  return (
    <div className="relative z-10 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-[var(--emerald)]/35 bg-[var(--emerald-soft)] text-[var(--emerald)]">
      <svg viewBox="0 0 16 16" className="h-3 w-3" fill="none">
        <motion.path
          d="M3.5 8.5L6.5 11.5L12.5 5"
          stroke="currentColor"
          strokeWidth={2}
          strokeLinecap="round"
          strokeLinejoin="round"
          initial={{ pathLength: 0, opacity: 0.3 }}
          animate={{ pathLength: 1, opacity: 1 }}
          transition={{ duration: 0.55, ease: 'easeOut', delay: 0.15 }}
        />
      </svg>
    </div>
  )
}

function PulsingActiveNode() {
  return (
    <div className="relative z-10 flex h-5 w-5 shrink-0 items-center justify-center">
      <motion.span
        animate={{ scale: [1, 1.85, 1], opacity: [0.55, 0, 0.55] }}
        transition={{ duration: 2.2, repeat: Infinity, ease: 'easeInOut' }}
        className="absolute h-4 w-4 rounded-full bg-[#FF8A00]"
      />
      <span className="relative h-2.5 w-2.5 rounded-full bg-[#FF8A00] ring-4 ring-[var(--bg-surface-1)]" />
    </div>
  )
}

export function TodayView({
  onToast,
  onNavigate,
  onRefreshHub,
  pendingCount,
  queueCount,
  activeJobs,
  recent24h,
  llmProviderLabel,
  llmModel,
  llmKeySet,
  masterLoaded,
  masterVersion,
  relayEnabled,
}: TodayViewProps) {
  const [loading, setLoading] = useState(true)
  const [packages, setPackages] = useState<PackageSummary[]>([])
  const [applications, setApplications] = useState<ApplicationItem[]>([])
  const [latestJobs, setLatestJobs] = useState<DashboardJobItem[]>([])
  const [recentRunText, setRecentRunText] = useState('本地 SQLite 引擎就绪')
  const [approveMorph, setApproveMorph] = useState<'idle' | 'loading' | 'done'>('idle')
  const [browserMorph, setBrowserMorph] = useState<'idle' | 'loading' | 'done'>('idle')
  const [relayMorph, setRelayMorph] = useState<'idle' | 'loading' | 'done'>('idle')

  const loadSnapshot = useCallback(async () => {
    setLoading(true)
    try {
      const [pkgRes, dashRes, appRes] = await Promise.allSettled([
        api.fetchPackages({ decision: 'pending', job_type: 'all' }),
        api.fetchJobsDashboard({ status: 'active', limit: 4 }),
        api.fetchApplications({}),
      ])

      if (pkgRes.status === 'fulfilled') {
        setPackages(pkgRes.value.packages || [])
      }
      if (dashRes.status === 'fulfilled') {
        const dash: JobsDashboardResponse = dashRes.value
        setLatestJobs(dash.jobs || [])
        const latestRun = dash.recent_runs?.[0]
        if (latestRun?.started_at) {
          setRecentRunText(`最近采集：${latestRun.run_type} (${latestRun.started_at.slice(0, 16).replace('T', ' ')})`)
        }
      }
      if (appRes.status === 'fulfilled') {
        setApplications(appRes.value.applications || [])
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadSnapshot()
  }, [loadSnapshot])

  const topPkg = packages[0] ?? null
  const queuedPending = applications.filter((a) => ['queued', 'ready', 'pending'].includes((a.status || '').toLowerCase())).length
  const submittedTotal = applications.filter((a) => ['submitted', 'interview', 'offer'].includes((a.status || '').toLowerCase())).length

  const handleQuickApprove = async () => {
    if (!topPkg || approveMorph !== 'idle') return
    setApproveMorph('loading')
    try {
      await api.submitDecision(topPkg.package_id, 'approve', '今日驾驶舱一键通过')
      setApproveMorph('done')
      onToast(`已将 ${topPkg.company} · ${topPkg.title} 加入投递队列`, 'ok')
      await Promise.all([loadSnapshot(), onRefreshHub()])
      setTimeout(() => setApproveMorph('idle'), 900)
    } catch (e) {
      setApproveMorph('idle')
      onToast(`提交审阅失败: ${(e as Error).message}`, 'error')
    }
  }

  const handleLaunchBrowser = async () => {
    if (browserMorph !== 'idle') return
    setBrowserMorph('loading')
    try {
      const res = await api.launchBrowser()
      if (res.error) {
        setBrowserMorph('idle')
        onToast(res.error, 'error')
        return
      }
      setBrowserMorph('done')
      onToast(res.message || '已拉起持久登录浏览器实例', 'ok')
      setTimeout(() => setBrowserMorph('idle'), 1200)
    } catch (e) {
      setBrowserMorph('idle')
      onToast(`拉起浏览器失败: ${(e as Error).message}`, 'error')
    }
  }

  const handlePushRelay = async () => {
    if (!relayEnabled) {
      onNavigate('settings')
      return
    }
    if (relayMorph !== 'idle') return
    setRelayMorph('loading')
    try {
      const res = await api.pushRelay(20)
      if (res.error) {
        setRelayMorph('idle')
        onToast(res.error, 'error')
        return
      }
      setRelayMorph('done')
      onToast(`已端到端加密推送 ${res.pushed_count ?? 0} 份摘要包至云中继`, 'ok')
      setTimeout(() => setRelayMorph('idle'), 1200)
    } catch (e) {
      setRelayMorph('idle')
      onToast(`推送中继失败: ${(e as Error).message}`, 'error')
    }
  }

  return (
    <div className="mx-auto grid max-w-[1160px] grid-cols-1 gap-5 lg:grid-cols-12">
      {/* Left 7 Cols: Vertical Chronological Job Pipeline Timeline */}
      <motion.div
        initial="hidden"
        animate="visible"
        variants={{
          hidden: {},
          visible: { transition: { staggerChildren: 0.06 } },
        }}
        className="lg:col-span-7 space-y-5"
      >
        <div className="flex items-center justify-between px-1">
          <div>
            <h2 className="text-[16px] font-semibold tracking-tight text-[var(--text-primary)]">
              求职管线今日脉络
            </h2>
            <p className="mt-0.5 text-[11.5px] text-[var(--text-secondary)]">
              本地 SQLite 驱动 · 采岗、初筛、简历定制与投递状态一屏推进
            </p>
          </div>
          <GlowButton tone="glass" size="sm" onClick={() => void loadSnapshot()} disabled={loading}>
            <RefreshCw strokeWidth={1.75} className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
            刷新脉络
          </GlowButton>
        </div>

        <div className="timeline-track space-y-5 pl-0">
          {/* Node 1: Active Pending Review Card (Elevated Depth) */}
          <motion.div
            variants={{
              hidden: { opacity: 0, y: 12 },
              visible: { opacity: 1, y: 0, transition: MORPH_SPRING },
            }}
            className="flex items-start gap-3.5"
          >
            <div className="mt-4">
              {topPkg ? <PulsingActiveNode /> : <AnimatedCheckNode />}
            </div>

            <div className="min-w-0 flex-1">
              <div className="mb-2 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="text-[12.5px] font-semibold text-[var(--text-primary)]">
                    待拍板申请包
                  </span>
                  {pendingCount > 0 ? (
                    <StatusBadge tone="amber" pulse>
                      {pendingCount} 项待审
                    </StatusBadge>
                  ) : (
                    <StatusBadge tone="emerald">已清零</StatusBadge>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => onNavigate('review')}
                  className="inline-flex cursor-pointer items-center gap-1 text-[11px] font-medium text-[var(--accent)] hover:underline"
                >
                  全部审阅台 <ArrowRight className="h-3 w-3" />
                </button>
              </div>

              {topPkg ? (
                <GlassCard elevated concentricCorner="tr" className="p-4.5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-3">
                      <CompanyAvatar name={topPkg.company} logoUrl={topPkg.company_logo_url} size="md" />
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="truncate text-[14.5px] font-bold text-[var(--text-primary)]">
                            {topPkg.company}
                          </span>
                          <span className="rounded-full bg-[var(--accent-soft)] px-2 py-0.5 text-[10.5px] font-semibold text-[var(--accent)] border border-[var(--accent-border)]">
                            匹配 {Math.round(topPkg.score)} 分
                          </span>
                        </div>
                        <p className="mt-0.5 truncate text-[12.5px] font-medium text-[var(--text-secondary)]">
                          {topPkg.title} · {(topPkg.cities || []).join(' / ') || '全国'}
                        </p>
                      </div>
                    </div>
                    <span className="shrink-0 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 py-0.5 text-[10px] font-mono text-[var(--text-muted)]">
                      #{topPkg.package_id}
                    </span>
                  </div>

                  {topPkg.reasons && topPkg.reasons.length > 0 && (
                    <div className="mt-3 space-y-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3">
                      {topPkg.reasons.slice(0, 2).map((reason, idx) => {
                        const text =
                          typeof reason === 'string'
                            ? reason
                            : `${reason.dimension ? `[${reason.dimension}] ` : ''}${reason.evidence || ''}`
                        return (
                          <div key={idx} className="flex items-start gap-2 text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
                            <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--accent)]" strokeWidth={1.75} />
                            <span className="line-clamp-2">{text}</span>
                          </div>
                        )
                      })}
                    </div>
                  )}

                  <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-[11px] text-[var(--text-muted)]">
                      <ShieldCheck className="h-3.5 w-3.5 text-[var(--emerald)]" strokeWidth={1.75} />
                      <span>Fact-Check: {topPkg.factcheck_status || '已校验'}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <GlowButton tone="glass" size="sm" onClick={() => onNavigate('review')}>
                        查看全文比对
                      </GlowButton>
                      <GlowButton
                        tone="primary"
                        size="sm"
                        morphState={approveMorph}
                        onClick={() => void handleQuickApprove()}
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" strokeWidth={1.9} />
                        通过并入队
                      </GlowButton>
                    </div>
                  </div>
                </GlassCard>
              ) : (
                <GlassCard className="p-4">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <p className="text-[13px] font-semibold text-[var(--text-primary)]">
                        当前没有积压的待审申请包
                      </p>
                      <p className="mt-0.5 text-[11.5px] text-[var(--text-secondary)]">
                        可前往「岗位数据」筛选新线索，或在顶栏运行增量采岗。
                      </p>
                    </div>
                    <GlowButton tone="glass" size="sm" onClick={() => onNavigate('data')}>
                      浏览岗位大盘
                    </GlowButton>
                  </div>
                </GlassCard>
              )}
            </div>
          </motion.div>

          {/* Node 2: Acquisition & Rule Radar */}
          <motion.div
            variants={{
              hidden: { opacity: 0, y: 12 },
              visible: { opacity: 1, y: 0, transition: MORPH_SPRING },
            }}
            className="flex items-start gap-3.5"
          >
            <div className="mt-3.5">
              <AnimatedCheckNode />
            </div>
            <div className="min-w-0 flex-1">
              <GlassCard className="p-4">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h3 className="text-[13px] font-semibold text-[var(--text-primary)]">
                      线索收集与自定义规则精筛
                    </h3>
                    <p className="mt-0.5 text-[11.5px] text-[var(--text-secondary)]">
                      {recentRunText} · 当前在招 <strong className="text-[var(--text-primary)]">{activeJobs}</strong> 项，近 24h 新增{' '}
                      <strong className="text-[var(--emerald)]">+{recent24h}</strong> 项
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => onNavigate('data')}
                    className="shrink-0 cursor-pointer rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-1 text-[11px] font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)]"
                  >
                    岗位大盘
                  </button>
                </div>

                {latestJobs.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {latestJobs.slice(0, 3).map((job) => (
                      <span
                        key={job.id}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-1 text-[11px] text-[var(--text-secondary)]"
                      >
                        <span className="font-semibold text-[var(--text-primary)]">{job.company}</span>
                        <span className="truncate max-w-[140px]">{job.title}</span>
                      </span>
                    ))}
                  </div>
                )}
              </GlassCard>
            </div>
          </motion.div>

          {/* Node 3: Application Queue & Progress */}
          <motion.div
            variants={{
              hidden: { opacity: 0, y: 12 },
              visible: { opacity: 1, y: 0, transition: MORPH_SPRING },
            }}
            className="flex items-start gap-3.5"
          >
            <div className="mt-3.5">
              <AnimatedCheckNode />
            </div>
            <div className="min-w-0 flex-1">
              <GlassCard className="p-4">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h3 className="text-[13px] font-semibold text-[var(--text-primary)]">
                      半自动投递队列与回执跟踪
                    </h3>
                    <p className="mt-0.5 text-[11.5px] text-[var(--text-secondary)]">
                      队列待发 <strong className="text-[var(--text-primary)]">{queuedPending || queueCount}</strong> 项 · 已推进{' '}
                      <strong className="text-[var(--accent)]">{submittedTotal}</strong> 项
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => onNavigate('queue')}
                    className="inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-1 text-[11px] font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)]"
                  >
                    <Send className="h-3 w-3" strokeWidth={1.75} />
                    投递台
                  </button>
                </div>
              </GlassCard>
            </div>
          </motion.div>
        </div>
      </motion.div>

      {/* Right 5 Cols: Dual Stacked Bento Cards */}
      <motion.div
        initial={{ opacity: 0, x: 12 }}
        animate={{ opacity: 1, x: 0 }}
        transition={MORPH_SPRING}
        className="lg:col-span-5 flex flex-col gap-4"
      >
        {/* Card A: Browser & AI Engine Connection */}
        <GlassCard watermark={Globe} className="p-5">
          <div className="flex items-center justify-between">
            <StatusBadge tone={llmKeySet ? 'emerald' : 'amber'}>
              {llmKeySet ? 'AI 引擎已就绪' : '待配置模型 Key'}
            </StatusBadge>
          </div>
          <h3 className="mt-3 text-[15px] font-bold text-[var(--text-primary)]">
            智能体环境与持久浏览器
          </h3>
          <p className="mt-1.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">
            使用持久登录窗口保留招聘平台会话；所有岗位分析与简历定制默认走你配置的大模型接口。
          </p>

          <div className="mt-4 space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 text-[11.5px]">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-[var(--text-muted)]">
                <Cpu className="h-3.5 w-3.5" strokeWidth={1.75} /> 当前引擎
              </span>
              <span className="font-mono font-medium text-[var(--text-primary)] truncate max-w-[200px]">
                {llmProviderLabel} · {llmModel || '未设模型'}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-[var(--text-muted)]">Master 简历基线</span>
              <span className="font-medium text-[var(--text-primary)]">
                {masterLoaded ? masterVersion || '已加载主简历' : '尚未导入'}
              </span>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <GlowButton tone="primary" size="sm" morphState={browserMorph} onClick={() => void handleLaunchBrowser()}>
              启动持久浏览器
            </GlowButton>
            <GlowButton tone="glass" size="sm" onClick={() => onNavigate('settings')}>
              配置引擎与简历
            </GlowButton>
          </div>
        </GlassCard>

        {/* Card B: Zero-Knowledge Mobile Relay (NO price / NO ¥0) */}
        <GlassCard watermark={Smartphone} className="p-5">
          <div className="flex items-center justify-between">
            <StatusBadge tone={relayEnabled ? 'accent' : 'slate'}>
              {relayEnabled ? '云中继审阅已启用' : '端到端加密可选'}
            </StatusBadge>
          </div>
          <h3 className="mt-3 text-[15px] font-bold text-[var(--text-primary)]">
            零知识手机异地审阅
          </h3>
          <p className="mt-1.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">
            本地 AES-GCM 加密后仅上传精简岗位摘要至个人私有中继，云端绝不接触原始简历与 API Key。
          </p>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <GlowButton
              tone={relayEnabled ? 'accent' : 'glass'}
              size="sm"
              morphState={relayMorph}
              onClick={() => void handlePushRelay()}
            >
              {relayEnabled ? '加密推送待审至云端' : '前往开启加密中继'}
            </GlowButton>
            <motion.button
              type="button"
              whileHover={{ scale: 1.02 }}
              whileTap={{ scale: 0.97 }}
              transition={MICRO_SPRING}
              onClick={() => onNavigate('insights')}
              className="cursor-pointer rounded-full px-3 py-1.5 text-[11.5px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              周报漏斗 →
            </motion.button>
          </div>
        </GlassCard>
      </motion.div>
    </div>
  )
}
