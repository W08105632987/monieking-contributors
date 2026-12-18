import { lazy, type ComponentType, type LazyExoticComponent } from 'react'

/**
 * `React.lazy` that survives a bad connection.
 *
 * Why: every page is its own downloaded file. If the phone has no data (or it comes back a moment late) when you open a page,
 * the download fails. React remembers that failure for good, so the app threw "Something went wrong" and "Try again" could never
 * work: only a full reload did. Here the download waits for the connection, retries a few times, and if the files on the
 * server changed meanwhile (a new release) it reloads once to pick up the new ones.
 */
const RELOAD_FLAG = 'mk:chunk-reload-at'
const RELOAD_COOLDOWN_MS = 30_000

export function isChunkError(e: unknown): boolean {
  const msg = String((e as { message?: string })?.message ?? e ?? '')
  return /Loading chunk|Loading CSS chunk|Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|ChunkLoadError|Unable to preload CSS/i.test(msg)
}

const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))

function waitForOnline(maxMs: number): Promise<void> {
  if (typeof navigator === 'undefined' || navigator.onLine) return Promise.resolve()
  return new Promise((resolve) => {
    const done = () => { window.removeEventListener('online', done); clearTimeout(t); resolve() }
    const t = setTimeout(done, maxMs)
    window.addEventListener('online', done, { once: true })
  })
}

/** Reload at most once per cooldown, so a real outage can never become a reload loop. */
export function reloadOnce(): boolean {
  try {
    const last = Number(sessionStorage.getItem(RELOAD_FLAG) || 0)
    if (Date.now() - last < RELOAD_COOLDOWN_MS) return false
    sessionStorage.setItem(RELOAD_FLAG, String(Date.now()))
  } catch { /* storage blocked: still allow one reload */ }
  window.location.reload()
  return true
}

export async function loadWithRetry<T>(factory: () => Promise<T>, attempts = 4): Promise<T> {
  let last: unknown
  for (let i = 0; i < attempts; i++) {
    try {
      await waitForOnline(25_000)
      return await factory()
    } catch (e) {
      last = e
      if (!isChunkError(e)) throw e
      await wait(350 * (i + 1) * (i + 1))
    }
  }
  // Still failing while online: most likely a new release replaced the files. Fetch the fresh app once.
  if (typeof navigator !== 'undefined' && navigator.onLine && reloadOnce()) return new Promise<T>(() => { /* page is reloading */ })
  throw last
}

export function lazyWithRetry<T extends ComponentType<any>>(factory: () => Promise<{ default: T }>): LazyExoticComponent<T> {
  return lazy(() => loadWithRetry(factory))
}
