/** Helpers for the director's Service Worker Command: day batches, durations and stage look. */

export type Stage = 'pending' | 'processing' | 'awaiting_provider' | 'completed' | 'failed'

/** "under a minute", "12 min", "3 h 12 min", "2 d 4 h". */
export function fmtDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return ''
  const s = Math.max(0, Math.floor(seconds))
  if (s < 60) return 'under a minute'
  const mins = Math.floor(s / 60)
  if (mins < 60) return `${mins} min`
  const h = Math.floor(mins / 60), m = mins % 60
  if (h < 24) return m ? `${h} h ${m} min` : `${h} h`
  const d = Math.floor(h / 24), hh = h % 24
  return hh ? `${d} d ${hh} h` : `${d} d`
}

/** Local calendar day of a timestamp, as YYYY-MM-DD. */
export function dayKey(iso: string): string {
  const d = new Date(iso)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export function dayLabel(key: string, now: Date = new Date()): string {
  const today = dayKey(now.toISOString())
  const y = new Date(now); y.setDate(y.getDate() - 1)
  if (key === today) return 'Today'
  if (key === dayKey(y.toISOString())) return 'Yesterday'
  const [yy, mm, dd] = key.split('-').map(Number)
  return new Date(yy, mm - 1, dd).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })
}

/** Batches in the order given: a new batch starts whenever the day changes. */
export function groupByDay<T>(items: T[], at: (item: T) => string, now: Date = new Date()): { key: string; label: string; items: T[] }[] {
  const out: { key: string; label: string; items: T[] }[] = []
  for (const it of items) {
    const key = dayKey(at(it))
    const last = out[out.length - 1]
    if (last && last.key === key) last.items.push(it)
    else out.push({ key, label: dayLabel(key, now), items: [it] })
  }
  return out
}

/** The day a job counts under: when it was done, or when it started if it is still open. */
export const jobDay = (j: { done_at?: string | null; created_at: string }): string => j.done_at ?? j.created_at

export const secondsSince = (iso: string | null | undefined, now: number = Date.now()): number | null =>
  iso ? Math.max(0, Math.floor((now - new Date(iso).getTime()) / 1000)) : null

export const STAGE_TEXT: Record<Stage, string> = {
  pending: 'Waiting to be picked up', processing: 'Being processed', awaiting_provider: 'Awaiting provider', completed: 'Completed', failed: 'Failed',
}

export const isOpen = (s: Stage | string | undefined): boolean => s === 'pending' || s === 'processing' || s === 'awaiting_provider'
