import { motion } from 'motion/react'

interface RibbonLogoProps {
  size?: number
  floating?: boolean
  showRipples?: boolean
}

/**
 * 下一站 (NextStop) Brand Emblem — N1 Transit Route Monogram
 * Matte obsidian squircle + crisp white N route + signal vermilion destination ring.
 */
export function RibbonLogo({
  size = 112,
  floating = false,
  showRipples = false,
}: RibbonLogoProps) {
  return (
    <div
      style={{ width: size, height: size }}
      className="relative flex items-center justify-center select-none"
    >
      {showRipples && (
        <>
          <motion.div
            animate={{ scale: [0.94, 1.16, 0.94], opacity: [0.45, 0.12, 0.45] }}
            transition={{ duration: 4.5, repeat: Infinity, ease: 'easeInOut' }}
            className="embossed-ring pointer-events-none absolute -inset-6"
          />
          <motion.div
            animate={{ scale: [0.96, 1.10, 0.96], opacity: [0.55, 0.2, 0.55] }}
            transition={{ duration: 4.5, delay: 0.35, repeat: Infinity, ease: 'easeInOut' }}
            className="embossed-ring pointer-events-none absolute -inset-2.5"
          />
        </>
      )}

      <motion.div
        animate={floating ? { y: [0, -3, 0] } : undefined}
        transition={
          floating ? { duration: 4.2, repeat: Infinity, ease: 'easeInOut' } : undefined
        }
        className="relative z-10 h-full w-full"
      >
        <svg
          viewBox="0 0 240 240"
          className="h-full w-full drop-shadow-[0_10px_20px_rgba(18,19,23,0.26)]"
          fill="none"
          aria-label="下一站 NextStop Logo"
        >
          <rect x="6" y="6" width="228" height="228" rx="54" fill="#121317" />
          <rect
            x="7.5"
            y="7.5"
            width="225"
            height="225"
            rx="52.5"
            stroke="#FFFFFF"
            strokeOpacity="0.14"
            strokeWidth="2.5"
          />
          <path d="M64 172 V74" stroke="#FFFFFF" strokeWidth="20" strokeLinecap="round" />
          <path
            d="M64 74 L170 166"
            stroke="#FFFFFF"
            strokeOpacity="0.32"
            strokeWidth="20"
            strokeLinecap="round"
          />
          <path d="M64 172 L170 74" stroke="#FFFFFF" strokeWidth="20" strokeLinecap="round" />
          <path d="M170 166 V98" stroke="#FFFFFF" strokeWidth="20" strokeLinecap="round" />
          <circle cx="170" cy="70" r="18" fill="#FF5E1A" />
          <circle cx="170" cy="70" r="7" fill="#121317" />
          <circle cx="64" cy="172" r="6" fill="#121317" />
        </svg>
      </motion.div>
    </div>
  )
}
