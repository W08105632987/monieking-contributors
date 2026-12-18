import { QueryClient } from '@tanstack/react-query'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60 * 5,
      // Kept in memory as long as the saved copy lives, so what was restored after a restart is not thrown away.
      gcTime: 1000 * 60 * 60 * 24,
      retry: 1,
    },
    // A payment or a form submit must not silently wait for a connection and then fire minutes later:
    // run it now, and if there is no internet it fails at once with "No internet connection. Check it and try again."
    mutations: { networkMode: 'always' },
  },
})
