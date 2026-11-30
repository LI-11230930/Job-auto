import { useCallback, useEffect, useMemo, useState } from 'react'
import { Search, ShieldCheck, Trash2, RefreshCw, ExternalLink, BarChart3, ChevronDown, ChevronUp } from 'lucide-react'
import * as echarts from 'echarts'
import type { EChartsCoreOption } from 'echarts'
import { api, type DashboardJobItem, type JobsDashboardResponse } from '../lib/api'
import { cn, formatShortDate } from '../lib/utils'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { CompanyAvatar } from '../components/ui/CompanyAvatar'
import { EChartBox } from '../components/ui/EChartBox'
import { SegmentedControl } from '../components/ui/SegmentedControl'
import type { StudioTheme } from '../App'

interface DataDashboardViewProps {
  onToast: (text: string, tone?: 'ok' | 'error' | 'info') => void
  theme: StudioTheme
}

const SPECTRUM_VARS = [
  'var(--accent)',
  'var(--emerald)',
  'var(--info)',
  'var(--amber)',
  'var(--rose)',
  'var(--text-muted)',
]

export function DataDashboardView({ onToast, theme }: DataDashboardViewProps) {
  const [data, setData] = useState<JobsDashboardResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [busyAction, setBusyAction] = useState<string | null>(null)

  const [source, setSource] = useState('all')
  const [jobType, setJobType] = useState<'all' | '校招' | '实习'>('all')
  const [status, setStatus] = useState<'active' | 'all' | 'expired'>('active')
  const [query, setQuery] = useState('')
  const [onlyCustom, setOnlyCustom] = useState(false)
  const [selectedJob, setSelectedJob] = useState<DashboardJobItem | null>(null)
  const [showTrendDrawer, setShowTrendDrawer] = useState(false)

  const isDark = theme === 'dark'
  const textColor = isDark ? '#9AA3B2' : '#505A6B'
  const gridLine = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(15,23,42,0.06)'
  const tooltipBg = isDark ? '#1A1E28' : '#18202C'
  const chartAccent = isDark ? '#687BB8' : '#44588E'

  const loadData = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api.fetchJobsDashboard({
        source,
        job_type: jobType,
        status,
        q: query,
        only_custom_matched: onlyCustom,
        limit: 120,
      })
      setData(res)
      setSelectedJob((prev) => {
        if (prev && res.jobs.some((j) => j.id === prev.id)) {
          return res.jobs.find((j) => j.id === prev.id) ?? res.jobs[0] ?? null
        }
        return res.jobs[0] ?? null
      })
    } catch (err) {
      onToast(err instanceof Error ? err.message : '加载全库数据失败', 'error')
    } finally {
      setLoading(false)
    }
  }, [source, jobType, status, query, onlyCustom, onToast])

  useEffect(() => {
    const timer = setTimeout(() => {
      void loadData()
    }, 100)
    return () => clearTimeout(timer)
  }, [loadData])

  const trendOption = useMemo<EChartsCoreOption>(() => {
    const trend = data?.breakdowns.daily_trend ?? []
    return {
      grid: { left: 36, right: 16, top: 10, bottom: 22 },
      tooltip: {
        trigger: 'axis',
        backgroundColor: tooltipBg,
        borderColor: 'rgba(255,255,255,0.12)',
        textStyle: { color: '#fff', fontSize: 12 },
      },
      xAxis: {
        type: 'category',
        data: trend.map((d) => d.date.slice(5)),
        axisLine: { lineStyle: { color: gridLine } },
        axisTick: { show: false },
        axisLabel: { color: textColor, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        splitLine: { lineStyle: { color: gridLine } },
        axisLabel: { color: textColor, fontSize: 11 },
      },
      series: [
        {
          name: '每日入库',
          type: 'line',
          smooth: 0.4,
          symbolSize: 5,
          data: trend.map((d) => d.count),
          lineStyle: { color: chartAccent, width: 2 },
          itemStyle: { color: chartAccent },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: isDark ? 'rgba(104, 123, 184, 0.20)' : 'rgba(68, 88, 142, 0.16)' },
              { offset: 1, color: 'rgba(104, 123, 184, 0.01)' },
            ]),
          },
        },
      ],
    }
  }, [data, gridLine, isDark, textColor, tooltipBg, chartAccent])

  const sources = data?.breakdowns.by_source ?? []
  const summary = data?.summary

  return (
    <div className="flex h-full min-h-0 flex-col gap-3.5 overflow-hidden">
      {/* Top Signal Spectrum Strip */}
      <section className="reveal-block rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-5 py-4 space-y-3 shrink-0">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-baseline gap-3">
            <h1 className="text-[16px] font-semibold tracking-tight text-[var(--text-primary)]">全库信号光谱带</h1>
            <span className="font-mono-num text-[12px] text-[var(--text-secondary)]">
              在招 {summary?.active_jobs ?? 0} / 总收录 {summary?.total_jobs ?? 0} · 企业 {summary?.unique_companies ?? 0} 家 · 近 24h +{summary?.recent_24h ?? 0}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="xs"
              onClick={() => setShowTrendDrawer((v) => !v)}
            >
              <BarChart3 className="h-3.5 w-3.5 text-[var(--accent)]" />
              趋势图
              {showTrendDrawer ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
            </Button>
            <Button
              variant="outline"
              size="xs"
              disabled={busyAction !== null}
              onClick={async () => {
                setBusyAction('cc')
                try {
                  const res = await api.batchFreeCompanyCheck(50)
                  onToast(`免费背调完成：核验 ${res.processed} 家企业`, 'ok')
                  await loadData()
                } catch (err) {
                  onToast(err instanceof Error ? err.message : '批量背调失败', 'error')
                } finally {
                  setBusyAction(null)
                }
              }}
            >
              <ShieldCheck className="h-3.5 w-3.5 text-[var(--emerald)]" />
              {busyAction === 'cc' ? '背调中...' : '批量免费背调'}
            </Button>
            <Button
              variant="outline"
              size="xs"
              disabled={busyAction !== null}
              onClick={async () => {
                setBusyAction('exp')
                try {
                  const res = await api.archiveExpiredJobs()
                  onToast(`归档 ${res.archived} 条过期岗位`, 'ok')
                  await loadData()
                } catch (err) {
                  onToast(err instanceof Error ? err.message : '归档失败', 'error')
                } finally {
                  setBusyAction(null)
                }
              }}
            >
              <Trash2 className="h-3.5 w-3.5" />
              清理过期岗
            </Button>
            <Button variant="secondary" size="xs" onClick={() => void loadData()}>
              <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
              刷新
            </Button>
          </div>
        </div>

        {/* Interactive Proportional Spectrum Bar */}
        {sources.length > 0 && (
          <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-[var(--bg-surface-2)] gap-0.5">
            {sources.slice(0, 7).map((s, idx) => {
              const active = source === 'all' || source === s.key
              return (
                <button
                  key={s.key}
                  type="button"
                  title={`${s.label}: ${s.active} 在招`}
                  onClick={() => setSource((prev) => (prev === s.key ? 'all' : s.key))}
                  className="h-full cursor-pointer transition-opacity"
                  style={{
                    flex: Math.max(1, s.active || s.count),
                    backgroundColor: SPECTRUM_VARS[idx % SPECTRUM_VARS.length],
                    opacity: active ? 0.9 : 0.25,
                  }}
                />
              )
            })}
          </div>
        )}

        {/* Filter Pills + Search */}
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setSource('all')}
              className={cn(
                'rounded-full border px-3 py-1 text-[11.5px] cursor-pointer',
                source === 'all'
                  ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent)] font-medium'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]',
              )}
            >
              全部来源
            </button>
            {sources.slice(0, 6).map((s) => (
              <button
                key={s.key}
                type="button"
                onClick={() => setSource((prev) => (prev === s.key ? 'all' : s.key))}
                className={cn(
                  'rounded-full border px-3 py-1 text-[11.5px] cursor-pointer',
                  source === s.key
                    ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent)] font-medium'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]',
                )}
              >
                {s.label} <span className="font-mono-num opacity-75">{s.active}</span>
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]" />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜企业、岗位、城市..."
                className="h-7 w-48 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-3 text-[12px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-border)] focus:outline-none"
              />
            </div>
            <SegmentedControl
              size="xs"
              value={jobType}
              onChange={setJobType}
              options={[
                { value: 'all', label: '全部' },
                { value: '校招', label: '校招' },
                { value: '实习', label: '实习' },
              ]}
            />
            <SegmentedControl
              size="xs"
              value={status}
              onChange={setStatus}
              options={[
                { value: 'active', label: '在招' },
                { value: 'expired', label: '过期' },
                { value: 'all', label: '全部' },
              ]}
            />
            <label className="inline-flex items-center gap-1 text-[11.5px] text-[var(--text-secondary)] cursor-pointer select-none">
              <input
                type="checkbox"
                checked={onlyCustom}
                onChange={(e) => setOnlyCustom(e.target.checked)}
                className="accent-[var(--accent)]"
              />
              仅规则达标
            </label>
          </div>
        </div>

        {showTrendDrawer && (
          <div className="border-t border-[var(--border-subtle)] pt-3">
            <EChartBox option={trendOption} height={130} />
          </div>
        )}
      </section>

      {/* Main Split: Intelligence Stream + Glass Inspector Slice */}
      <section
        className="reveal-block grid flex-1 min-h-0 grid-cols-1 gap-4 lg:grid-cols-[1fr_360px]"
        style={{ animationDelay: '70ms' }}
      >
        <div className="flex min-h-0 flex-col overflow-y-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 space-y-2">
          {loading && !data ? (
            <div className="flex flex-1 items-center justify-center text-[13px] text-[var(--text-muted)]">
              正在检索全库情报流...
            </div>
          ) : (data?.jobs ?? []).length === 0 ? (
            <div className="flex flex-1 items-center justify-center text-[13px] text-[var(--text-muted)]">
              暂无符合当前光谱过滤条件的岗位
            </div>
          ) : (
            (data?.jobs ?? []).map((job) => {
              const active = selectedJob?.id === job.id
              const risk = job.company_check?.risk_level
              return (
                <div
                  key={job.id}
                  onClick={() => setSelectedJob(job)}
                  className={cn(
                    'grid grid-cols-[1.5fr_1fr_auto_88px] items-center gap-3 rounded-xl border px-3.5 py-2.5 cursor-pointer',
                    active
                      ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]'
                      : 'border-transparent bg-[var(--bg-surface-2)]/70 hover:border-[var(--border-subtle)] hover:bg-[var(--bg-surface-2)]',
                  )}
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <CompanyAvatar name={job.company} logoUrl={job.company_logo_url} size="sm" />
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate text-[13px] font-semibold text-[var(--text-primary)]">
                          {job.company}
                        </span>
                        {risk === 'pass' && <span className="h-1.5 w-1.5 rounded-full bg-[var(--emerald)] shrink-0" />}
                        {risk === 'warning' && <span className="h-1.5 w-1.5 rounded-full bg-[var(--amber)] shrink-0" />}
                        {risk === 'severe' && <span className="h-1.5 w-1.5 rounded-full bg-[var(--rose)] shrink-0" />}
                      </div>
                      <div className="truncate text-[12px] text-[var(--text-secondary)]">{job.title}</div>
                    </div>
                  </div>
                  <div className="truncate text-[12px] text-[var(--text-secondary)]">
                    {job.cities?.slice(0, 2).join('、') || '全国'}
                  </div>
                  <Badge tone="neutral">{job.source_label}</Badge>
                  <div className="flex items-center justify-end gap-2">
                    <span className="font-mono-num text-[12.5px] font-semibold text-[var(--text-primary)]">
                      {job.custom_score}
                    </span>
                    <div className="h-1.5 w-10 overflow-hidden rounded-full bg-[var(--bg-surface-3)]">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-[var(--accent)] to-[var(--emerald)]"
                        style={{ width: `${Math.min(100, Math.max(8, job.custom_score))}%` }}
                      />
                    </div>
                  </div>
                </div>
              )
            })
          )}
        </div>

        {/* Right: Persistent Glass Inspector Slice */}
        <aside className="flex min-h-0 flex-col justify-between rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-surface)] p-5 overflow-y-auto">
          {!selectedJob ? (
            <div className="flex flex-1 items-center justify-center text-[13px] text-[var(--text-muted)]">
              点击左侧任意情报条目查看切片详情
            </div>
          ) : (
            <>
              <div className="space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <Badge
                    tone={
                      selectedJob.company_check?.risk_level === 'severe'
                        ? 'danger'
                        : selectedJob.company_check?.risk_level === 'warning'
                          ? 'warn'
                          : 'pass'
                    }
                  >
                    {selectedJob.company_check?.reg_status || '免费背调待触发'}
                  </Badge>
                  <span className="font-mono-num text-[11px] text-[var(--text-muted)]">
                    {formatShortDate(selectedJob.created_at)}
                  </span>
                </div>

                <div className="flex items-start gap-3">
                  <CompanyAvatar name={selectedJob.company} logoUrl={selectedJob.company_logo_url} size="lg" />
                  <div className="min-w-0">
                    <h2 className="text-[16px] font-semibold text-[var(--text-primary)] break-words">
                      {selectedJob.company}
                    </h2>
                    <div className="mt-0.5 text-[13px] text-[var(--text-secondary)]">{selectedJob.title}</div>
                  </div>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  <Badge tone="signal">{selectedJob.job_type}</Badge>
                  <Badge tone="neutral">{selectedJob.source_label}</Badge>
                  <Badge tone="neutral">{selectedJob.channel_label}</Badge>
                </div>

                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3.5 space-y-2 text-[12px]">
                  <div className="flex justify-between">
                    <span className="text-[var(--text-muted)]">工作城市</span>
                    <span className="text-[var(--text-primary)]">{selectedJob.cities?.join('、') || '—'}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[var(--text-muted)]">规则评估分</span>
                    <span className="font-mono-num font-semibold text-[var(--emerald)]">{selectedJob.custom_score} 分</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[var(--text-muted)]">AI 匹配分</span>
                    <span className="font-mono-num text-[var(--text-primary)]">{selectedJob.match_score ?? '未匹配'}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[var(--text-muted)]">截止日期</span>
                    <span className="font-mono-num text-[var(--text-primary)]">{selectedJob.deadline || '未注明'}</span>
                  </div>
                </div>

                {selectedJob.company_check?.risk_summary && (
                  <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                    {selectedJob.company_check.risk_summary}
                  </div>
                )}

                {(selectedJob.custom_hits ?? []).length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {selectedJob.custom_hits.map((h, i) => (
                      <Badge key={i} tone="signal">{h}</Badge>
                    ))}
                  </div>
                )}
              </div>

              <div className="mt-4 flex items-center justify-between border-t border-[var(--border-subtle)] pt-3.5">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={async () => {
                    try {
                      await api.verifyCompany(selectedJob.company, true)
                      onToast(`已核验「${selectedJob.company}」`, 'ok')
                      await loadData()
                    } catch (err) {
                      onToast(err instanceof Error ? err.message : '核验失败', 'error')
                    }
                  }}
                >
                  <ShieldCheck className="h-3.5 w-3.5 text-[var(--emerald)]" />
                  即时背调
                </Button>
                {selectedJob.url && (
                  <a
                    href={selectedJob.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg bg-[var(--accent)] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[var(--accent-hover)]"
                  >
                    打开原页 <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                )}
              </div>
            </>
          )}
        </aside>
      </section>
    </div>
  )
}
