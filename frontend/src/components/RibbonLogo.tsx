import { motion } from 'motion/react'

interface RibbonLogoProps {
  size?: number
  floating?: boolean
  showRipples?: boolean
}

export function RibbonLogo({
  size = 112,
  floating = true,
  showRipples = true,
}: RibbonLogoProps) {
  return (
    <div
      style={{ width: size, height: size }}
      className="relative flex items-center justify-center select-none"
    >
      {showRipples && (
        <>
          <motion.div
            animate={{ scale: [0.92, 1.18, 0.92], opacity: [0.55, 0.16, 0.55] }}
            transition={{ duration: 4.5, repeat: Infinity, ease: 'easeInOut' }}
            className="embossed-ring pointer-events-none absolute -inset-7"
          />
          <motion.div
            animate={{ scale: [0.95, 1.12, 0.95], opacity: [0.65, 0.25, 0.65] }}
            transition={{ duration: 4.5, delay: 0.4, repeat: Infinity, ease: 'easeInOut' }}
            className="embossed-ring pointer-events-none absolute -inset-2.5"
          />
          <div className="embossed-ring pointer-events-none absolute inset-1" />
        </>
      )}

      <motion.div
        animate={floating ? { y: [0, -3.5, 0] } : undefined}
        transition={
          floating ? { duration: 4.2, repeat: Infinity, ease: 'easeInOut' } : undefined
        }
        className="relative z-10 h-[76%] w-[76%]"
      >
        <svg
          viewBox="0 0 120 120"
          className="h-full w-full drop-shadow-[0_14px_24px_rgba(15,31,64,0.18)]"
          fill="none"
          aria-label="Job-auto Spatial Logo"
        >
          <defs>
            <linearGradient id="jobMatteTop" x1="22" y1="18" x2="96" y2="62" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.92" />
              <stop offset="55%" stopColor="#6B9BFF" stopOpacity="0.88" />
              <stop offset="100%" stopColor="#B8D0FA" />
            </linearGradient>
            <linearGradient id="jobMatteBot" x1="22" y1="60" x2="96" y2="102" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#7C98C8" />
              <stop offset="52%" stopColor="#CBD9F0" />
              <stop offset="100%" stopColor="#F1F5FB" />
            </linearGradient>
            <linearGradient id="jobNodeRim" x1="22" y1="44" x2="54" y2="76" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#FFFFFF" />
              <stop offset="100%" stopColor="#A5B8D8" />
            </linearGradient>
          </defs>

          <path
            d="M36 52 L84 22 C93 17, 102 24, 96 34 L76 47 C68 52, 52 57, 36 62 Z"
            fill="url(#jobMatteTop)"
            stroke="var(--accent-border)"
            strokeWidth="1.2"
          />
          <path
            d="M36 58 L96 86 C102 95, 93 103, 84 98 L36 68 Z"
            fill="url(#jobMatteBot)"
            stroke="var(--border-strong)"
            strokeWidth="1"
          />
          <rect
            x="22"
            y="45"
            width="28"
            height="30"
            rx="15"
            fill="url(#jobNodeRim)"
            stroke="var(--accent-border)"
            strokeWidth="1.2"
          />
          <circle cx="36" cy="60" r="6" fill="var(--accent)" />
        </svg>
      </motion.div>
    </div>
  )
}
