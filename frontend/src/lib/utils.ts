import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function formatScoreColor(score: number | null | undefined): 'signal' | 'pass' | 'neutral' | 'warn' {
  const n = Number(score ?? 0)
  if (n >= 85) return 'signal'
  if (n >= 70) return 'pass'
  if (n >= 55) return 'neutral'
  return 'warn'
}

export function formatChannelLabel(channel: string | undefined): string {
  switch ((channel || '').toLowerCase()) {
    case 'company_portal':
      return '官网网申'
    case 'third_party':
      return '平台直聊'
    case 'email':
      return '邮箱直投'
    default:
      return '待确认渠道'
  }
}

export function formatDecisionLabel(decision: string | undefined): string {
  switch ((decision || 'pending').toLowerCase()) {
    case 'approve':
      return '已通过'
    case 'reject':
      return '已跳过'
    case 'later':
      return '暂缓'
    default:
      return '待审核'
  }
}

export function formatShortDate(iso: string | undefined): string {
  if (!iso) return '—'
  return iso.slice(0, 10)
}
