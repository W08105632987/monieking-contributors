import { useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, FlaskConical } from 'lucide-react'
import { StepUpHost } from '../coop/auth'
import { CoopBrandBar, BigButton, Sheet } from '../coop/ui'
import { useGroupsConfig } from './api'

export { BigButton, Bar, Card, Empty, Field, MoneyInput, Pill, SectionTitle, Sheet, Skel, Stat, dShort, inputCls, toKobo } from '../coop/ui'

/** Test money is never mistaken for real money: every Groups screen says so while management has real money switched off. */
export function GroupsTestBanner() {
  return (
    <div className="mx-4 mb-3 flex items-start gap-2 rounded-xl border border-amber-300/70 bg-amber-50 px-3 py-2 text-[11px] leading-snug text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
      <FlaskConical className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
      <p><b>TEST MODE.</b> Groups made now use test money. No real wallet is touched.</p>
    </div>
  )
}

/** The page shell for MonieKing Groups: the app's usual top bar, the password prompt for money actions, a title, a test-money notice. */
export function GroupsPage({ title, subtitle, back, right, children }: { title: string; subtitle?: string; back?: string | boolean; right?: ReactNode; children: ReactNode }) {
  const navigate = useNavigate()
  const { data: cfg } = useGroupsConfig()
  return (
    <div className="min-h-dvh flex flex-col bg-green-50 dark:bg-night-800">
      <CoopBrandBar />
      <StepUpHost />
      <header className="flex items-center gap-3 px-4 pb-3 pt-1">
        {back && (
          <button onClick={() => (typeof back === 'string' ? navigate(back) : navigate(-1))} aria-label="Back"
            className="h-9 w-9 flex-shrink-0 rounded-full border border-green-100 bg-white flex items-center justify-center dark:border-night-500 dark:bg-night-700">
            <ArrowLeft className="h-4 w-4 text-green-700 dark:text-night-100" />
          </button>
        )}
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-lg font-extrabold text-green-900 dark:text-white">{title}</h1>
          {subtitle && <p className="truncate text-xs text-green-600 dark:text-night-200">{subtitle}</p>}
        </div>
        {right}
      </header>
      {cfg?.test_money_only && <GroupsTestBanner />}
      <div className="flex-1 overflow-y-auto px-4 pb-safe-nav">{children}</div>
    </div>
  )
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { key: T; label: string; badge?: number }[]; value: T; onChange: (k: T) => void }) {
  return (
    <div className="mb-3 flex gap-1 rounded-2xl bg-white p-1 shadow-card dark:bg-night-700">
      {tabs.map((t) => (
        <button key={t.key} onClick={() => onChange(t.key)}
          className={`relative flex-1 rounded-xl px-2 py-2 text-xs font-extrabold transition-colors ${value === t.key ? 'bg-green-700 text-white dark:bg-green-600' : 'text-green-700 dark:text-night-100'}`}>
          {t.label}
          {!!t.badge && <span className="absolute -right-0.5 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white">{t.badge}</span>}
        </button>
      ))}
    </div>
  )
}

/** Shows why an action failed, inside the open sheet, so it is never hidden behind it. */
export function ErrorNote({ error }: { error: unknown }) {
  if (!error || (error as Error)?.message === 'Cancelled') return null
  const e = error as any
  const msg = e?.response?.data?.detail?.message ?? e?.response?.data?.detail ?? e?.response?.data?.message ?? e?.message ?? 'Something went wrong'
  return <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs font-semibold text-red-800 dark:border-red-500/30 dark:bg-red-500/10 dark:text-red-200">{typeof msg === 'string' ? msg : 'Something went wrong. Please try again.'}</p>
}

/**
 * One consistent window for every decision: says what will happen, shows the result of a failed try inside the window,
 * and keeps the button honest ("Working…" while it runs, locked so a second tap cannot repeat it).
 */
export function ActionSheet({ open, onClose, title, intro, children, error, confirm, tone = 'green', busy, disabled, onConfirm, busyLabel = 'Working. Please wait…' }: {
  open: boolean; onClose: () => void; title: string; intro?: ReactNode; children?: ReactNode; error?: unknown; confirm: string
  tone?: 'green' | 'red' | 'amber'; busy?: boolean; disabled?: boolean; onConfirm: () => void; busyLabel?: string
}) {
  return (
    <Sheet open={open} onClose={() => !busy && onClose()} title={title}>
      <div className="space-y-3" onClick={(e) => e.stopPropagation()}>
        {intro && <div className="text-sm text-green-800 dark:text-night-100">{intro}</div>}
        {children}
        <ErrorNote error={error} />
        <BigButton tone={tone} disabled={disabled} loading={busy} onClick={onConfirm}>{busy ? busyLabel : confirm}</BigButton>
        <BigButton tone="ghost" disabled={busy} onClick={onClose}>Not now</BigButton>
      </div>
    </Sheet>
  )
}

/** Long lists stay short: the first few, then "Show more" adds a few at a time. */
export function useCap(total: number, step = 8) {
  const [n, setN] = useState(step)
  return { n, shown: Math.min(n, total), more: total > n, left: Math.max(0, total - n), showMore: () => setN((x) => x + step) }
}
export function MoreButton({ cap }: { cap: { more: boolean; left: number; showMore: () => void } }) {
  return cap.more ? <button onClick={cap.showMore} className="w-full rounded-xl border border-green-200 py-2 text-xs font-extrabold text-green-800 dark:border-night-400 dark:text-night-100">Show {Math.min(cap.left, 8)} more ({cap.left} left)</button> : null
}
