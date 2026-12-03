import type { ReactNode } from 'react'
import { motion } from 'motion/react'
import { MICRO_SPRING } from '../../lib/motion'
import { cn } from '../../lib/utils'

export type BadgeTone = 'amber' | 'accent' | 'emerald' | 'slate'

const TONE_MAP: Record<BadgeTone, string> = {
  amber:
    'bg-[#FF8A00] text-white border-[#FF9E2C] shadow-[0_6px_16px_-4px_rgba(255,138,0,0.42)]',
  accent:
    'bg-[var(--accent-soft)] text-[var(--accent)] border-[var(--accent-border)]',
  emerald:
    'bg-[var(--emerald-soft)] text-[var(--emerald)] border-[var(--emerald)]/30',
  slate:
    'bg-[var(--bg-surface-2)] text-[var(--text-secondary)] border-[var(--border-subtle)]',
}

interface StatusBadgeProps {
  children: ReactNode
  tone?: BadgeTone
  className?: string
  pulse?: boolean
}

export function StatusBadge({
  children,
  tone = 'amber',
  className = '',
  pulse = false,
}: StatusBadgeProps) {
  return (
    <motion.span
      initial={{ opacity: 0, scale: 0.85 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0, scale: 0.85 }}
      transition={MICRO_SPRING}
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[10.5px] font-semibold tracking-wider whitespace-nowrap',
        TONE_MAP[tone],
        className,
      )}
    >
      {pulse && (
        <span className="relative flex h-1.5 w-1.5">
          <motion.span
            animate={{ scale: [1, 1.9, 1], opacity: [0.9, 0, 0.9] }}
            transition={{ duration: 2.0, repeat: Infinity, ease: 'easeInOut' }}
            className="absolute inline-flex h-full w-full rounded-full bg-current"
          />
          <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-current" />
        </span>
      )}
      {children}
    </motion.span>
  )
}
