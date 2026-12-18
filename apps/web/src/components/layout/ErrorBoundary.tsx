import { Component, type ReactNode } from 'react'
import { RefreshCw, WifiOff } from 'lucide-react'
import { isChunkError, reloadOnce } from '@/lib/lazyWithRetry'

interface Props {
  children: ReactNode
}

interface State {
  hasError: boolean
  /** The crash was a page failing to download (no data / a new release), not a bug: we reconnect by ourselves. */
  network: boolean
}

/**
 * Catches any uncaught render-time error below it and shows a recovery screen instead of a blank page.
 *
 * Two kinds of crash look the same to React but are very different to a person:
 *  - a page file that could not be downloaded (data was off, the connection came back late): not a bug. We show a calm
 *    "Reconnecting" screen and reload by ourselves the moment the connection is back, so nothing ever needs tapping.
 *  - a real bug in our code: the "Something went wrong" screen, with a way back.
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, network: false }

  static getDerivedStateFromError(error: unknown): State {
    return { hasError: true, network: isChunkError(error) }
  }

  componentDidCatch(error: unknown, info: unknown) {
    // eslint-disable-next-line no-console
    console.error('Uncaught render error:', error, info)
  }

  componentDidUpdate(_prev: Props, prevState: State) {
    if (this.state.hasError && this.state.network && !prevState.hasError) this.startAutoRecover()
  }

  componentWillUnmount() { this.stopAutoRecover() }

  private stop: (() => void) | null = null

  private startAutoRecover() {
    const recover = () => { if (navigator.onLine) this.reloadHere() }
    window.addEventListener('online', recover)
    document.addEventListener('visibilitychange', recover)
    // Already online (the failure was a stale release or a brief drop): try straight away.
    const t = window.setTimeout(recover, 600)
    this.stop = () => { window.removeEventListener('online', recover); document.removeEventListener('visibilitychange', recover); window.clearTimeout(t) }
  }

  private stopAutoRecover() { this.stop?.(); this.stop = null }

  /** Reload where the person is, not back at the start. */
  private reloadHere = () => {
    if (!reloadOnce()) this.setState({ hasError: true, network: false })   // a reload just happened and it still fails: show the normal screen
  }

  handleRetry = () => {
    // A page that failed to download is remembered as failed by React, so "try again" must fetch it again: reload.
    if (this.state.network) { window.location.reload(); return }
    this.setState({ hasError: false, network: false })
  }

  handleReload = () => {
    this.stopAutoRecover()
    this.setState({ hasError: false, network: false })
    window.location.href = '/'
  }

  render() {
    if (!this.state.hasError) return this.props.children

    if (this.state.network) {
      return (
        <div role="status" aria-live="polite" className="min-h-dvh bg-green-50 flex flex-col items-center justify-center px-6 text-center">
          <div className="w-16 h-16 rounded-full bg-white shadow-card flex items-center justify-center mb-4">
            <WifiOff className="w-7 h-7 text-green-700" />
          </div>
          <h1 className="text-green-900 font-extrabold text-xl mb-2">Reconnecting…</h1>
          <p className="text-green-600 text-sm leading-relaxed max-w-xs mb-6">
            Your connection dropped for a moment. We'll pick up right where you left off as soon as it's back. Your money and account are safe.
          </p>
          <button
            onClick={this.handleRetry}
            className="flex items-center gap-2 bg-green-900 text-white font-bold text-sm rounded-full px-6 py-3 active:scale-95 transition-transform"
          >
            <RefreshCw className="w-4 h-4" />
            Try now
          </button>
        </div>
      )
    }

    return (
      <div className="min-h-dvh bg-green-50 flex flex-col items-center justify-center px-6 text-center">
        <div className="w-16 h-16 rounded-full bg-amber-50 flex items-center justify-center mb-4">
          <span className="text-3xl">😕</span>
        </div>
        <h1 className="text-green-900 font-extrabold text-xl mb-2">Something went wrong</h1>
        <p className="text-green-500 text-sm leading-relaxed max-w-xs mb-6">
          That wasn't supposed to happen. Your account and your money are unaffected — let's get you back to somewhere safe.
        </p>
        <button
          onClick={this.handleReload}
          className="flex items-center gap-2 bg-green-900 text-white font-bold text-sm rounded-full px-6 py-3 active:scale-95 transition-all"
        >
          <RefreshCw className="w-4 h-4" />
          Reload MonieKing
        </button>
        <button
          onClick={this.handleRetry}
          className="mt-3 text-green-700 font-semibold text-sm underline underline-offset-2"
        >
          Try again
        </button>
      </div>
    )
  }
}
