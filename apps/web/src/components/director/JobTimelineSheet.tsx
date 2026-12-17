import { useEffect, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useQuery } from '@tanstack/react-query'
import { Check, ChevronDown, Clock, Cog, Hourglass, X } from 'lucide-react'
import { api } from '@/lib/api'
import { EASE_IN, EASE_OUT, sheetExitTransition, sheetTransition } from '@/lib/motion'
import { cn, formatNaira, formatServiceCategory, formatServiceType } from '@/lib/utils'
import { fmtDuration, isOpen, secondsSince, STAGE_TEXT, type Stage } from '@/lib/jobTimeline'

interface Step { key: string; label: string; state: 'done' | 'current' | 'upcoming'; at: string | null; seconds_in_step: number | null }
interface Timeline {
  stage: Stage; stage_label: string; stage_since: string | null; initiated_at: string; done_at: string | null; took_seconds: number | null; open_seconds: number | null
  steps: Step[]; events: { type: string; label: string; at: string; actor: string | null }[]
  job: { id: string; service_category: string; service_type: string; price_kobo: number; customer_name: string | null; worker_name: string | null; worker_type: string | null
    commission_kobo: number; dispute_id: string | null; note: string | null }
}

const LOOK: Record<Stage, { band: string; chip: string; dot: string; ring: string }> = {
  pending:           { band: 'from-slate-700 to-slate-500',   chip: 'bg-white/15 text-white', dot: 'bg-slate-400',  ring: 'ring-slate-300' },
  processing:        { band: 'from-amber-600 to-amber-400',   chip: 'bg-white/20 text-white', dot: 'bg-amber-500',  ring: 'ring-amber-300' },
  awaiting_provider: { band: 'from-purple-800 to-purple-500', chip: 'bg-white/15 text-white', dot: 'bg-purple-500', ring: 'ring-purple-300' },
  completed:         { band: 'from-green-800 to-green-500',   chip: 'bg-white/20 text-white', dot: 'bg-green-500',  ring: 'ring-green-300' },
  failed:            { band: 'from-red-800 to-red-500',       chip: 'bg-white/20 text-white', dot: 'bg-red-500',    ring: 'ring-red-300' },
}

const when = (iso: string | null) => iso
  ? new Date(iso).toLocaleString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' })
  : ''

/** Ticks so "for 3 h 12 min" keeps counting while the sheet is open. */
function useNow(active: boolean, every = 15_000) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => { if (!active) return; const t = window.setInterval(() => setNow(Date.now()), every); return () => window.clearInterval(t) }, [active, every])
  return now
}

function StageIcon({ stage, calm }: { stage: Stage; calm: boolean }) {
  if (stage === 'completed') return (
    <svg width="34" height="34" viewBox="0 0 34 34" aria-hidden><motion.path d="M8 18l7 7 12-14" fill="none" stroke="#fff" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.6, delay: 0.25 }} /></svg>
  )
  if (stage === 'failed') return <motion.span initial={{ x: 0 }} animate={calm ? undefined : { x: [0, -5, 5, -3, 3, 0] }} transition={{ duration: 0.5, delay: 0.3 }}><X className="h-8 w-8 text-white" /></motion.span>
  if (stage === 'processing') return <motion.span animate={calm ? undefined : { rotate: 360 }} transition={{ duration: 6, repeat: Infinity, ease: 'linear' }} className="block"><Cog className="h-8 w-8 text-white" /></motion.span>
  if (stage === 'awaiting_provider') return <motion.span animate={calm ? undefined : { rotate: [0, 0, 180, 180, 360] }} transition={{ duration: 4, repeat: Infinity, times: [0, 0.4, 0.5, 0.9, 1], ease: 'easeInOut' }} className="block"><Hourglass className="h-8 w-8 text-white" /></motion.span>
  return <Clock className="h-8 w-8 text-white" />
}

export function JobTimelineSheet({ jobId, onClose }: { jobId: string | null; onClose: () => void }) {
  const calm = !!useReducedMotion()
  const [showEvents, setShowEvents] = useState(false)
  const { data, isLoading, isError } = useQuery<Timeline>({
    queryKey: ['job-timeline', jobId], enabled: !!jobId, refetchInterval: 15_000,
    queryFn: async () => (await api.get(`/worker/jobs/${jobId}/timeline`)).data,
  })
  const open = !!data && isOpen(data.stage)
  const now = useNow(open && !!jobId)

  useEffect(() => { setShowEvents(false) }, [jobId])
  useEffect(() => {
    if (!jobId) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    window.addEventListener('keydown', onKey)
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = prev }
  }, [jobId, onClose])

  const look = data ? LOOK[data.stage] : LOOK.pending
  const openFor = data && open ? secondsSince(data.initiated_at, now) : null
  const inStage = data && open ? secondsSince(data.stage_since, now) : null

  return (
    <AnimatePresence>
      {jobId && (
        <>
          <motion.div key="dim" className="fixed inset-0 z-[80] bg-black/50" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }} onClick={onClose} aria-hidden />
          <motion.section key="sheet" role="dialog" aria-modal="true" aria-label="Job progress"
            className="fixed inset-x-0 bottom-0 z-[81] mx-auto flex max-h-[92dvh] w-full max-w-lg flex-col overflow-hidden rounded-t-[28px] bg-white shadow-2xl dark:bg-night-800"
            initial={{ y: '100%' }} animate={{ y: 0, transition: sheetTransition }} exit={{ y: '100%', transition: sheetExitTransition }}>
            {/* header: colour and motion tell the stage before a word is read */}
            <div className={cn('relative overflow-hidden bg-gradient-to-br px-5 pb-5 pt-5 text-white', look.band)}>
              {data && data.stage === 'awaiting_provider' && !calm && [0, 1].map((i) => (
                <motion.span key={i} aria-hidden className="pointer-events-none absolute right-6 top-6 h-14 w-14 rounded-full border-2 border-white/40"
                  animate={{ scale: [1, 2.4], opacity: [0.5, 0] }} transition={{ duration: 2.4, repeat: Infinity, delay: i * 1.2, ease: 'easeOut' }} />
              ))}
              <button onClick={onClose} aria-label="Close" className="absolute right-3 top-3 z-10 flex h-9 w-9 items-center justify-center rounded-full bg-black/15 active:scale-90"><X className="h-4 w-4" /></button>
              {isLoading && <div className="h-24 animate-pulse rounded-2xl bg-white/15" />}
              {isError && <p className="py-6 text-sm font-bold">Could not load this job.</p>}
              {data && (
                <>
                  <div className="flex items-center gap-4">
                    <motion.div initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ duration: 0.4, ease: EASE_OUT }}
                      className="flex h-16 w-16 flex-shrink-0 items-center justify-center rounded-2xl bg-white/15"><StageIcon stage={data.stage} calm={calm} /></motion.div>
                    <div className="min-w-0">
                      <p className="text-[11px] font-bold uppercase tracking-widest text-white/75">{formatServiceCategory(data.job.service_category)}</p>
                      <h2 className="text-lg font-extrabold leading-tight">{STAGE_TEXT[data.stage]}</h2>
                      <p className="mt-0.5 text-xs text-white/85">Initiated {when(data.initiated_at)}</p>
                    </div>
                  </div>
                  {/* the live number: how long it has been going, or how long it took */}
                  <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35, delay: 0.15, ease: EASE_OUT }}
                    className={cn('mt-4 rounded-2xl px-4 py-3', look.chip)}>
                    {open ? (
                      <>
                        <p className="flex items-center gap-2 text-sm font-extrabold">
                          <span className="relative flex h-2.5 w-2.5"><motion.span className="absolute inline-flex h-full w-full rounded-full bg-white" animate={calm ? undefined : { scale: [1, 2.2], opacity: [0.7, 0] }} transition={{ duration: 1.5, repeat: Infinity }} /><span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-white" /></span>
                          {STAGE_TEXT[data.stage]} for {fmtDuration(inStage)}
                        </p>
                        <p className="mt-0.5 text-xs text-white/85">Open for {fmtDuration(openFor)} in total. Not completed yet.</p>
                      </>
                    ) : (
                      <>
                        <p className="text-sm font-extrabold">{data.stage === 'completed' ? 'Completed in' : 'Closed after'} {fmtDuration(data.took_seconds)}</p>
                        <p className="mt-0.5 text-xs text-white/85">Finished {when(data.done_at)}</p>
                      </>
                    )}
                  </motion.div>
                </>
              )}
            </div>

            {data && (
              <div className="flex-1 overflow-y-auto overscroll-contain px-5 pb-6 pt-5">
                {/* the steps: where it has been and where it is */}
                <ol className="relative">
                  {data.steps.map((st, i) => {
                    const last = i === data.steps.length - 1
                    const live = st.state === 'current' ? fmtDuration(inStage) : fmtDuration(st.seconds_in_step)
                    return (
                      <motion.li key={st.key} className="relative flex gap-3 pb-6 last:pb-0" initial={{ opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.3, delay: 0.2 + i * 0.09, ease: EASE_OUT }}>
                        {!last && <motion.span aria-hidden className={cn('absolute left-[13px] top-7 -bottom-0 w-0.5 origin-top', st.state === 'done' ? look.dot : 'bg-green-100 dark:bg-night-600')} initial={{ scaleY: 0 }} animate={{ scaleY: 1 }} transition={{ duration: 0.4, delay: 0.3 + i * 0.09, ease: EASE_OUT }} />}
                        <span className={cn('relative z-10 mt-0.5 flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-full text-white',
                          st.state === 'upcoming' ? 'border-2 border-dashed border-green-200 bg-white dark:border-night-500 dark:bg-night-800' : cn(look.dot, st.state === 'current' && cn('ring-4', look.ring)))}>
                          {st.state === 'done' && <Check className="h-4 w-4" />}
                          {st.state === 'current' && !calm && <motion.span aria-hidden className={cn('absolute inset-0 rounded-full', look.dot)} animate={{ scale: [1, 1.7], opacity: [0.5, 0] }} transition={{ duration: 1.6, repeat: Infinity }} />}
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className={cn('text-sm font-bold leading-snug', st.state === 'upcoming' ? 'text-green-400 dark:text-night-400' : 'text-green-950 dark:text-white')}>{st.label}</p>
                          {st.at && <p className="text-xs text-green-600 dark:text-night-300">{when(st.at)}</p>}
                          {live && st.state !== 'upcoming' && !last && (
                            <span className="mt-1 inline-block rounded-full bg-green-50 px-2 py-0.5 text-[10px] font-bold text-green-700 dark:bg-night-700 dark:text-night-100">
                              {st.state === 'current' ? `${live} so far` : `took ${live}`}
                            </span>
                          )}
                        </div>
                      </motion.li>
                    )
                  })}
                </ol>

                {data.job.note && data.stage === 'awaiting_provider' && (
                  <p className="mt-5 rounded-2xl bg-purple-50 p-3 text-xs text-purple-900 dark:bg-purple-950/30 dark:text-purple-200"><b>Waiting for:</b> {data.job.note}</p>
                )}

                <dl className="mt-6 grid grid-cols-2 gap-x-4 gap-y-3 rounded-2xl border border-green-100 p-4 text-xs dark:border-night-600">
                  <div><dt className="text-green-600 dark:text-night-300">Service</dt><dd className="font-bold text-green-950 dark:text-white">{formatServiceType(data.job.service_type || data.job.service_category)}</dd></div>
                  <div><dt className="text-green-600 dark:text-night-300">Customer</dt><dd className="font-bold text-green-950 dark:text-white">{data.job.customer_name ?? 'Unknown'}</dd></div>
                  <div><dt className="text-green-600 dark:text-night-300">Handled by</dt>
                    <dd className="font-bold text-green-950 dark:text-white">{data.job.worker_name ?? 'Not picked up yet'}
                      {data.job.worker_type && <span className={cn('ml-1.5 rounded-full px-1.5 py-px text-[9px] font-black uppercase', data.job.worker_type === 'company' ? 'bg-blue-100 text-blue-700' : 'bg-amber-100 text-amber-800')}>{data.job.worker_type}</span>}</dd></div>
                  <div><dt className="text-green-600 dark:text-night-300">Charged the customer</dt><dd className="font-mono font-bold text-green-950 dark:text-white">{formatNaira(data.job.price_kobo)}</dd></div>
                  {data.job.worker_type === 'affiliated' && <div className="col-span-2"><dt className="text-green-600 dark:text-night-300">Worker commission (the worker pays the provider from their own money)</dt><dd className="font-mono font-bold text-green-950 dark:text-white">{open ? 'Paid when the job is completed' : formatNaira(data.job.commission_kobo)}</dd></div>}
                </dl>

                {data.events.length > 0 && (
                  <div className="mt-4">
                    <button onClick={() => setShowEvents((v) => !v)} className="flex w-full items-center justify-between rounded-xl bg-green-50 px-3 py-2 text-xs font-bold text-green-800 dark:bg-night-700 dark:text-night-100" aria-expanded={showEvents}>
                      Activity log ({data.events.length})<ChevronDown className={cn('h-4 w-4 transition-transform', showEvents && 'rotate-180')} />
                    </button>
                    <AnimatePresence initial={false}>
                      {showEvents && (
                        <motion.ul initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0, transition: { duration: 0.2, ease: EASE_IN } }} transition={{ duration: 0.25, ease: EASE_OUT }} className="mt-2 space-y-1.5 overflow-hidden px-1">
                          {data.events.map((e, i) => <li key={i} className="text-[11px] text-green-700 dark:text-night-200"><b>{e.label}</b>{e.actor ? ` · ${e.actor}` : ''}<span className="block text-green-500 dark:text-night-400">{when(e.at)}</span></li>)}
                        </motion.ul>
                      )}
                    </AnimatePresence>
                  </div>
                )}
              </div>
            )}
          </motion.section>
        </>
      )}
    </AnimatePresence>
  )
}
