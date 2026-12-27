import { describe, it, expect } from 'vitest'
import { memberFor, wholeNaira } from './format'

describe('memberFor', () => {
  it('says days for a new member instead of "0.4 months"', () => {
    expect(memberFor(12)).toBe('12 days')
    expect(memberFor(1)).toBe('1 day')
    expect(memberFor(0)).toBe('Joined today')
    expect(memberFor(null, 0.4)).toBe('12 days')   // an older response with only the decimal
  })
  it('says whole months, then years and months', () => {
    expect(memberFor(31)).toBe('1 month')
    expect(memberFor(130)).toBe('4 months')
    expect(memberFor(400)).toBe('1 year 1 month')
    expect(memberFor(730)).toBe('2 years')
  })
  it('never shows a decimal', () => {
    for (const d of [3, 17, 29, 31, 45, 100, 200, 364, 366, 500, 1000]) expect(memberFor(d)).not.toMatch(/\./)
  })
})

describe('wholeNaira', () => {
  it('shows whole naira, no K or M and no kobo', () => {
    expect(wholeNaira(550_000)).toBe('₦5,500')
    expect(wholeNaira(1_234_567_89)).toBe('₦1,234,568')
    expect(wholeNaira(49)).toBe('₦0')
    expect(wholeNaira(-250_000)).toBe('−₦2,500')
  })
})
