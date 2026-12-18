import { createSyncStoragePersister } from '@tanstack/query-sync-storage-persister'
import type { Persister } from '@tanstack/react-query-persist-client'
import type { Query } from '@tanstack/react-query'

/**
 * Keeps the last good screen data on the phone so the app opens with what it already knew, instead of blanking out, when the
 * connection is off or weak. It refreshes by itself the moment the connection is back.
 *
 * Safety: only the signed-in person's own screens are kept (never anything about identity checks, PINs, codes or staff tools),
 * for at most a day, and it is wiped on sign-out. A different person signing in on the same phone never sees it.
 */
const KEY = 'mk-query-cache'
export const MAX_AGE_MS = 1000 * 60 * 60 * 24
const NEVER_KEEP = /kyc|pin|otp|password|secret|token|webauthn|biometric|director|admin|statement|export|receipt/i
const MAX_ENTRY_CHARS = 300_000

const hasStorage = () => { try { return typeof window !== 'undefined' && !!window.localStorage } catch { return false } }

export function clearPersistedCache() {
  if (!hasStorage()) return
  try { window.localStorage.removeItem(KEY) } catch { /* storage blocked */ }
}

const signedIn = (): boolean => {
  try {
    const raw = window.localStorage.getItem('monieking-auth')
    return !!(raw && JSON.parse(raw)?.state?.user)
  } catch { return false }
}

function buildPersister(): Persister | undefined {
  if (!hasStorage()) return undefined
  const base = createSyncStoragePersister({ storage: window.localStorage, key: KEY, throttleTime: 2000 })
  return {
    ...base,
    // Nobody signed in on this phone: nothing may be restored, and anything left behind is removed.
    restoreClient: async () => {
      if (!signedIn()) { clearPersistedCache(); return undefined }
      return base.restoreClient()
    },
  }
}

export const persister = buildPersister()

export const shouldKeep = (q: Query): boolean => {
  if (q.state.status !== 'success') return false
  if (NEVER_KEEP.test(JSON.stringify(q.queryKey))) return false
  try { return JSON.stringify(q.state.data ?? null).length <= MAX_ENTRY_CHARS } catch { return false }
}
