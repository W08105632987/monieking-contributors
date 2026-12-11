import { useEffect, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Lock } from 'lucide-react'
import toast from '@/lib/notify'
import { ask } from '@/lib/dialog'
import { api, getErrorMessage } from '@/lib/api'
import { formatDate } from '@/lib/utils'

interface CompanyYearInfo {
  year_end: string            // "MM-DD"
  year_start: string          // "MM-DD"
  start_is_auto: boolean
  next_year_start: string     // a real date, "YYYY-MM-DD"
  scheduled_changes: { id: string; setting_key: string; effective_date: string; customers_told: boolean }[]
  moved?: { id: string; setting_key: string; from: string; to: string }[]
  kept_because_customers_were_told?: { id: string }[]
}

type MD = [number, number]
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const DAYS_IN = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]   // 29 February is not offered: a year-end must exist every year
const parse = (md: string): MD => { const [m, d] = md.split('-').map(Number); return [m, d] }
const toMd = ([m, d]: MD) => `${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
const dayAfter = ([m, d]: MD): MD => (d < DAYS_IN[m - 1] ? [m, d + 1] : [m === 12 ? 1 : m + 1, 1])
const show = ([m, d]: MD) => `${d} ${MONTHS[m - 1]}`
const nameFor = (key: string) => (key === 'food_card_rate_kobo' ? 'Food Card daily rate' : key.replace(/_kobo$/, '').split('_').join(' '))

const selectCls = 'border border-green-200 dark:border-night-500 rounded-xl px-3 py-2.5 text-sm text-green-900 dark:text-white bg-green-50 dark:bg-night-600 focus:outline-none focus:ring-2 focus:ring-green-500'

function MonthDay({ value, onChange, label }: { value: MD; onChange: (v: MD) => void; label: string }) {
  const [m, d] = value
  return (
    <div className="flex gap-2">
      <select aria-label={`${label}: month`} value={m} className={`${selectCls} flex-1`}
        onChange={e => { const nm = Number(e.target.value); onChange([nm, Math.min(d, DAYS_IN[nm - 1])]) }}>
        {MONTHS.map((name, i) => <option key={name} value={i + 1}>{name}</option>)}
      </select>
      <select aria-label={`${label}: day`} value={d} className={`${selectCls} w-20`} onChange={e => onChange([m, Number(e.target.value)])}>
        {Array.from({ length: DAYS_IN[m - 1] }, (_, i) => i + 1).map(n => <option key={n} value={n}>{n}</option>)}
      </select>
    </div>
  )
}

/** The company's official year. Changes that must wait for "next year" (such as the Food Card daily rate) take effect on the
 *  day the next year starts. The cooperative keeps its own year-end, in the cooperative settings. */
export function CompanySettings() {
  const qc = useQueryClient()
  const { data, isLoading } = useQuery({
    queryKey: ['company-year'],
    queryFn: async () => (await api.get<CompanyYearInfo>('/settings/company-year')).data,
  })
  const [end, setEnd] = useState<MD>([12, 10])
  const [auto, setAuto] = useState(true)
  const [start, setStart] = useState<MD>([12, 11])
  const [loaded, setLoaded] = useState<string | null>(null)

  // Fill the form from the server, again whenever the saved values change (for example after saving).
  useEffect(() => {
    if (!data) return
    const stamp = `${data.year_end}|${data.year_start}|${data.start_is_auto}`
    if (stamp === loaded) return
    setEnd(parse(data.year_end)); setAuto(data.start_is_auto); setStart(parse(data.year_start)); setLoaded(stamp)
  }, [data, loaded])

  const effectiveStart: MD = auto ? dayAfter(end) : start
  const dirty = !!data && (toMd(end) !== data.year_end || auto !== data.start_is_auto || (!auto && toMd(start) !== data.year_start))
  const waiting = (data?.scheduled_changes ?? []).filter(c => !c.customers_told)

  const save = useMutation({
    mutationFn: async () => (await api.put<CompanyYearInfo>('/settings/company-year', { year_end: toMd(end), year_start: auto ? null : toMd(start) })).data,
    onSuccess: (res) => {
      qc.setQueryData(['company-year'], res)
      qc.invalidateQueries({ queryKey: ['rate-changes'] })
      const n = res.moved?.length ?? 0
      const told = res.kept_because_customers_were_told?.length ?? 0
      const parts = [n ? `Saved. ${n} scheduled change${n === 1 ? '' : 's'} moved to ${formatDate(res.next_year_start)}.` : 'Company year saved.']
      if (told) parts.push(`${told} change${told === 1 ? ' was' : 's were'} already announced to customers, so ${told === 1 ? 'it keeps' : 'they keep'} the announced date.`)
      toast.success(parts.join(' '), { duration: told ? 7000 : undefined })
    },
    onError: (e) => toast.error(getErrorMessage(e)),
  })

  const onSave = async () => {
    if (waiting.length) {
      const ok = await ask(
        `${waiting.length} change${waiting.length === 1 ? ' is' : 's are'} already scheduled for next year. Saving moves ${waiting.length === 1 ? 'it' : 'them'} to the new year-start date. Customers have not been told yet, so nobody is caught out.`,
        { title: 'Move scheduled changes?', confirmLabel: 'Save and move' })
      if (!ok) return
    }
    save.mutate()
  }

  if (isLoading || !data) return <div className="h-40 bg-white dark:bg-night-700 rounded-2xl border border-green-100 dark:border-night-500 animate-pulse" />

  return (
    <div className="bg-white dark:bg-night-700 rounded-2xl border border-green-100 dark:border-night-500 p-4 space-y-4">
      <p className="text-green-600 dark:text-night-200 text-xs leading-relaxed">
        Some changes, like the Food Card daily rate, do not apply straight away. They wait for the start of the next company year, and customers are told the day before.
        Choose when your year ends and when the next one begins. The cooperative keeps its own year-end in the cooperative settings.
      </p>

      <div>
        <label className="block text-green-900 dark:text-white text-xs font-bold mb-1.5">Company year ends on</label>
        <MonthDay value={end} onChange={setEnd} label="Year end" />
      </div>

      <div>
        <label className="block text-green-900 dark:text-white text-xs font-bold mb-1.5">New company year starts on</label>
        <label className="flex items-center gap-2 mb-2 text-xs text-green-700 dark:text-night-100">
          <input type="checkbox" checked={auto} onChange={e => { setAuto(e.target.checked); if (!e.target.checked) setStart(dayAfter(end)) }} className="w-4 h-4 accent-green-700" />
          The day after the year ends
        </label>
        {auto ? (
          <div className="flex items-center gap-2 bg-green-50 dark:bg-night-600 rounded-xl px-3 py-2.5 text-sm font-semibold text-green-900 dark:text-white">
            <Lock className="w-3.5 h-3.5 text-green-500 dark:text-night-300" />{show(effectiveStart)}
          </div>
        ) : (
          <MonthDay value={start} onChange={setStart} label="Year start" />
        )}
      </div>

      <div className="rounded-xl bg-green-50 dark:bg-night-600 px-3 py-2.5 text-xs text-green-800 dark:text-night-100 leading-relaxed">
        A change you schedule today takes effect on <b>{formatDate(data.next_year_start)}</b>.
        {' '}A change needs at least 2 days of notice so customers can be told first.
        {dirty && <span className="block mt-1 text-amber-700 dark:text-amber-300 font-semibold">You have not saved your new dates yet. This date updates when you save.</span>}
      </div>

      {data.scheduled_changes.length > 0 && (
        <div>
          <p className="text-green-900 dark:text-white text-xs font-bold mb-1.5">Already scheduled</p>
          {data.scheduled_changes.map(c => (
            <p key={c.id} className="text-xs text-green-700 dark:text-night-100 flex justify-between gap-3 py-0.5">
              <span>{nameFor(c.setting_key)}</span>
              <span className="shrink-0">{formatDate(c.effective_date)}{c.customers_told ? ' · customers told' : ''}</span>
            </p>
          ))}
        </div>
      )}

      <button onClick={onSave} disabled={!dirty || save.isPending}
        className="w-full bg-green-900 dark:bg-night-100 text-white dark:text-night-900 font-bold text-sm rounded-xl py-3 disabled:opacity-40">
        {save.isPending ? 'Saving…' : 'Save company year'}
      </button>
    </div>
  )
}
