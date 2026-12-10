import { describe, expect, it } from 'vitest'
import { ageText, arrivals, countsOf, firstName, greeting, newlyAdded, type TodoItem } from './directorTodo'

const item = (key: string, count: number): TodoItem => ({ key, group: 'money', group_label: 'Money', title: key, detail: '', count, href: '/x', urgency: 'high', oldest_at: null })

describe('director to-do helpers', () => {
  it('does not call the first load "new"', () => {
    expect(newlyAdded(null, [item('a', 2)])).toEqual([])
    expect(arrivals(null, [item('a', 2)])).toBe(0)
  })
  it('flags new items and growing counts, never shrinking ones', () => {
    const prev = countsOf([item('a', 2), item('b', 3)])
    const now = [item('a', 3), item('b', 1), item('c', 1)]
    expect(newlyAdded(prev, now).sort()).toEqual(['a', 'c'])
    expect(arrivals(prev, now)).toBe(2)
  })
  it('turns timestamps into friendly waiting times', () => {
    const now = Date.parse('2026-12-09T12:00:00Z')
    expect(ageText('2026-12-09T11:59:30Z', now)).toBe('just now')
    expect(ageText('2026-12-09T11:30:00Z', now)).toBe('waiting 30 min')
    expect(ageText('2026-12-09T08:00:00Z', now)).toBe('waiting 4 h')
    expect(ageText('2026-12-06T12:00:00Z', now)).toBe('waiting 3 days')
    expect(ageText(null, now)).toBe('')
  })
  it('greets by the time of day and takes the first name', () => {
    expect(greeting(new Date(2026, 11, 9, 8))).toBe('Good morning')
    expect(greeting(new Date(2026, 11, 9, 14))).toBe('Good afternoon')
    expect(greeting(new Date(2026, 11, 9, 20))).toBe('Good evening')
    expect(firstName('Okechukwu Wisdom Chidera')).toBe('Okechukwu')
  })
})
