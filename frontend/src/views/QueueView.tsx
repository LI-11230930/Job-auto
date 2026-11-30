import { useCallback, useEffect, useMemo, useState } from 'react'
import { ExternalLink, FileOutput, PackageCheck, CalendarClock } from 'lucide-react'
import { api, type ApplicationItem } from '../lib/api'
import { cn, formatChannelLabel } from '../lib/utils'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { CompanyAvatar } from '../components/ui/CompanyAvatar'
import { ScoreRing } from '../components/ui/ScoreRing'
import { SegmentedControl } from '../components/ui/SegmentedControl'

interface QueueViewProps {
  onToast: (text: string, tone?: 'ok' | 'error' | 'info') => void
}

const STAGES: { label: string; targetStatus: string; matches: string[] }[] = [
  { label: '待提交', targetStatus: '待提交', matches: ['待提交'] },
  { label: '已投递', targetStatus: '已投递', matches: ['已投递'] },
  { label: '笔试中', targetStatus: '笔试中', matches: ['笔试中', '测评中', '待笔试'] },
  { label: '面试 / Offer', targetStatus: '面试中', matches: ['面试中', '已Offer', 'Offer'] },
]

function resolveStageIndex(status: string): number {
  const idx = STAGES.findIndex((s) => s.matches.includes(status))
  return idx >= 0 ? idx : 0
}

export function QueueView({ onToast }: QueueViewProps) {
  const [apps, setApps] = useState<ApplicationItem[]>([])
  const [jobType, setJobType] = useState<'all' | '校招' | '实习'>('all')
  const [loading, setLoading] = useState(true)

  const loadApps = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api.fetchApplications({ job_type: jobType === 'all' ? undefined : jobType })
      setApps(res.applications)
    } catch (err) {
      onToast(err instanceof Error ? err.message : '加载投递管线失败', 'error')
    } finally {
      setLoading(false)
    }
  }, [jobType, onToast])

  useEffect(() => {
    void loadApps()
  }, [loadApps])

  const upcomingDeadlines = useMemo(
    () => apps.filter((a) => Boolean(a.deadline)).slice(0, 6),
    [apps],
  )

  const advanceStatus = async (app: ApplicationItem, nextStatus: string) => {
    try {
      await api.updateApplicationStatus(app.id, nextStatus)
      onToast(`${app.company} 状态更新为「${nextStatus}」`, 'ok')
      await loadApps()
    } catch (err) {
      onToast(err instanceof Error ? err.message : '状态更新失败', 'error')
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-3.5 overflow-hidden">
      {/* Top 14-Day Deadline Horizon Bar */}
      <section className="reveal-block rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-5 py-4 space-y-3 shrink-0">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <CalendarClock className="h-4 w-4 text-[var(--amber)]" />
              <h1 className="text-[16px] font-semibold tracking-tight text-[var(--text-primary)]">
                截止地平线与横向旅程轨
              </h1>
              <span className="font-mono-num text-[12px] text-[var(--text-muted)]">共 {apps.length} 项</span>
            </div>
            <p className="mt-0.5 text-[12px] text-[var(--text-secondary)]">
              点击任意岗位轨道节点即时推进网申阶段，支持一键唤起 Edge 直达
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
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
            <Button
              variant="outline"
              size="xs"
              onClick={async () => {
                try {
                  const res = await api.prepareDelivery()
                  onToast(`已整理 ${res.prepared_count} 份投递包目录`, 'ok')
                } catch (err) {
                  onToast(err instanceof Error ? err.message : '整理失败', 'error')
                }
              }}
            >
              <PackageCheck className="h-3.5 w-3.5" />
              整理投递包
            </Button>
            <Button
              variant="secondary"
              size="xs"
              onClick={async () => {
                try {
                  const res = await api.exportAutofill()
                  onToast(`已导出自动填表配置（覆盖 ${res.basic_fields_filled ?? 0} 个字段）`, 'ok')
                } catch (err) {
                  onToast(err instanceof Error ? err.message : '导出失败', 'error')
                }
              }}
            >
              <FileOutput className="h-3.5 w-3.5" />
              导出填表 JSON
            </Button>
          </div>
        </div>

        {/* Dashed Horizon Ruler */}
        <div className="flex flex-wrap items-center gap-2.5 border-t border-dashed border-[var(--border-strong)] pt-3">
          {upcomingDeadlines.length === 0 ? (
            <span className="text-[12px] text-[var(--text-muted)]">当前队列暂无明确截止日期节点</span>
          ) : (
            upcomingDeadlines.map((d) => (
              <div
                key={d.id}
                className="inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-1 text-[11.5px]"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-[var(--amber)]" />
                <span className="font-medium text-[var(--text-primary)]">{d.company}</span>
                <span className="font-mono-num text-[var(--amber)]">{d.deadline}</span>
              </div>
            ))
          )}
        </div>
      </section>

      {/* Main Horizontal Journey Tracks */}
      <section
        className="reveal-block flex-1 min-h-0 overflow-y-auto space-y-2.5 pr-1"
        style={{ animationDelay: '70ms' }}
      >
        {loading && apps.length === 0 ? (
          <div className="flex h-48 items-center justify-center text-[13px] text-[var(--text-muted)]">
            正在加载投递旅程轨...
          </div>
        ) : apps.length === 0 ? (
          <div className="flex h-48 items-center justify-center rounded-2xl border border-dashed border-[var(--border-subtle)] text-[13px] text-[var(--text-muted)]">
            当前暂无已通过待投递岗位，请先前往「审阅台」审核入队
          </div>
        ) : (
          apps.map((app) => {
            const curStage = resolveStageIndex(app.status)
            return (
              <div
                key={app.id}
                className="grid grid-cols-1 items-center gap-4 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-5 py-3.5 lg:grid-cols-[290px_1fr_140px] hover:border-[var(--border-strong)]"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <CompanyAvatar name={app.company} logoUrl={app.company_logo_url} size="md" />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[14px] font-semibold text-[var(--text-primary)]">{app.company}</div>
                    <div className="truncate text-[12px] text-[var(--text-secondary)]">{app.title}</div>
                    <div className="mt-1 flex items-center gap-1.5 text-[11px] text-[var(--text-muted)]">
                      <Badge tone="neutral">{formatChannelLabel(app.channel)}</Badge>
                      {app.cities?.[0] && <span>{app.cities[0]}</span>}
                      {app.score !== null && <ScoreRing score={app.score} size={22} strokeWidth={2.2} />}
                    </div>
                  </div>
                </div>

                {/* Interactive 4-Node Horizontal Progress Rail */}
                <div className="grid grid-cols-4 gap-2">
                  {STAGES.map((st, idx) => {
                    const isDone = idx < curStage
                    const isCurrent = idx === curStage
                    return (
                      <button
                        key={st.label}
                        type="button"
                        onClick={() => void advanceStatus(app, st.targetStatus)}
                        className={cn(
                          'flex items-center justify-center rounded-xl border px-2.5 py-2 text-[12px] cursor-pointer',
                          isCurrent
                            ? 'border-[var(--accent-border)] bg-[var(--accent)] font-semibold text-white'
                            : isDone
                              ? 'border-[var(--emerald)]/35 bg-[var(--emerald-soft)] font-medium text-[var(--emerald)]'
                              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]',
                        )}
                      >
                        {st.label}
                      </button>
                    )
                  })}
                </div>

                <div className="flex items-center justify-end gap-2">
                  <Button
                    variant="outline"
                    size="xs"
                    onClick={async () => {
                      try {
                        await api.openApplicationInEdge(app.id)
                        onToast(`已在 Edge 中打开 ${app.company}`, 'info')
                      } catch (err) {
                        onToast(err instanceof Error ? err.message : '打开失败', 'error')
                      }
                    }}
                  >
                    Edge 直达 <ExternalLink className="h-3 w-3" />
                  </Button>
                </div>
              </div>
            )
          })
        )}
      </section>
    </div>
  )
}
