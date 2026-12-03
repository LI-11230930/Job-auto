import type { PointerEvent, ReactNode } from 'react'
import { motion, type HTMLMotionProps } from 'motion/react'
import { Check } from 'lucide-react'
import { MICRO_SPRING } from '../../lib/motion'
import { cn } from '../../lib/utils'

export type GlowButtonTone = 'primary' | 'glass' | 'ghost' | 'accent'

interface GlowButtonProps extends Omit<HTMLMotionProps<'button'>, 'children'> {
  children: ReactNode
  tone?: GlowButtonTone
  size?: 'sm' | 'md' | 'lg'
  morphState?: 'idle' | 'loading' | 'done'
}

const TONE_CLASSES: Record<GlowButtonTone, string> = {
  primary:
    'bg-[var(--cta-bg)] text-[var(--cta-fg)] shadow-[0_10px_24px_-6px_rgba(15,23,42,0.34)] border border-black/10',
  accent:
    'bg-[var(--accent)] text-white shadow-[0_10px_24px_-6px_var(--accent-border)] border border-white/20',
  glass:
    'bg-[var(--active-surface-bg)] text-[var(--text-primary)] border border-[var(--border-subtle)] shadow-[0_4px_14px_-4px_rgba(15,23,42,0.08)]',
  ghost:
    'bg-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-transparent',
}

const SIZE_CLASSES: Record<'sm' | 'md' | 'lg', string> = {
  sm: 'h-8 px-3.5 text-[11.5px] gap-1.5',
  md: 'h-9 px-4.5 text-[12px] gap-2',
  lg: 'h-10.5 px-5.5 text-[12.5px] gap-2',
}

export function GlowButton({
  children,
  tone = 'primary',
  size = 'md',
  morphState = 'idle',
  className = '',
  onPointerMove,
  type = 'button',
  ...rest
}: GlowButtonProps) {
  const handleMove = (e: PointerEvent<HTMLButtonElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    e.currentTarget.style.setProperty('--x', `${e.clientX - rect.left}px`)
    e.currentTarget.style.setProperty('--y', `${e.clientY - rect.top}px`)
    onPointerMove?.(e)
  }

  const isCompactMorph = morphState === 'loading' || morphState === 'done'
  const effectiveTone = isCompactMorph ? 'accent' : tone

  return (
    <motion.button
      layout
      type={type}
      data-tone={effectiveTone}
      onPointerMove={handleMove}
      whileHover={{ scale: 1.02 }}
      whileTap={{ scale: 0.97 }}
      transition={MICRO_SPRING}
      className={cn(
        'glow-btn-surface inline-flex items-center justify-center rounded-full font-semibold tracking-wide select-none cursor-pointer whitespace-nowrap disabled:opacity-45 disabled:pointer-events-none',
        TONE_CLASSES[effectiveTone],
        isCompactMorph ? 'h-9 w-9 px-0' : SIZE_CLASSES[size],
        className,
      )}
      {...rest}
    >
      {morphState === 'loading' ? (
        <motion.span
          animate={{ rotate: 360 }}
          transition={{ duration: 0.7, repeat: Infinity, ease: 'linear' }}
          className="h-4 w-4 rounded-full border-2 border-white/35 border-t-white"
        />
      ) : morphState === 'done' ? (
        <motion.span
          initial={{ scale: 0.5, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          transition={MICRO_SPRING}
        >
          <Check strokeWidth={2.2} className="h-4 w-4 text-white" />
        </motion.span>
      ) : (
        <motion.span layout="position" className="inline-flex items-center gap-1.5">
          {children}
        </motion.span>
      )}
    </motion.button>
  )
}
