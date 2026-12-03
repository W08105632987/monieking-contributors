import { useMemo, useState } from 'react'
import { Bell } from 'lucide-react'
import { formatNaira } from '@/lib/utils'
import { post, useGAction } from './api'
import { ActionSheet, Card, MoreButton, Pill, SectionTitle, useCap } from './ui'

type Row = { user_id: string; name: string; role: string; status: string; payment_status: string | null; contributed_kobo?: number; outstanding_kobo?: number }
const COLORS = ['#15803d', '#f59e0b', '#0ea5e9', '#a855f7', '#ef4444', '#14b8a6', '#eab308', '#64748b']
const PAY = { paid: { tone: 'green' as const, label: 'Paid' }, not_paid: { tone: 'amber' as const, label: 'Not paid' }, overdue: { tone: 'red' as const, label: 'Overdue' } }

/** Who has put in how much: a donut of shares (largest few, the rest grouped) and a short, filterable table with reminders for officers. */
export function Contributions({ rows, groupId, officer, active }: { rows: Row[]; groupId: string; officer: boolean; active: boolean }) {
  const [filter, setFilter] = useState<'all' | 'due' | 'paid'>('all')
  const [remind, setRemind] = useState<null | { ids: string[]; label: string }>(null)
  const [channel, setChannel] = useState<'app' | 'email' | 'both'>('app')
  const send = useGAction((v: { ids: string[] }) => post<{ message: string }>(`/groups/${groupId}/remind`, { user_ids: v.ids, channel }), { success: 'Reminder sent', onSuccess: () => setRemind(null) })
  const hasAmounts = rows.some((r) => r.contributed_kobo != null)
  const sorted = useMemo(() => [...rows].sort((a, b) => (b.contributed_kobo ?? 0) - (a.contributed_kobo ?? 0)), [rows])
  const total = sorted.reduce((n, r) => n + Math.max(0, r.contributed_kobo ?? 0), 0)
  const slices = useMemo(() => {
    const top = sorted.filter((r) => (r.contributed_kobo ?? 0) > 0).slice(0, 7).map((r) => ({ name: r.name, v: r.contributed_kobo ?? 0 }))
    const rest = total - top.reduce((n, x) => n + x.v, 0)
    return rest > 0 ? [...top, { name: 'Everyone else', v: rest }] : top
  }, [sorted, total])
  const due = rows.filter((r) => r.status === 'active' && (r.payment_status === 'not_paid' || r.payment_status === 'overdue'))
  const view = sorted.filter((r) => filter === 'all' || (filter === 'paid' ? r.payment_status === 'paid' : r.payment_status === 'not_paid' || r.payment_status === 'overdue'))
  const cap = useCap(view.length, 10)
  let acc = 0
  const R = 40, C = 2 * Math.PI * R
  return (
    <>
      <SectionTitle>Who has contributed</SectionTitle>
      {hasAmounts && total > 0 && (
        <Card className="!p-3">
          <div className="flex items-center gap-4">
            <svg viewBox="0 0 100 100" className="h-28 w-28 flex-shrink-0 -rotate-90" role="img" aria-label="Share of contributions by member">
              {slices.map((s, i) => { const len = (s.v / total) * C; const el = <circle key={i} cx="50" cy="50" r={R} fill="none" stroke={COLORS[i % COLORS.length]} strokeWidth="16" strokeDasharray={`${len} ${C - len}`} strokeDashoffset={-acc} />; acc += len; return el })}
            </svg>
            <ul className="min-w-0 flex-1 space-y-1">
              {slices.map((s, i) => <li key={i} className="flex items-center gap-2 text-[11px] text-green-800 dark:text-night-100"><span className="h-2.5 w-2.5 flex-shrink-0 rounded-full" style={{ background: COLORS[i % COLORS.length] }} /><span className="truncate">{s.name}</span><b className="ml-auto">{Math.round((s.v / total) * 100)}%</b></li>)}
            </ul>
          </div>
        </Card>
      )}
      <div className="flex items-center gap-1">
        {([['all', 'Everyone'], ['due', `Not paid (${due.length})`], ['paid', 'Paid']] as const).map(([k, l]) => (
          <button key={k} onClick={() => setFilter(k)} className={`rounded-full px-3 py-1 text-[11px] font-extrabold ${filter === k ? 'bg-green-700 text-white' : 'border border-green-200 text-green-800 dark:border-night-400 dark:text-night-100'}`}>{l}</button>))}
        {officer && active && !!due.length && <button onClick={() => setRemind({ ids: [], label: `all ${due.length} members who have not paid` })} className="ml-auto flex items-center gap-1 rounded-full bg-amber-400 px-3 py-1 text-[11px] font-extrabold text-green-950"><Bell className="h-3 w-3" />Remind all</button>}
      </div>
      <Card className="!p-0 overflow-hidden">
        <table className="w-full text-xs">
          <thead className="bg-green-50 text-left text-[10px] uppercase text-green-600 dark:bg-night-600 dark:text-night-200"><tr><th className="px-3 py-2">Member</th>{hasAmounts && <th className="px-2 py-2 text-right">Paid in</th>}<th className="px-2 py-2">Status</th>{officer && <th className="w-8" />}</tr></thead>
          <tbody>
            {view.slice(0, cap.shown).map((r) => { const pt = r.payment_status ? PAY[r.payment_status as keyof typeof PAY] : null; const owes = r.payment_status === 'not_paid' || r.payment_status === 'overdue'
              return (<tr key={r.user_id} className="border-t border-green-100 dark:border-night-500"><td className="max-w-[120px] truncate px-3 py-2 font-bold text-green-900 dark:text-white">{r.name}</td>
                {hasAmounts && <td className="px-2 py-2 text-right">{r.contributed_kobo != null ? formatNaira(r.contributed_kobo) : '-'}</td>}
                <td className="px-2 py-2">{pt && active ? <Pill tone={pt.tone}>{pt.label}</Pill> : '-'}</td>
                {officer && <td className="pr-2">{owes && active && <button aria-label={`Remind ${r.name}`} onClick={() => setRemind({ ids: [r.user_id], label: r.name })} className="rounded-full p-1.5 text-amber-700"><Bell className="h-4 w-4" /></button>}</td>}</tr>) })}
            {!view.length && <tr><td colSpan={4} className="px-3 py-4 text-center text-green-600">Nobody here.</td></tr>}
          </tbody>
        </table>
      </Card>
      <MoreButton cap={cap} />
      <ActionSheet open={!!remind} onClose={() => setRemind(null)} title="Send a reminder" confirm="Send reminder" tone="amber" busy={send.isPending} error={send.error}
        intro={<>Remind <b>{remind?.label}</b> to pay their contribution. Choose how they are told.</>} onConfirm={() => remind && send.mutate({ ids: remind.ids })}>
        <div className="grid grid-cols-3 gap-2 text-xs font-extrabold">
          {([['app', 'In the app'], ['email', 'Email'], ['both', 'Both']] as const).map(([k, l]) => <button key={k} onClick={() => setChannel(k)} className={`rounded-xl px-2 py-2 ${channel === k ? 'bg-green-700 text-white' : 'border border-green-200 text-green-800 dark:border-night-400 dark:text-night-100'}`}>{l}</button>)}
        </div>
        {channel !== 'app' && <p className="text-[11px] text-green-600">Email only reaches members who have a verified email address.</p>}
      </ActionSheet>
    </>
  )
}
