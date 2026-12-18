import { EASE_OUT } from '@/lib/motion'

/** The one transition every step of every flow uses: it rises a little and fades in; the old step just fades out. Opacity + transform only. */
export const paneMotion = {
  initial: { opacity: 0, y: 14 },
  animate: { opacity: 1, y: 0, transition: { duration: 0.3, ease: EASE_OUT } },
  exit: { opacity: 0, transition: { duration: 0.14 } },
} as const
