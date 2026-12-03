import type { Transition } from 'motion/react'

/**
 * Container morph spring: crisp settling without overshoot.
 */
export const MORPH_SPRING: Transition = {
  type: 'spring',
  stiffness: 280,
  damping: 28,
  mass: 0.9,
}

/**
 * Micro-interaction spring: tactile hover, pill pop-in, check feedback.
 */
export const MICRO_SPRING: Transition = {
  type: 'spring',
  stiffness: 420,
  damping: 24,
}
