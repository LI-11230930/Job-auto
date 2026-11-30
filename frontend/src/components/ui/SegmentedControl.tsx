import { cn } from '../../lib/utils'

export interface SegmentedOption<T extends string> {
  value: T
  label: string
  count?: number
}

interface SegmentedControlProps<T extends string> {
  value: T
  onChange: (next: T) => void
  options: SegmentedOption<T>[]
  size?: 'xs' | 'sm'
  className?: string
}

export function SegmentedControl<T extends string>({
  value,
  onChange,
  options,
  size = 'sm',
  className,
}: SegmentedControlProps<T>) {
  return (
    <div
      className={cn(
        'inline-flex items-center rounded-lg bg-[var(--bg-surface-2)] p-0.5 border border-[var(--border-subtle)]',
        className,
      )}
      role="tablist"
    >
      {options.map((opt) => {
        const active = opt.value === value
        return (
          <button
            key={opt.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(opt.value)}
            className={cn(
              'inline-flex items-center justify-center gap-1 rounded-[6px] font-medium cursor-pointer whitespace-nowrap',
              size === 'xs' ? 'px-2.5 py-1 text-[11.5px]' : 'px-3 py-1 text-[12px]',
              active
                ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm border border-[var(--border-subtle)]'
                : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] border border-transparent',
            )}
          >
            <span>{opt.label}</span>
            {opt.count !== undefined && (
              <span className={cn('font-mono-num text-[10.5px]', active ? 'text-[var(--accent)]' : 'text-[var(--text-muted)]')}>
                {opt.count}
              </span>
            )}
          </button>
        )
      })}
    </div>
  )
}
