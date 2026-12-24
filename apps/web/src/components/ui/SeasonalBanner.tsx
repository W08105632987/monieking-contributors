import { useState } from 'react'
import { motion } from 'framer-motion'
import { X } from 'lucide-react'
import { useSeason } from '@/hooks/useSeasonal'
import { useAuthStore } from '@/store/auth.store'
import { SeasonalArt } from '@/components/ui/SeasonalArt'
import { EASE_OUT } from '@/lib/motion'
import type { ActiveSeason } from '@/lib/seasonal'

type Role = 'customer' | 'officer' | 'director'

const THEME: Record<ActiveSeason, { grad: string; title: (n: string) => string; line: Record<Role, string> }> = {
  christmas: {
    grad: 'from-red-700 via-red-800 to-green-900',
    title: (n) => `Merry Christmas${n ? `, ${n}` : ''}`,
    line: { customer: 'Wishing you joy, family and good savings this season.', officer: 'Thank you for serving your customers so faithfully this year.', director: 'Thank you for leading MonieKing through another year.' },
  },
  newyear: {
    grad: 'from-indigo-800 via-purple-800 to-slate-900',
    title: (n) => `Happy New Year${n ? `, ${n}` : ''}`,
    line: { customer: 'Here is to a year of steady saving and big wins.', officer: 'Here is to a year of growing your customers.', director: 'Here is to a year of growth for MonieKing.' },
  },
  easter: {
    grad: 'from-emerald-600 via-teal-600 to-sky-700',
    title: (n) => `Happy Easter${n ? `, ${n}` : ''}`,
    line: { customer: 'Wishing you a blessed and joyful Easter.', officer: 'Thank you for all you do for your customers.', director: 'Thank you for all you do for MonieKing.' },
  },
}

/** A static, hand-drawn pine tree: a few shapes, no animation, nothing to cost a frame. */
const Tree = ({ x, s, o }: { x: number; s: number; o: number }) => (
  <g transform={`translate(${x} ${96 - 58 * s}) scale(${s})`} opacity={o}>
    <path d="M30 0 L52 26 H40 L58 50 H2 L20 26 H8 Z" fill="#052e16" />
    <rect x="27" y="50" width="6" height="8" fill="#422006" />
  </g>
)

/**
 * A festive greeting at the top of a dashboard while a seasonal theme is on. Uses the artwork in public/seasonal/ (slot "banner") when it
 * exists, and a drawn scene otherwise. It can be dismissed for the session. It animates in once and then stays still.
 */
export function SeasonalBanner({ role }: { role: Role }) {
  const season = useSeason()
  const first = useAuthStore((s) => s.user?.full_name?.split(/\s+/)[0] ?? '')
  const key = season ? `mk-banner-${season}` : ''
  const [hidden, setHidden] = useState(() => { try { return !!key && sessionStorage.getItem(key) === '1' } catch { return false } })
  if (!season || hidden) return null
  const t = THEME[season]
  const close = () => { setHidden(true); try { sessionStorage.setItem(key, '1') } catch { /* ignore */ } }

  return (
    <motion.section
      initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0, transition: { duration: 0.4, ease: EASE_OUT } }}
      className={`relative mb-4 overflow-hidden rounded-3xl bg-gradient-to-br ${t.grad} p-5 text-white shadow-card`} aria-label={t.title(first)}
    >
      <SeasonalArt slot="banner" className="absolute inset-0 h-full w-full object-cover opacity-90" />
      <div aria-hidden className="absolute inset-0 bg-gradient-to-r from-black/45 via-black/15 to-transparent" />
      {season === 'christmas' && (
        <svg aria-hidden viewBox="0 0 400 110" preserveAspectRatio="xMaxYMax slice" className="pointer-events-none absolute inset-0 h-full w-full">
          <g fill="#fde68a">
            {[[300, 18, 4], [350, 36, 3], [262, 40, 2.4], [378, 12, 2.6], [322, 58, 2]].map(([x, y, r], i) => <circle key={i} cx={x} cy={y} r={r} opacity=".85" />)}
          </g>
          <Tree x={282} s={0.8} o={0.85} /><Tree x={322} s={1.1} o={0.95} /><Tree x={366} s={0.7} o={0.8} />
          <path d="M0 98 Q 50 86 100 96 T 200 94 T 300 97 T 400 92 V110 H0 Z" fill="#fff" opacity=".92" />
        </svg>
      )}
      <button onClick={close} aria-label="Dismiss" className="absolute right-3 top-3 flex h-8 w-8 items-center justify-center rounded-full bg-black/20 active:scale-95 transition-transform"><X className="h-4 w-4" /></button>
      <div className="relative max-w-[78%] pb-3">
        <p className="text-xl font-extrabold leading-tight drop-shadow">{t.title(first)} {season === 'christmas' ? '🎄' : season === 'newyear' ? '🎆' : '🐣'}</p>
        <p className="mt-1.5 text-xs leading-snug text-white/90 drop-shadow">{t.line[role]}</p>
      </div>
    </motion.section>
  )
}
