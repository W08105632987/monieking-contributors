import { api } from '@/lib/api'
import { useAuthStore } from '@/store/auth.store'
import { getSessionEndedAt } from '@/lib/sessionLifecycle'
import type { AuthUser } from '@/types'

/**
 * Asks the server who this person is and which set-up steps they have finished, and updates the app with the answer.
 * Used by the set-up banner so it can never stay out of step with the server (for example a PIN that was already
 * saved from another tab or device). Returns the fresh profile, or null if it could not be fetched.
 *
 * Writes straight to the store instead of calling setUser(): setUser counts as "the person did something" and
 * resets the idle-logout clock, which a background re-sync must not do.
 */
export async function refreshProfile(): Promise<AuthUser | null> {
  const startedAt = Date.now()
  try {
    const { data } = await api.get<AuthUser>('/users/me')
    // The session ended while this was in flight (idle logout): its answer is about a session that is gone.
    if (getSessionEndedAt() >= startedAt) return null
    if (!useAuthStore.getState().isAuthenticated) return null
    const role = typeof data.role === 'object' ? (data.role as any).value ?? 'customer' : data.role
    const next = { ...data, role } as AuthUser
    useAuthStore.setState({ user: next })
    return next
  } catch {
    return null
  }
}
