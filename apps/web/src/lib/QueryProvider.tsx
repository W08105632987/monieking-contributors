import type { ReactNode } from 'react'
import { QueryClientProvider } from '@tanstack/react-query'
import { PersistQueryClientProvider } from '@tanstack/react-query-persist-client'
import { queryClient } from '@/lib/queryClient'
import { persister, shouldKeep, MAX_AGE_MS } from '@/lib/queryPersist'

/** The app's data layer. Saves the signed-in person's last good screens on the phone so the app opens with something instead of a blank page. */
export function QueryProvider({ children }: { children: ReactNode }) {
  if (!persister) return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  return (
    <PersistQueryClientProvider
      client={queryClient}
      persistOptions={{ persister, maxAge: MAX_AGE_MS, buster: String(import.meta.env.VITE_APP_VERSION ?? 'v1'), dehydrateOptions: { shouldDehydrateQuery: shouldKeep } }}
    >
      {children}
    </PersistQueryClientProvider>
  )
}
