import type { HTMLAttributes } from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { cn } from '../../lib/utils'

const badgeVariants = cva(
  'inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium leading-4 whitespace-nowrap border',
  {
    variants: {
      tone: {
        neutral: 'bg-[var(--bg-surface-2)] text-[var(--text-secondary)] border-[var(--border-subtle)]',
        signal: 'bg-[var(--accent-soft)] text-[var(--accent)] border-[var(--accent-border)]',
        pass: 'bg-[var(--emerald-soft)] text-[var(--emerald)] border-[var(--emerald)]/25',
        warn: 'bg-[var(--amber-soft)] text-[var(--amber)] border-[var(--amber)]/25',
        danger: 'bg-[var(--rose-soft)] text-[var(--rose)] border-[var(--rose)]/25',
        info: 'bg-[var(--info-soft)] text-[var(--info)] border-[var(--info)]/25',
      },
    },
    defaultVariants: {
      tone: 'neutral',
    },
  },
)

export interface BadgeProps
  extends HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, tone, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />
}
