import type { ReactNode } from 'react'
import { motion, type HTMLMotionProps } from 'motion/react'
import type { LucideIcon } from 'lucide-react'
import { MORPH_SPRING } from '../../lib/motion'
import { cn } from '../../lib/utils'

interface GlassCardProps extends Omit<HTMLMotionProps<'div'>, 'children'> {
  children: ReactNode
  watermark?: LucideIcon
  concentricCorner?: 'tr' | 'tl-br' | 'none'
  elevated?: boolean
  interactive?: boolean
}

export function GlassCard({
  children,
  watermark: WatermarkIcon,
  concentricCorner = 'none',
  elevated = false,
  interactive = false,
  className = '',
  transition,
  ...rest
}: GlassCardProps) {
  const hasExplicitPosition = /\b(absolute|fixed|sticky)\b/.test(className)

  return (
    <motion.div
      transition={transition ?? MORPH_SPRING}
      whileHover={interactive ? { y: -1.5, scale: 1.003 } : undefined}
      className={cn(
        hasExplicitPosition ? '' : 'relative',
        'specular-rim overflow-hidden rounded-[18px]',
        elevated ? 'spatial-elevated-card' : 'spatial-bento-card',
        interactive && 'cursor-pointer',
        className,
      )}
      {...rest}
    >
      {concentricCorner === 'tr' && (
        <div className="pointer-events-none absolute -top-14 -right-14 h-52 w-52 opacity-75">
          <div className="embossed-ring absolute inset-0" />
          <div className="embossed-ring absolute inset-5" />
          <div className="embossed-ring absolute inset-10" />
        </div>
      )}

      {concentricCorner === 'tl-br' && (
        <>
          <div className="pointer-events-none absolute -top-24 -left-24 h-72 w-72 opacity-65">
            <div className="embossed-ring absolute inset-0" />
            <div className="embossed-ring absolute inset-7" />
            <div className="embossed-ring absolute inset-14" />
          </div>
          <div className="pointer-events-none absolute -bottom-24 -right-24 h-72 w-72 opacity-65">
            <div className="embossed-ring absolute inset-0" />
            <div className="embossed-ring absolute inset-7" />
            <div className="embossed-ring absolute inset-14" />
          </div>
        </>
      )}

      <div className="relative z-10 h-full w-full">{children}</div>

      {WatermarkIcon && (
        <WatermarkIcon
          strokeWidth={1.25}
          aria-hidden="true"
          className="pointer-events-none absolute right-5 top-5 h-12 w-12 text-[var(--text-muted)] opacity-[0.16]"
        />
      )}
    </motion.div>
  )
}
