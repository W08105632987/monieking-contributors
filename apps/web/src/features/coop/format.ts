/** Number formats for the cooperative screens: whole numbers people can read at a glance, never decimals like "0.4 months" or "₦5.5K". */

/** Whole naira with thousands separators: ₦5,500. Kobo are rounded away. */
export const wholeNaira = (kobo: number): string => `${kobo < 0 ? '−' : ''}₦${Math.round(Math.abs(kobo) / 100).toLocaleString('en-NG')}`

/**
 * How long someone has been a member, in words: "Joined today", "12 days", "4 months", "1 year 3 months".
 * `days` is exact (preferred). `months` (a decimal from older responses) is only used when `days` is missing.
 */
export function memberFor(days: number | null | undefined, months?: number | null): string {
  const d = Math.max(0, Math.round(days ?? (months ?? 0) * 30.4))
  if (d < 1) return 'Joined today'
  if (d < 31) return `${d} day${d === 1 ? '' : 's'}`
  const m = Math.floor(d / 30.4)
  if (m < 12) return `${m} month${m === 1 ? '' : 's'}`
  const y = Math.floor(m / 12)
  const r = m % 12
  return `${y} year${y === 1 ? '' : 's'}${r ? ` ${r} month${r === 1 ? '' : 's'}` : ''}`
}
