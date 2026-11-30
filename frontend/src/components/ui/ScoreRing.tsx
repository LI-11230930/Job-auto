import { cn } from '../../lib/utils'

export function ScoreRing({
  score,
  size = 38,
  strokeWidth = 3.2,
  className,
}: {
  score: number | null | undefined
  size?: number
  strokeWidth?: number
  className?: string
}) {
  const val = Math.max(0, Math.min(100, Math.round(Number(score ?? 0))))
  const r = (size - strokeWidth) / 2
  const circ = 2 * Math.PI * r
  const offset = circ * (1 - val / 100)
  const color =
    val >= 85
      ? 'var(--emerald)'
      : val >= 70
        ? 'var(--accent)'
        : val >= 55
          ? 'var(--amber)'
          : 'var(--text-muted)'

  return (
    <div
      className={cn('relative inline-flex shrink-0 items-center justify-center', className)}
      style={{ width: size, height: size }}
    >
      <svg width={size} height={size} className="-rotate-90">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke="var(--border-subtle)"
          strokeWidth={strokeWidth}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={color}
          strokeWidth={strokeWidth}
          strokeDasharray={circ}
          strokeDashoffset={offset}
          strokeLinecap="round"
        />
      </svg>
      <span
        className="absolute font-mono-num font-semibold text-[var(--text-primary)]"
        style={{ fontSize: size >= 50 ? 15 : size >= 40 ? 12.5 : 11 }}
      >
        {val}
      </span>
    </div>
  )
}
