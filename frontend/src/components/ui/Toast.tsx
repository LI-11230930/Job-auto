import { CheckCircle2, AlertCircle, Info } from 'lucide-react'

export interface ToastMessage {
  id: number
  text: string
  tone?: 'ok' | 'error' | 'info'
}

export function ToastStack({ items }: { items: ToastMessage[] }) {
  if (items.length === 0) return null
  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 pointer-events-none">
      {items.map((item) => (
        <div
          key={item.id}
          className="pointer-events-auto glass-dock flex items-center gap-2 rounded-xl border border-[var(--border-strong)] px-3.5 py-2.5 text-[12.5px] text-[var(--text-primary)] shadow-2xl"
        >
          {item.tone === 'error' ? (
            <AlertCircle className="h-4 w-4 text-[var(--rose)] shrink-0" />
          ) : item.tone === 'ok' ? (
            <CheckCircle2 className="h-4 w-4 text-[var(--emerald)] shrink-0" />
          ) : (
            <Info className="h-4 w-4 text-[var(--accent)] shrink-0" />
          )}
          <span>{item.text}</span>
        </div>
      ))}
    </div>
  )
}
