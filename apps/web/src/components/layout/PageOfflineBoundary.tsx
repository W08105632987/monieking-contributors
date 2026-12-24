import { Component, type ReactNode } from 'react'
import { WifiOff } from 'lucide-react'
import { isChunkError } from '@/lib/lazyWithRetry'

interface State { failed: boolean; attempt: number }

/**
 * Wraps the page area only (the top bar and bottom navigation stay). When a page that was never opened cannot be downloaded because
 * there is no connection, it says so right away instead of hanging, keeps everything else usable, and opens the page by itself
 * the moment the connection is back. Any other kind of error is passed up to the app-wide boundary.
 */
export class PageOfflineBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { failed: false, attempt: 0 }

  static getDerivedStateFromError(error: unknown): Partial<State> {
    if (!isChunkError(error)) throw error
    return { failed: true }
  }

  private onOnline = () => this.retry()
  componentDidMount() { window.addEventListener('online', this.onOnline) }
  componentWillUnmount() { window.removeEventListener('online', this.onOnline) }
  retry = () => this.setState((s) => ({ failed: false, attempt: s.attempt + 1 }))

  render() {
    if (!this.state.failed) return <div key={this.state.attempt} className="contents">{this.props.children}</div>
    return (
      <div role="status" className="mx-auto flex min-h-[60dvh] max-w-sm flex-col items-center justify-center px-6 text-center">
        <div className="mb-4 flex h-16 w-16 items-center justify-center rounded-full bg-green-100 dark:bg-night-600"><WifiOff className="h-7 w-7 text-green-700 dark:text-night-100" /></div>
        <h2 className="text-lg font-extrabold text-green-900 dark:text-white">This page needs internet</h2>
        <p className="mt-1 text-sm leading-relaxed text-green-600 dark:text-night-200">You haven't opened it on this phone yet, so it isn't saved. The pages you've already used still work. We'll open this one the moment you're back online.</p>
        <div className="mt-5 flex gap-2">
          <button onClick={() => window.history.back()} className="rounded-full bg-green-900 px-5 py-2.5 text-sm font-bold text-white active:scale-95 transition-transform dark:bg-copper-400 dark:text-green-950">Go back</button>
          <button onClick={this.retry} className="rounded-full border border-green-300 px-5 py-2.5 text-sm font-bold text-green-900 active:scale-95 transition-transform dark:border-night-400 dark:text-white">Try now</button>
        </div>
      </div>
    )
  }
}
