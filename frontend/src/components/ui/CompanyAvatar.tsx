import { useEffect, useState } from 'react'
import { cn } from '../../lib/utils'

const AVATAR_TONES = [
  'bg-[rgba(104,123,184,0.14)] text-[var(--accent)] border-[rgba(104,123,184,0.26)]',
  'bg-[rgba(75,155,126,0.13)] text-[var(--emerald)] border-[rgba(75,155,126,0.25)]',
  'bg-[rgba(94,132,181,0.13)] text-[var(--info)] border-[rgba(94,132,181,0.25)]',
  'bg-[rgba(196,149,82,0.13)] text-[var(--amber)] border-[rgba(196,149,82,0.25)]',
  'bg-[rgba(194,107,121,0.12)] text-[var(--rose)] border-[rgba(194,107,121,0.24)]',
  'bg-[var(--bg-surface-2)] text-[var(--text-secondary)] border-[var(--border-strong)]',
]

function hashName(name: string): number {
  let h = 0
  for (let i = 0; i < name.length; i++) {
    h = (h * 31 + name.charCodeAt(i)) | 0
  }
  return Math.abs(h)
}

function extractInitials(name: string): string {
  const clean = (name || '企').replace(/[（(].*?[）)]/g, '').trim()
  if (/^[a-zA-Z0-9\s]+$/.test(clean)) {
    const parts = clean.split(/\s+/).filter(Boolean)
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase()
    return clean.slice(0, 2).toUpperCase()
  }
  return clean.slice(0, 2) || '企'
}

export function CompanyAvatar({
  name,
  logoUrl,
  size = 'md',
  className,
}: {
  name: string
  logoUrl?: string | null
  size?: 'xs' | 'sm' | 'md' | 'lg'
  className?: string
}) {
  const [imgFailed, setImgFailed] = useState(false)

  useEffect(() => {
    setImgFailed(false)
  }, [logoUrl])

  const tone = AVATAR_TONES[hashName(name || '') % AVATAR_TONES.length]
  const initials = extractInitials(name)
  const dims =
    size === 'xs'
      ? 'h-6 w-6 text-[10px] rounded-md'
      : size === 'sm'
        ? 'h-8 w-8 text-[11px] rounded-lg'
        : size === 'lg'
          ? 'h-11 w-11 text-[14px] rounded-xl'
          : 'h-9 w-9 text-[12px] rounded-xl'

  const cleanLogoUrl = (logoUrl || '').trim()
  if (cleanLogoUrl && !imgFailed) {
    return (
      <div
        className={cn(
          'inline-flex shrink-0 items-center justify-center overflow-hidden border border-[var(--border-subtle)] bg-white/95 p-1 select-none',
          dims,
          className,
        )}
      >
        <img
          src={cleanLogoUrl}
          alt={name}
          loading="lazy"
          decoding="async"
          onError={() => setImgFailed(true)}
          className="h-full w-full object-contain"
        />
      </div>
    )
  }

  return (
    <div
      className={cn(
        'inline-flex shrink-0 items-center justify-center border font-semibold select-none',
        tone,
        dims,
        className,
      )}
    >
      {initials}
    </div>
  )
}
