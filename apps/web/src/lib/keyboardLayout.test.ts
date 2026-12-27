import { describe, it, expect } from 'vitest'
import { needsReveal, keyboardHeight, computeKeyboardInset, KEYBOARD_MIN_INSET } from './keyboardLayout'

describe('computeKeyboardInset', () => {
  it('is zero when nothing covers the screen', () => {
    expect(computeKeyboardInset(800, 800, 0)).toBe(0)
  })
  it('is the height of the keyboard when it covers the bottom (iPhone style)', () => {
    expect(computeKeyboardInset(800, 480, 0)).toBe(320)
  })
  it('accounts for the page being scrolled up inside the visible area', () => {
    expect(computeKeyboardInset(800, 480, 40)).toBe(280)
  })
  it('never goes negative (pinch-zoom, rotation)', () => {
    expect(computeKeyboardInset(800, 900, 0)).toBe(0)
  })
  it('treats a small browser-bar change as not a keyboard', () => {
    expect(computeKeyboardInset(800, 740, 0)).toBeLessThan(KEYBOARD_MIN_INSET)
  })
})


describe('needsReveal', () => {
  const view = { top: 0, height: 400 }   // what is left of an 800px screen above the keyboard
  it('does nothing for a field that is comfortably visible', () => { expect(needsReveal({ top: 100, bottom: 160 }, view)).toBe(false) })
  it('scrolls for a field hidden behind the keyboard', () => { expect(needsReveal({ top: 500, bottom: 560 }, view)).toBe(true) })
  it('scrolls for a field touching the bottom edge', () => { expect(needsReveal({ top: 340, bottom: 395 }, view)).toBe(true) })
  it('scrolls for a field pushed above the top', () => { expect(needsReveal({ top: -20, bottom: 30 }, view)).toBe(true) })
  it('keeps a field clear of a bar docked on the keyboard', () => { expect(needsReveal({ top: 280, bottom: 340 }, view, 28, 96)).toBe(true); expect(needsReveal({ top: 280, bottom: 340 }, view)).toBe(false) })
  it('respects an offset visual viewport', () => { expect(needsReveal({ top: 120, bottom: 170 }, { top: 100, height: 300 })).toBe(true) })
})

describe('keyboardHeight', () => {
  it('counts a keyboard that covers the page (iOS)', () => { expect(keyboardHeight(800, 800, 300)).toBe(300) })
  it('counts a keyboard that shrinks the page (Android resizes-content)', () => { expect(keyboardHeight(800, 500, 0)).toBe(300) })
  it('is zero with no keyboard', () => { expect(keyboardHeight(800, 800, 0)).toBe(0) })
})
