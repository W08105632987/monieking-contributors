/**
 * Keeps the app usable while the phone keyboard is open.
 *
 * THE PROBLEM: on most phones the keyboard covers the bottom of the screen but the page does not know. Bottom sheets stay
 * where they were (hidden behind the keys) and the person has to scroll the sheet up by hand to reach the field.
 *
 * WHAT THIS DOES (one place, every sheet and page benefits):
 *  1. Measures how much the keyboard covers (`--kb-inset`) and the visible height (`--vvh`) on every change.
 *  2. While the keyboard is open the `kb-open` class is set; index.css lifts every full-screen overlay by that amount, so
 *     bottom sheets rise ABOVE the keyboard instead of hiding behind it.
 *  3. When a field is tapped it is scrolled into the middle of what is still visible, after the keyboard has finished
 *     sliding up (only if it is not already comfortably visible).
 *  4. `kb-open` also covers phones that shrink the page for the keyboard (Android), so the bottom navigation, which would
 *     otherwise sit right on top of the keyboard and hide fields, slides out of the way while typing.
 * Chrome on Android also gets `interactive-widget=resizes-content` (index.html), where the browser shrinks the page itself;
 * the measured inset is then ~0 so nothing is adjusted twice.
 */

/** How many pixels the keyboard covers at the bottom of the screen. */
export function computeKeyboardInset(layoutHeight: number, visibleHeight: number, visibleTop: number): number {
  const covered = layoutHeight - visibleHeight - visibleTop
  return covered > 0 ? Math.round(covered) : 0
}

/** Below this many covered pixels it is browser chrome (address bar), not a keyboard. */
export const KEYBOARD_MIN_INSET = 80

const EDITABLE = 'input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=file]):not([type=button]):not([type=submit]), textarea, select, [contenteditable=true]'

/** Pure: is a field (even partly) outside the visible area, or too close to its edges? Then it needs scrolling into view. */
export function needsReveal(rect: { top: number; bottom: number }, view: { top: number; height: number }, margin = 28, bottomPad = 0): boolean {
  return rect.bottom > view.top + view.height - margin - bottomPad || rect.top < view.top + margin
}

/** Pixels the keyboard takes from the page, however the browser handles it: by covering it (iOS) or by shrinking the page (Android with resizes-content). */
export function keyboardHeight(baseline: number, visibleHeight: number, inset: number): number {
  return Math.max(inset, Math.round(baseline - visibleHeight), 0)
}

export function initKeyboardLayout(): void {
  if (typeof window === 'undefined') return
  const vv = window.visualViewport
  const root = document.documentElement
  let baseline = window.innerHeight   // the page's full height with no keyboard
  const typingNow = () => !!document.activeElement && (document.activeElement as HTMLElement).matches?.(EDITABLE)

  const update = () => {
    const typing = typingNow()
    if (!typing) baseline = Math.max(window.innerHeight, vv ? vv.height : 0)
    const inset = vv ? computeKeyboardInset(window.innerHeight, vv.height, vv.offsetTop) : 0
    const kb = typing ? keyboardHeight(baseline, vv ? vv.height : window.innerHeight, inset) : 0
    root.style.setProperty('--kb-inset', `${inset}px`)
    root.style.setProperty('--kb', `${kb}px`)
    root.style.setProperty('--vvh', `${vv ? Math.round(vv.height) : window.innerHeight}px`)
    // Only while a text field has focus: pinch-zoom or browser chrome must never leave the page stuck in 'keyboard' mode.
    // Counts the keyboard whether it covers the page or shrinks it, so the bottom bar can step out of the way in both cases.
    root.classList.toggle('kb-open', kb > KEYBOARD_MIN_INSET && typing)
  }
  update()

  let timer: number | undefined
  const reveal = (el: HTMLElement) => {
    const view = vv ? { top: vv.offsetTop, height: vv.height } : { top: 0, height: window.innerHeight }
    // Only when it is not already comfortably visible. 'auto' (instant) while the keyboard is still moving, so two animations never fight.
    // A Pay / Continue bar now sits on top of the keyboard, so the field must clear it too (about 96px).
    if (needsReveal(el.getBoundingClientRect(), view, 28, 96)) el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'auto' })
  }

  vv?.addEventListener('resize', () => {
    update()
    // The size changed (keyboard opening, closing, or a suggestion bar appearing): re-check the field once it settles.
    const el = document.activeElement as HTMLElement | null
    if (el && typingNow()) { window.clearTimeout(timer); timer = window.setTimeout(() => { if (document.activeElement === el) reveal(el) }, 100) }
  })
  vv?.addEventListener('scroll', update)
  window.addEventListener('orientationchange', () => { baseline = window.innerHeight; update() })
  document.addEventListener('focusout', () => window.setTimeout(update, 50))
  document.addEventListener('focusin', (e) => {
    const el = e.target as HTMLElement | null
    if (!el || !el.matches?.(EDITABLE)) return
    update()
    window.clearTimeout(timer)
    // wait for the keyboard to finish sliding up, then bring the field into the middle of the visible area
    timer = window.setTimeout(() => { update(); if (document.activeElement === el) reveal(el) }, 320)
  })
}
