import type { CSSProperties } from 'react'

/** Where a banner sits when two share a row. The two facing top corners are pressed in (a scooped notch) so the pair reads as one styled piece. */
export type BannerEdge = 'left' | 'right' | undefined

const R = 22
export function edgeStyle(edge: BannerEdge): CSSProperties | undefined {
  if (!edge) return undefined
  const m = `radial-gradient(circle ${R}px at ${edge === 'left' ? '100%' : '0'} 0, transparent ${R - 1}px, #000 ${R}px)`
  return { WebkitMaskImage: m, maskImage: m }
}
