/**
 * Preload primary bottom-nav routes per role immediately after authentication.
 * Dynamic imports fire in the background (un-awaited, non-blocking) so that
 * subsequent tab taps hit pre-cached chunks, eliminating Suspense fallbacks.
 */
/** A preload that fails (no data) is harmless: the page is fetched again, with retry, when it is actually opened. */
const noop = () => undefined
const preloadedRoles = new Set<string>()

export function preloadRoleRoutes(role: string) {
  if (!role || preloadedRoles.has(role)) return
  preloadedRoles.add(role)

  switch (role) {
    case 'customer':
      import('@/pages/customer/DashboardPage').catch(noop)
      import('@/pages/customer/CardsPage').catch(noop)
      import('@/pages/customer/WalletPage').catch(noop)
      import('@/pages/customer/ServicesPage').catch(noop)
      import('@/pages/customer/ProfilePage').catch(noop)
      break
    case 'officer':
      import('@/pages/officer/DashboardPage').catch(noop)
      import('@/pages/officer/CustomersPage').catch(noop)
      import('@/pages/officer/WalletPage').catch(noop)
      import('@/pages/officer/NotificationsPage').catch(noop)
      import('@/pages/officer/ProfilePage').catch(noop)
      break
    case 'director':
    case 'admin':
      import('@/pages/director/DashboardPage').catch(noop)
      import('@/pages/director/WithdrawalsPage').catch(noop)
      import('@/pages/director/StaffPage').catch(noop)
      import('@/pages/director/NotificationsPage').catch(noop)
      import('@/pages/director/MorePage').catch(noop)
      break
    case 'service_worker':
      import('@/pages/worker/WorkerDashboardPage').catch(noop)
      import('@/pages/worker/WorkerMyJobsPage').catch(noop)
      import('@/pages/worker/WorkerEarningsPage').catch(noop)
      import('@/pages/worker/WorkerDisputesPage').catch(noop)
      import('@/pages/worker/WorkerProfilePage').catch(noop)
      break
  }
}

/**
 * Hover / touch prefetch for a specific nav target. Cheap and idempotent
 * (dynamic import() is cached by the module system after the first call).
 */
const routeLoaders: Record<string, () => Promise<unknown>> = {
  '/customer/dashboard': () => import('@/pages/customer/DashboardPage'),
  '/customer/cards': () => import('@/pages/customer/CardsPage'),
  '/customer/wallet': () => import('@/pages/customer/WalletPage'),
  '/customer/services': () => import('@/pages/customer/ServicesPage'),
  '/customer/profile': () => import('@/pages/customer/ProfilePage'),
  '/customer/transactions': () => import('@/pages/customer/TransactionsPage'),
  '/customer/notifications': () => import('@/pages/customer/NotificationsPage'),
  '/customer/withdraw': () => import('@/pages/customer/WithdrawalPage'),
  '/officer/dashboard': () => import('@/pages/officer/DashboardPage'),
  '/officer/customers': () => import('@/pages/officer/CustomersPage'),
  '/officer/wallet': () => import('@/pages/officer/WalletPage'),
  '/officer/notifications': () => import('@/pages/officer/NotificationsPage'),
  '/officer/profile': () => import('@/pages/officer/ProfilePage'),
  '/director/dashboard': () => import('@/pages/director/DashboardPage'),
  '/director/withdrawals': () => import('@/pages/director/WithdrawalsPage'),
  '/director/staff': () => import('@/pages/director/StaffPage'),
  '/director/notifications': () => import('@/pages/director/NotificationsPage'),
  '/director/more': () => import('@/pages/director/MorePage'),
  '/worker/dashboard': () => import('@/pages/worker/WorkerDashboardPage'),
  '/worker/my-jobs': () => import('@/pages/worker/WorkerMyJobsPage'),
  '/worker/earnings': () => import('@/pages/worker/WorkerEarningsPage'),
  '/worker/disputes': () => import('@/pages/worker/WorkerDisputesPage'),
  '/worker/profile': () => import('@/pages/worker/WorkerProfilePage'),
}

const prefetched = new Set<string>()

export function prefetchRoute(href: string): void {
  const load = routeLoaders[href]
  if (!load || prefetched.has(href)) return
  prefetched.add(href)
  load().catch(() => prefetched.delete(href))
}

/** Warm secondary (non-tab) pages once the browser is idle, skipping data-saver connections. */
export function prefetchWhenIdle(hrefs: string[]): void {
  if (typeof window === 'undefined') return
  const conn = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection
  if (conn?.saveData) return
  const run = () => hrefs.forEach(prefetchRoute)
  const ric = (window as Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number }).requestIdleCallback
  if (ric) ric(run, { timeout: 4000 })
  else window.setTimeout(run, 2500)
}
