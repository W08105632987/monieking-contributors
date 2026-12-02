import { useCallback, useEffect, useState } from 'react'
import { AnimatePresence, motion, type PanInfo } from 'framer-motion'
import { ArrowRight, CheckCircle2, ClipboardCheck, ShieldCheck, UserPlus, UsersRound, Wallet, X, type LucideIcon } from 'lucide-react'

/**
 * The friendly walk-through for MonieKing Groups: swipeable screens, each with a picture that fades into the text.
 * Pictures live in public/groups/onboarding/ (see docs/seasonal-image-prompts.md, section "MonieKing Groups onboarding").
 * A missing picture simply falls back to a soft green panel with an icon, so the screens work before the art arrives.
 */
const DIR = '/groups/onboarding/'
const SEEN_KEY = 'mk-groups-intro-seen'

interface Slide { image: string; icon: LucideIcon; eyebrow: string; title: string; body: string }

function slidesFor(testMoney: boolean): Slide[] {
  return [
    { image: 'groups-1-welcome.webp', icon: UsersRound, eyebrow: 'Welcome', title: 'Save together, with every naira on record', body: 'MonieKing Groups is for your family, church, association or project. One shared pot, clear rules, and a record everyone can trust.' },
    { image: 'groups-2-start-or-join.webp', icon: UserPlus, eyebrow: 'Start or join', title: 'Start a group, or join one', body: 'An admin starts the group and invites people with a link. A few officers help run it. Got an invitation? Just open the link or paste it here.' },
    { image: 'groups-3-the-plan.webp', icon: ClipboardCheck, eyebrow: 'The plan', title: 'Agree the plan before you join', body: 'How much, how often, how many rounds and how many grace days are shown up front. You accept the terms once, and we keep a copy.' },
    { image: 'groups-4-pay-from-wallet.webp', icon: Wallet, eyebrow: 'Paying in', title: 'Pay from your MonieKing wallet', body: 'Pay your contribution in seconds. Every payment goes into the group record, and everyone can see who is up to date.' },
    { image: 'groups-5-nobody-alone.webp', icon: ShieldCheck, eyebrow: 'Safe withdrawals', title: 'Nobody moves the money alone', body: 'Taking money out needs several people to agree: officers first, then MonieKing checks it. Bigger amounts need more approvals, and the group sees it all.' },
    testMoney
      ? { image: 'groups-6-ready.webp', icon: CheckCircle2, eyebrow: 'Pilot', title: 'Try it safely first', body: 'Groups are in a pilot, so for now they use test money. Nothing real moves while you learn. We will tell you when real money goes live.' }
      : { image: 'groups-6-ready.webp', icon: CheckCircle2, eyebrow: 'Ready', title: "You're all set", body: 'Create your first group, or open an invitation. You can read this guide again any time from the Groups screen.' },
  ]
}

export function groupsIntroSeen(): boolean {
  try { return localStorage.getItem(SEEN_KEY) === '1' } catch { return false }
}
function markSeen() { try { localStorage.setItem(SEEN_KEY, '1') } catch { /* private mode: it will simply show again */ } }

const SWIPE = 55

export function GroupsOnboarding({ testMoney, onClose }: { testMoney: boolean; onClose: () => void }) {
  const slides = slidesFor(testMoney)
  const [[index, dir], setPage] = useState<[number, number]>([0, 0])
  const [broken, setBroken] = useState<Record<string, boolean>>({})
  const last = index === slides.length - 1

  useEffect(() => { slides.forEach((s) => { const im = new Image(); im.src = DIR + s.image }) }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const finish = useCallback(() => { markSeen(); onClose() }, [onClose])
  const go = useCallback((n: number) => setPage(([cur]) => { const next = Math.max(0, Math.min(slides.length - 1, n)); return next === cur ? [cur, 0] : [next, next > cur ? 1 : -1] }), [slides.length])
  const onDragEnd = (_: unknown, info: PanInfo) => { if (info.offset.x < -SWIPE) go(index + 1); else if (info.offset.x > SWIPE) go(index - 1) }

  const s = slides[index]
  const Icon = s.icon
  return (
    <div className="fixed inset-0 z-[80] flex flex-col bg-green-950 text-white" role="dialog" aria-modal="true" aria-label="How MonieKing Groups works">
      <div className="flex items-center justify-between px-5 pt-[max(1rem,env(safe-area-inset-top))]">
        <p className="text-[11px] font-extrabold uppercase tracking-[0.2em] text-amber-300">MonieKing Groups</p>
        <button onClick={finish} className="flex h-9 items-center gap-1 rounded-full bg-white/10 px-3 text-xs font-bold text-white/90" aria-label="Skip the guide">{last ? 'Close' : 'Skip'}<X className="h-3.5 w-3.5" /></button>
      </div>

      <AnimatePresence mode="wait" custom={dir} initial={false}>
        <motion.div
          key={index}
          custom={dir}
          initial={{ opacity: 0, x: dir * 40 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: dir * -40 }}
          transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
          drag="x" dragConstraints={{ left: 0, right: 0 }} dragElastic={0.18} onDragEnd={onDragEnd}
          className="relative flex min-h-0 flex-1 flex-col"
        >
          {/* the picture: it fades into the green below, so the words sit on the picture instead of under it */}
          <div className="relative mt-3 min-h-0 flex-1">
            {!broken[s.image] ? (
              <img src={DIR + s.image} alt="" draggable={false} onError={() => setBroken((b) => ({ ...b, [s.image]: true }))} className="absolute inset-0 h-full w-full select-none object-cover object-top" />
            ) : (
              <div className="absolute inset-0 flex items-center justify-center bg-gradient-to-b from-green-700/60 via-green-800/40 to-transparent"><Icon className="h-24 w-24 text-amber-300/70" strokeWidth={1.4} /></div>
            )}
            <div className="absolute inset-x-0 bottom-0 h-3/5 bg-gradient-to-t from-green-950 via-green-950/85 to-transparent" />
          </div>

          <div className="relative -mt-24 px-6 pb-4">
            <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-2xl bg-amber-400 text-green-950 shadow-lg"><Icon className="h-5 w-5" /></div>
            <p className="text-[11px] font-extrabold uppercase tracking-widest text-amber-300">{s.eyebrow}</p>
            <h2 className="mt-1 text-[26px] font-extrabold leading-tight">{s.title}</h2>
            <p className="mt-2 text-[15px] leading-relaxed text-green-100/90">{s.body}</p>
          </div>
        </motion.div>
      </AnimatePresence>

      <div className="flex items-center justify-between px-6 pb-[max(1.25rem,env(safe-area-inset-bottom))] pt-1">
        <div className="flex gap-1.5" aria-hidden="true">
          {slides.map((_, i) => <span key={i} className={`h-1.5 rounded-full transition-all duration-300 ${i === index ? 'w-6 bg-amber-400' : 'w-1.5 bg-white/30'}`} />)}
        </div>
        <button onClick={() => (last ? finish() : go(index + 1))} className="flex h-12 items-center gap-2 rounded-full bg-amber-400 px-6 text-sm font-extrabold text-green-950 active:scale-95 transition-transform">
          {last ? 'Get started' : 'Next'}<ArrowRight className="h-4 w-4" />
        </button>
      </div>
    </div>
  )
}
