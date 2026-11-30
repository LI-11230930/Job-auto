import type { ReactNode } from 'react'
import { cn } from '../../lib/utils'

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      className={cn(
        'inline-flex items-center justify-center rounded border border-current/20 bg-black/5 px-1 py-0.2 text-[10px] font-mono-num leading-3.5 opacity-80',
        className,
      )}
    >
      {children}
    </kbd>
  )
}
