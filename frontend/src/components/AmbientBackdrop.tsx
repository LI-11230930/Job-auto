import type { ReactNode } from 'react'
import { getPaletteMeta, type StudioPalette, type StudioTheme } from '../lib/palettes'

interface AmbientBackdropProps {
  theme: StudioTheme
  palette: StudioPalette
  children: ReactNode
}

/**
 * In-window sculpted Bloom light field so multi-tier frosted acrylic refraction
 * stays crisp and predictable regardless of whatever sits behind Electron on Windows.
 */
export function AmbientBackdrop({ theme, palette, children }: AmbientBackdropProps) {
  const meta = getPaletteMeta(palette)
  const c = theme === 'dark' ? meta.petalsDark : meta.petalsLight

  return (
    <div
      className="relative flex h-screen w-screen items-center justify-center overflow-hidden p-3 sm:p-4 text-[var(--text-primary)]"
      style={{
        background: `radial-gradient(ellipse 92% 82% at 50% 42%, ${c.skyInner} 0%, ${c.skyMid} 56%, ${c.skyOuter} 100%)`,
      }}
    >
      <svg
        viewBox="0 0 1440 900"
        preserveAspectRatio="xMidYMid slice"
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 h-full w-full"
      >
        <defs>
          <radialGradient id="jobPetalDeep" cx="35%" cy="35%" r="72%">
            <stop offset="0%" stopColor={c.deepStart} />
            <stop offset="48%" stopColor={c.deepMid} />
            <stop offset="100%" stopColor={c.deepEnd} />
          </radialGradient>
          <radialGradient id="jobPetalMid" cx="62%" cy="28%" r="70%">
            <stop offset="0%" stopColor={c.midStart} />
            <stop offset="48%" stopColor={c.deepMid} />
            <stop offset="100%" stopColor={c.midEnd} />
          </radialGradient>
          <linearGradient id="jobPetalRim" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={c.rimStart} stopOpacity="0.90" />
            <stop offset="52%" stopColor={c.deepStart} stopOpacity="0.80" />
            <stop offset="100%" stopColor={c.deepEnd} stopOpacity="0.94" />
          </linearGradient>
        </defs>

        <ellipse cx="720" cy="430" rx="540" ry="390" fill={c.halo} opacity={theme === 'dark' ? '0.16' : '0.22'} />
        <path
          d="M275 505 C235 300, 415 170, 650 225 C770 255, 760 440, 625 565 C490 690, 315 680, 275 505 Z"
          fill="url(#jobPetalDeep)"
        />
        <path
          d="M520 265 C555 88, 865 62, 1020 205 C1140 318, 1025 510, 810 475 C645 448, 495 390, 520 265 Z"
          fill="url(#jobPetalMid)"
        />
        <path
          d="M250 565 C305 430, 520 420, 675 515 C815 600, 745 815, 515 795 C320 778, 205 675, 250 565 Z"
          fill="url(#jobPetalRim)"
        />
        <path
          d="M660 520 C755 375, 1065 375, 1175 525 C1270 658, 1110 835, 865 805 C690 784, 595 620, 660 520 Z"
          fill="url(#jobPetalDeep)"
        />
        <path
          d="M465 445 C490 285, 735 235, 905 335 C1030 410, 995 570, 815 605 C635 640, 445 575, 465 445 Z"
          fill="url(#jobPetalMid)"
          opacity="0.88"
        />
      </svg>

      <div className="relative z-10 flex h-full w-full items-center justify-center">
        {children}
      </div>
    </div>
  )
}
