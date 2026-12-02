import { useNavigate } from 'react-router-dom'
import { ChevronRight, HeartHandshake, Sparkles } from 'lucide-react'
import { formatNaira } from '@/lib/utils'
import { edgeStyle, type BannerEdge } from '@/components/dashboard/bannerEdge'
import { useCoopStatus } from './api'
import { SafeArt } from './art'

/** Whether the cooperative banner should show for this person: only for people the cooperative is open to. */
export function useCoopBannerShown(): boolean {
  const { data: s } = useCoopStatus()
  return !!s?.access
}

/** The cooperative banner. `compact` is the half-width tile used when it shares a row with Groups; `edge` says which side it is on. */
export function CoopBanner({ compact = false, edge }: { compact?: boolean; edge?: BannerEdge }) {
  const nav = useNavigate()
  const { data: s } = useCoopStatus()
  if (!s?.access) return null

  if (!s.is_member || !s.member) {
    return (
      <button
        onClick={() => nav('/coop')}
        style={edgeStyle(edge)}
        className={`relative w-full overflow-hidden bg-gradient-to-br from-amber-400 to-amber-500 text-left active:scale-[0.99] ${compact ? 'min-h-[148px] rounded-3xl p-3.5' : 'rounded-3xl p-4 shadow-card'}`}
      >
        <div className="absolute -right-6 -top-6 h-28 w-28 rounded-full bg-white/25" />
        <SafeArt className={`pointer-events-none absolute text-green-900 opacity-20 ${compact ? '-bottom-1 -right-3 h-24 w-28' : '-bottom-2 right-14 h-24 w-28'}`} />
        {compact ? (
          <div className="relative flex h-full flex-col">
            <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-green-900/90"><Sparkles className="h-5 w-5 text-amber-300" /></div>
            <p className="mt-2 text-[10px] font-extrabold uppercase tracking-widest text-green-900/70">New</p>
            <p className="text-[15px] font-extrabold leading-tight text-green-950">MonieKing Cooperative</p>
            <p className="mt-0.5 pr-8 text-[11px] font-semibold leading-snug text-green-900/80">Save, borrow, share the profit.</p>
            <span className="mt-2 inline-flex h-7 w-fit items-center rounded-full bg-green-900 pl-3 pr-1.5 text-[11px] font-extrabold text-white">Join<ChevronRight className="h-3.5 w-3.5" /></span>
          </div>
        ) : (
          <div className="relative flex items-center gap-3">
            <div className="flex h-12 w-12 flex-shrink-0 items-center justify-center rounded-2xl bg-green-900/90"><Sparkles className="h-6 w-6 text-amber-300" /></div>
            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-extrabold uppercase tracking-widest text-green-900/70">New</p>
              <p className="text-lg font-extrabold leading-tight text-green-950">Join the MonieKing Cooperative</p>
              <p className="text-xs font-semibold text-green-900/80">Save together, get loans backed by members, share the yearly profit.</p>
            </div>
            <span className="flex h-9 flex-shrink-0 items-center rounded-full bg-green-900 px-3 text-xs font-extrabold text-white">Join<ChevronRight className="h-4 w-4" /></span>
          </div>
        )}
      </button>
    )
  }

  const m = s.member
  const status = s.active_loan ? `Loan ${s.active_loan.loan_no} · ${s.active_loan.status.replace(/_/g, ' ')}` : (s.pending_invites ?? 0) > 0 ? `${s.pending_invites} guarantor request waiting` : 'Open your cooperative'
  return (
    <button
      onClick={() => nav('/coop')}
      style={edgeStyle(edge)}
      className={`relative w-full overflow-hidden border border-green-100 bg-white text-left active:scale-[0.99] dark:border-night-500 dark:bg-night-700 ${compact ? 'min-h-[148px] rounded-3xl p-3.5' : 'rounded-3xl p-4 shadow-card'}`}
    >
      <SafeArt className={`pointer-events-none absolute text-green-700 opacity-[0.14] dark:text-night-100 ${compact ? '-bottom-1 -right-3 h-24 w-28' : '-bottom-2 right-10 h-24 w-28'}`} />
      {compact ? (
        <div className="relative flex h-full flex-col">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-green-100 dark:bg-night-600"><HeartHandshake className="h-5 w-5 text-green-700 dark:text-night-100" /></div>
          <p className="mt-2 truncate text-[10px] font-bold uppercase tracking-widest text-green-500 dark:text-night-300">Cooperative · {m.card_no}</p>
          <p className="text-lg font-extrabold text-green-900 dark:text-white">{formatNaira(m.contribution_kobo)}</p>
          <p className="line-clamp-2 pr-8 text-[11px] leading-snug text-green-600 dark:text-night-200">{status}</p>
        </div>
      ) : (
        <div className="relative flex items-center gap-3">
          <div className="flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-2xl bg-green-100 dark:bg-night-600"><HeartHandshake className="h-5 w-5 text-green-700 dark:text-night-100" /></div>
          <div className="min-w-0 flex-1">
            <p className="text-[11px] font-bold uppercase tracking-widest text-green-500 dark:text-night-300">Cooperative · {m.card_no}</p>
            <p className="text-lg font-extrabold text-green-900 dark:text-white">{formatNaira(m.contribution_kobo)}</p>
            <p className="truncate text-xs text-green-600 dark:text-night-200">{status}</p>
          </div>
          <ChevronRight className="h-5 w-5 flex-shrink-0 text-green-300 dark:text-night-400" />
        </div>
      )}
    </button>
  )
}
