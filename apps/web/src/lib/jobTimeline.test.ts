import { describe, expect, it } from 'vitest'
import { dayLabel, fmtDuration, groupByDay, isOpen, jobDay, secondsSince } from './jobTimeline'

describe('job timeline helpers', () => {
  it('writes durations a director can read at a glance', () => {
    expect(fmtDuration(20)).toBe('under a minute')
    expect(fmtDuration(12 * 60)).toBe('12 min')
    expect(fmtDuration(3 * 3600)).toBe('3 h')
    expect(fmtDuration(3 * 3600 + 12 * 60)).toBe('3 h 12 min')
    expect(fmtDuration(2 * 86400 + 4 * 3600)).toBe('2 d 4 h')
    expect(fmtDuration(null)).toBe('')
  })
  it('batches jobs by the day they were done, newest first as given', () => {
    const now = new Date(2026, 11, 14, 15, 0)
    const at = (d: number, h: number) => new Date(2026, 11, d, h).toISOString()
    const jobs = [{ id: 1, done_at: at(14, 12), created_at: at(14, 9) }, { id: 2, done_at: null, created_at: at(14, 8) }, { id: 3, done_at: at(13, 17), created_at: at(12, 1) }, { id: 4, done_at: at(10, 9), created_at: at(9, 9) }]
    const g = groupByDay(jobs, jobDay, now)
    expect([g[0].label, g[1].label]).toEqual(['Today', 'Yesterday'])
    expect(g[2].label).toContain('2026')
    expect(g.map((x) => x.items.map((j) => j.id))).toEqual([[1, 2], [3], [4]])
  })
  it('says Today and Yesterday', () => {
    const now = new Date(2026, 11, 14, 15, 0)
    expect(dayLabel('2026-12-14', now)).toBe('Today')
    expect(dayLabel('2026-12-13', now)).toBe('Yesterday')
  })
  it('knows which stages are still open', () => {
    expect(['pending', 'processing', 'awaiting_provider'].every(isOpen)).toBe(true)
    expect(isOpen('completed') || isOpen('failed')).toBe(false)
    expect(secondsSince(new Date(Date.now() - 90_000).toISOString())).toBeGreaterThanOrEqual(90)
  })
})
