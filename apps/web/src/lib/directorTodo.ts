/** Small pure helpers for the director's to-do list (kept apart from the component so they can be tested). */

export type TodoItem = {
  key: string
  group: string
  group_label: string
  title: string
  detail: string
  count: number
  href: string
  urgency: 'high' | 'medium' | 'low'
  oldest_at: string | null
}

export type TodoPayload = { items: TodoItem[]; total: number; urgent: number; generated_at: string }

export function countsOf(items: TodoItem[]): Record<string, number> {
  const out: Record<string, number> = {}
  for (const i of items) out[i.key] = i.count
  return out
}

/** Keys that are new, or whose count went UP, since the last look. Going down (work being done) is never "new". */
export function newlyAdded(prev: Record<string, number> | null, items: TodoItem[]): string[] {
  if (prev === null) return []
  return items.filter(i => i.count > (prev[i.key] ?? 0)).map(i => i.key)
}

/** How many individual things arrived since the last look. */
export function arrivals(prev: Record<string, number> | null, items: TodoItem[]): number {
  if (prev === null) return 0
  return items.reduce((n, i) => n + Math.max(0, i.count - (prev[i.key] ?? 0)), 0)
}

export function ageText(iso: string | null, now: number = Date.now()): string {
  if (!iso) return ''
  const mins = Math.max(0, Math.floor((now - new Date(iso).getTime()) / 60000))
  if (mins < 2) return 'just now'
  if (mins < 60) return `waiting ${mins} min`
  const h = Math.floor(mins / 60)
  if (h < 24) return `waiting ${h} h`
  const d = Math.floor(h / 24)
  return `waiting ${d} day${d === 1 ? '' : 's'}`
}

export function greeting(d: Date = new Date()): string {
  const h = d.getHours()
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
}

export function firstName(full: string | undefined | null): string {
  return (full ?? '').trim().split(/\s+/)[0] ?? ''
}
