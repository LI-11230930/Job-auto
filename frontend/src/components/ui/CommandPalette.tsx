import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Search,
  FileCheck2,
  Database,
  Kanban,
  TrendingUp,
  Bell,
  Settings,
  Sparkles,
  ShieldCheck,
  Trash2,
  RefreshCw,
} from 'lucide-react'
import { Kbd } from './Kbd'
import { cn } from '../../lib/utils'

export type NavTab = 'today' | 'review' | 'data' | 'queue' | 'insights' | 'inbox' | 'settings'

interface CommandItem {
  id: string
  label: string
  hint: string
  group: '页面切换' | '快捷操作'
  icon: typeof Search
  run: () => void
}

interface CommandPaletteProps {
  open: boolean
  onClose: () => void
  onNavigate: (tab: NavTab) => void
  onQuickAction: (action: 'seed' | 'expand' | 'batch_check' | 'archive_expired' | 'prepare_delivery') => void
}

export function CommandPalette({
  open,
  onClose,
  onNavigate,
  onQuickAction,
}: CommandPaletteProps) {
  const [query, setQuery] = useState('')
  const [activeIdx, setActiveIdx] = useState(0)
  const inputRef = useRef<HTMLInputElement | null>(null)

  const commands = useMemo<CommandItem[]>(
    () => [
      { id: 'nav-today', label: '今日推进', hint: '每日求职时间线、高分待审焦点与快捷行动', group: '页面切换', icon: Sparkles, run: () => onNavigate('today') },
      { id: 'nav-review', label: '审阅台', hint: 'A4 单页定制简历灯箱与 AI 匹配透镜', group: '页面切换', icon: FileCheck2, run: () => onNavigate('review') },
      { id: 'nav-data', label: '数据全景', hint: 'Bento 趋势图表、渠道分布与抽屉详情', group: '页面切换', icon: Database, run: () => onNavigate('data') },
      { id: 'nav-queue', label: '投递管线', hint: '四列 Kanban 与 Edge 一键直达', group: '页面切换', icon: Kanban, run: () => onNavigate('queue') },
      { id: 'nav-insights', label: '复盘洞察', hint: '转化漏斗、临期预警与策略调优', group: '页面切换', icon: TrendingUp, run: () => onNavigate('insights') },
      { id: 'nav-inbox', label: '消息中心', hint: '系统提醒与每日摘要', group: '页面切换', icon: Bell, run: () => onNavigate('inbox') },
      { id: 'nav-settings', label: '系统设置', hint: '可视化模型配置、筛选规则与主题', group: '页面切换', icon: Settings, run: () => onNavigate('settings') },
      { id: 'act-seed', label: '一键载入示例体验数据', hint: '填充中性示例岗与单页 PDF', group: '快捷操作', icon: Sparkles, run: () => onQuickAction('seed') },
      { id: 'act-expand', label: '同步公开岗位与 Edge 标签页', hint: '运行公开源增量采集', group: '快捷操作', icon: RefreshCw, run: () => onQuickAction('expand') },
      { id: 'act-cc', label: '批量运行免费企业背调', hint: '巨潮上市核验 + 中小企风控', group: '快捷操作', icon: ShieldCheck, run: () => onQuickAction('batch_check') },
      { id: 'act-exp', label: '清理已过截止日期岗位', hint: '归档过期校招与实习', group: '快捷操作', icon: Trash2, run: () => onQuickAction('archive_expired') },
    ],
    [onNavigate, onQuickAction],
  )

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return commands
    return commands.filter(
      (c) => c.label.toLowerCase().includes(q) || c.hint.toLowerCase().includes(q) || c.group.includes(q),
    )
  }, [commands, query])

  useEffect(() => {
    if (open) {
      setQuery('')
      setActiveIdx(0)
      setTimeout(() => inputRef.current?.focus(), 10)
    }
  }, [open])

  if (!open) return null

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/55 backdrop-blur-sm pt-[14vh] px-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-[540px] overflow-hidden rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-surface)] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-label="命令面板"
      >
        <div className="flex items-center gap-2.5 border-b border-[var(--border-subtle)] px-4 py-3">
          <Search className="h-4 w-4 text-[var(--accent)]" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setActiveIdx(0)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                onClose()
              } else if (e.key === 'ArrowDown') {
                e.preventDefault()
                setActiveIdx((i) => (filtered.length ? (i + 1) % filtered.length : 0))
              } else if (e.key === 'ArrowUp') {
                e.preventDefault()
                setActiveIdx((i) => (filtered.length ? (i - 1 + filtered.length) % filtered.length : 0))
              } else if (e.key === 'Enter' && filtered[activeIdx]) {
                e.preventDefault()
                filtered[activeIdx].run()
                onClose()
              }
            }}
            placeholder="输入页面名称或快捷指令..."
            className="flex-1 bg-transparent text-[13.5px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
          />
          <Kbd>ESC</Kbd>
        </div>
        <div className="max-h-[340px] overflow-y-auto p-1.5">
          {filtered.length === 0 ? (
            <div className="py-8 text-center text-[12.5px] text-[var(--text-muted)]">没有匹配的命令</div>
          ) : (
            filtered.map((item, idx) => {
              const Icon = item.icon
              const active = idx === activeIdx
              return (
                <button
                  key={item.id}
                  type="button"
                  onMouseEnter={() => setActiveIdx(idx)}
                  onClick={() => {
                    item.run()
                    onClose()
                  }}
                  className={cn(
                    'flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left cursor-pointer',
                    active ? 'bg-[var(--bg-surface-2)] text-[var(--text-primary)]' : 'text-[var(--text-secondary)]',
                  )}
                >
                  <Icon className={cn('h-4 w-4 shrink-0', active ? 'text-[var(--accent)]' : 'text-[var(--text-muted)]')} />
                  <div className="min-w-0 flex-1">
                    <div className="text-[13px] font-medium text-[var(--text-primary)]">{item.label}</div>
                    <div className="text-[11.5px] text-[var(--text-muted)] truncate">{item.hint}</div>
                  </div>
                  <span className="text-[11px] text-[var(--text-muted)]">{item.group}</span>
                </button>
              )
            })
          )}
        </div>
      </div>
    </div>
  )
}
