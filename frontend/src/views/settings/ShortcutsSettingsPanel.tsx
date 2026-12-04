import { useEffect, useState } from 'react'
import { Keyboard, RotateCcw } from 'lucide-react'
import {
  SHORTCUT_DEFINITIONS,
  eventToCombo,
  useShortcuts,
  type ShortcutActionId,
  type ShortcutGroup,
} from '../../lib/shortcuts'
import { cn } from '../../lib/utils'
import { Button } from '../../components/ui/Button'

interface ShortcutsSettingsPanelProps {
  onToast: (text: string, tone?: 'ok' | 'error' | 'info') => void
}

const GROUPS: ShortcutGroup[] = ['全局与导航', '审阅台', '简历工作室']

export function ShortcutsSettingsPanel({ onToast }: ShortcutsSettingsPanelProps) {
  const { shortcuts, updateShortcut, resetOne, resetAll } = useShortcuts()
  const [recordingId, setRecordingId] = useState<ShortcutActionId | null>(null)

  useEffect(() => {
    if (!recordingId) return
    const onKeyDown = (e: KeyboardEvent) => {
      e.preventDefault()
      e.stopPropagation()
      if (e.key === 'Escape') {
        setRecordingId(null)
        return
      }
      const combo = eventToCombo(e)
      if (!combo) return
      const res = updateShortcut(recordingId, combo)
      if (!res.ok) {
        onToast(res.error || '快捷键冲突', 'error')
        return
      }
      setRecordingId(null)
      onToast(`快捷键已更新为 ${combo}，立即生效`, 'ok')
    }
    window.addEventListener('keydown', onKeyDown, true)
    return () => window.removeEventListener('keydown', onKeyDown, true)
  }, [onToast, recordingId, updateShortcut])

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">自定义快捷键</h2>
          <p className="text-[12px] text-[var(--text-secondary)]">
            点击任意按键胶囊后直接按下新组合键即可绑定（按 Esc 取消），修改自动保存在本机并实时热生效
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            setRecordingId(null)
            resetAll()
            onToast('已恢复全部默认快捷键', 'ok')
          }}
        >
          <RotateCcw className="h-3.5 w-3.5" />
          一键恢复默认
        </Button>
      </div>

      {GROUPS.map((group) => {
        const items = SHORTCUT_DEFINITIONS.filter((d) => d.group === group)
        return (
          <div key={group} className="space-y-2">
            <div className="flex items-center gap-1.5 text-[12px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              <Keyboard className="h-3.5 w-3.5 text-[var(--accent)]" />
              <span>{group}</span>
            </div>
            <div className="divide-y divide-[var(--border-subtle)] overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]">
              {items.map((item) => {
                const current = shortcuts[item.id]
                const isRecording = recordingId === item.id
                const isModified = current !== item.defaultCombo
                return (
                  <div
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="text-[13px] font-medium text-[var(--text-primary)]">{item.label}</div>
                      <div className="text-[11px] text-[var(--text-muted)]">{item.description}</div>
                    </div>

                    <div className="flex items-center gap-2">
                      {isModified && !isRecording && (
                        <button
                          type="button"
                          title={`恢复默认 (${item.defaultCombo})`}
                          onClick={() => {
                            resetOne(item.id)
                            onToast(`「${item.label}」已恢复为 ${item.defaultCombo}`, 'info')
                          }}
                          className="cursor-pointer rounded-md px-1.5 py-0.5 text-[11px] text-[var(--text-muted)] hover:bg-[var(--bg-surface-2)] hover:text-[var(--text-primary)]"
                        >
                          重置
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => setRecordingId(isRecording ? null : item.id)}
                        className={cn(
                          'min-w-[104px] cursor-pointer rounded-lg border px-3 py-1 font-mono text-[12px] font-semibold transition-all',
                          isRecording
                            ? 'animate-pulse border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)] ring-2 ring-[var(--accent)]/25'
                            : 'border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--text-primary)] hover:border-[var(--accent)]',
                        )}
                      >
                        {isRecording ? '请按键...' : current}
                      </button>
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        )
      })}
    </div>
  )
}
