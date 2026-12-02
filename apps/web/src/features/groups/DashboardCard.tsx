import { useNavigate } from 'react-router-dom'
import { ChevronRight, UsersRound } from 'lucide-react'
import { edgeStyle, type BannerEdge } from '@/components/dashboard/bannerEdge'
import { useGroupsConfig } from './api'
import { PeopleArt } from './art'

/** Whether the Groups banner should show: switched on by management AND this person is allowed to see it (pilot testers while in pilot, everyone once live). */
export function useGroupsBannerShown(): boolean {
  const { data: cfg } = useGroupsConfig()
  return !!cfg?.enabled && cfg.access !== false
}

/** The MonieKing Groups banner. `compact` is the half-width tile used when it shares a row with the Cooperative; `edge` says which side it is on. */
export function GroupsBanner({ compact = false, edge }: { compact?: boolean; edge?: BannerEdge }) {
  const nav = useNavigate()
  const { data: cfg } = useGroupsConfig()
  if (!cfg?.enabled || cfg.access === false) return null
  return (
    <button
      onClick={() => nav('/groups')}
      style={edgeStyle(edge)}
      className={`relative w-full overflow-hidden bg-gradient-to-br from-green-700 to-green-900 text-left active:scale-[0.99] ${compact ? 'min-h-[148px] rounded-3xl p-3.5' : 'rounded-3xl p-4 shadow-card'}`}
    >
      <div className="absolute -left-6 -top-8 h-28 w-28 rounded-full bg-white/10" />
      <PeopleArt className={`pointer-events-none absolute text-white opacity-[0.16] ${compact ? '-bottom-1 -right-2 h-24 w-32' : '-bottom-2 right-12 h-24 w-32'}`} />
      {compact ? (
        <div className="relative flex h-full flex-col">
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-white/15"><UsersRound className="h-5 w-5 text-amber-300" /></div>
          <p className="mt-2 text-[10px] font-extrabold uppercase tracking-widest text-amber-300">{cfg.pilot_only ? 'Pilot' : 'New'}</p>
          <p className="text-[15px] font-extrabold leading-tight text-white">MonieKing Groups</p>
          <p className="mt-0.5 pr-6 text-[11px] font-semibold leading-snug text-green-100">Save with family or your association.</p>
          <span className="mt-2 inline-flex h-7 w-fit items-center rounded-full bg-amber-400 pl-3 pr-1.5 text-[11px] font-extrabold text-green-950">Open<ChevronRight className="h-3.5 w-3.5" /></span>
        </div>
      ) : (
        <div className="relative flex items-center gap-3">
          <div className="flex h-12 w-12 flex-shrink-0 items-center justify-center rounded-2xl bg-white/15"><UsersRound className="h-6 w-6 text-amber-300" /></div>
          <div className="min-w-0 flex-1">
            <p className="text-[11px] font-extrabold uppercase tracking-widest text-amber-300">{cfg.pilot_only ? 'Pilot' : 'New'}</p>
            <p className="text-lg font-extrabold leading-tight text-white">MonieKing Groups</p>
            <p className="text-xs font-semibold text-green-100">Save together with your family or association, with every naira on record.</p>
          </div>
          <span className="flex h-9 flex-shrink-0 items-center rounded-full bg-amber-400 px-3 text-xs font-extrabold text-green-950">Open<ChevronRight className="h-4 w-4" /></span>
        </div>
      )}
    </button>
  )
}
