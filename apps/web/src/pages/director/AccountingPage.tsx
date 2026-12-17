import { Fragment, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { AlertTriangle, ArrowLeft, Download, Pencil, Plus, Trash2 } from 'lucide-react'
import { Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import toast from '@/lib/notify'
import { api, getErrorMessage } from '@/lib/api'
import { formatNaira } from '@/lib/utils'
import { Period, SOURCE_TEXT, parseAmount, presetPeriod, ymd } from '@/lib/accounting'
import CompanyFunds from './CompanyFunds'

interface Totals { revenue_kobo: number; provider_cost_kobo: number; gross_profit_kobo: number; expenses_kobo: number; other_income_kobo?: number; net_profit_kobo: number }
interface Service { key: string; label: string; group: string; count: number; volume_kobo: number; revenue_kobo: number; cost_kobo: number; margin_kobo: number; cost_source: string; unpriced_events: number; note?: string | null; markup_kobo?: number; commission_kobo?: number; company_jobs?: number; affiliated_jobs?: number; tiers?: { tier: string; label: string; count: number; revenue_kobo: number; provider_cost_kobo: number; commission_kobo?: number; company_jobs?: number; affiliated_jobs?: number; margin_kobo: number; unpriced_events: number; has_own_cost: boolean }[] }
interface Report {
  start: string; end: string; totals: Totals; services: Service[]
  expenses: { total_kobo: number; by_category: { category: string; total_kobo: number; count: number }[] }
  other_income?: { total_kobo: number; by_source: { source: string; total_kobo: number; count: number }[] }
  warnings: { key: string; label: string; events: number }[]
  series?: (Totals & { label: string })[]
}
interface RateRow { id: string; mode: 'flat' | 'percent'; value: number; cap_kobo: number | null; effective_from: string; note: string | null }
interface Rate { key: string; label: string; group: string; provider: string; mode: 'flat' | 'percent'; hint: string; current: RateRow | null; history: RateRow[]; price_min_kobo?: number | null; price_max_kobo?: number | null; tiers?: Rate[] }
interface Income { id: string; earned_on: string; source: string; description: string; amount_kobo: number }
interface Expense { id: string; spent_on: string; category: string; description: string; amount_kobo: number }
interface Holdings { wallet_balances_kobo: number; pending_payouts_kobo: number; avg_daily_outgoings_kobo: number; buffer_days: number; buffer_kobo: number; should_hold_kobo: number; in_progress_jobs_kobo?: number; in_progress_jobs?: number; owed_commissions_kobo?: number }
interface TrailLine { type: string; category: string; source: string | null; label: string; count: number; total_kobo: number; treatment: string; treatment_text: string; feeds: string | null }
interface Trail { lines: TrailLine[]; attention: TrailLine[]; open_jobs: { count: number; held_kobo: number } }

const card = 'rounded-2xl border border-green-100 bg-white p-4 shadow-card dark:border-night-500 dark:bg-night-700'
const input = 'w-full rounded-xl border border-green-200 bg-white px-3 py-2 text-sm text-green-950 outline-none focus:border-green-500 dark:border-night-500 dark:bg-night-600 dark:text-white'
const btn = 'rounded-xl bg-green-600 px-4 py-2 text-sm font-bold text-white transition-transform active:scale-95 disabled:opacity-50'
const REPORT_TIMEOUT = 60_000
const TABS = ['Overview', 'Services', 'Prices', 'Expenses', 'Other income', 'Money trail', 'Cash'] as const
type Tab = typeof TABS[number]
const PRESETS = [['today', 'Today'], ['7d', '7 days'], ['month', 'This month'], ['lastmonth', 'Last month'], ['90d', '90 days']] as const

function Tile({ label, value, tone = '', sub }: { label: string; value: string; tone?: string; sub?: string }) {
  return (
    <div className="rounded-xl bg-green-50 p-3 dark:bg-night-600">
      <p className="text-[10px] font-bold uppercase tracking-wide text-green-600 dark:text-night-300">{label}</p>
      <p className={`mt-0.5 text-lg font-extrabold text-green-950 dark:text-white ${tone}`}>{value}</p>
      {sub && <p className="text-[10px] text-green-600 dark:text-night-300">{sub}</p>}
    </div>
  )
}
const money = (k: number) => formatNaira(k)
const tone = (k: number) => (k < 0 ? 'text-red-600 dark:text-red-400' : k > 0 ? 'text-green-700 dark:text-green-300' : '')

export default function AccountingPage() {
  const nav = useNavigate()
  const qc = useQueryClient()
  const [tab, setTab] = useState<Tab>('Overview')
  const [period, setPeriod] = useState<Period>(() => presetPeriod('month'))
  const [custom, setCustom] = useState(false)

  // Totals first (fast), then the chart points; both may be slow on a big period, so allow 60s.
  const { data: rep, isLoading } = useQuery({
    queryKey: ['acct-report', period.start, period.end],
    queryFn: async () => (await api.get<Report>('/director/accounting/report', { params: { start: period.start, end: period.end, series: false }, timeout: REPORT_TIMEOUT })).data,
  })
  const { data: seriesData, isLoading: seriesLoading, isError: seriesError } = useQuery({
    queryKey: ['acct-series', period.start, period.end],
    queryFn: async () => (await api.get<Pick<Report, 'series'>>('/director/accounting/report', { params: { start: period.start, end: period.end, series_only: true }, timeout: REPORT_TIMEOUT })).data.series ?? [],
    enabled: !!rep,
  })
  const refresh = () => { qc.invalidateQueries({ queryKey: ['acct-report'] }); qc.invalidateQueries({ queryKey: ['acct-series'] }); qc.invalidateQueries({ queryKey: ['acct-expenses'] }); qc.invalidateQueries({ queryKey: ['acct-holdings'] }) }

  async function exportCsv() {
    try {
      const res = await api.get('/director/accounting/export.csv', { params: { start: period.start, end: period.end }, responseType: 'blob' })
      const url = URL.createObjectURL(res.data as Blob)
      const a = document.createElement('a'); a.href = url; a.download = `monieking-accounts-${period.start}-${period.end}.csv`
      document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10_000)
    } catch (e) { toast.error(getErrorMessage(e)) }
  }

  return (
    <div className="min-h-dvh bg-green-50/40 px-4 pb-28 pt-6 dark:bg-night-800">
      <div className="mx-auto max-w-3xl">
        <button onClick={() => nav(-1)} aria-label="Back" className="mb-3 flex h-9 w-9 items-center justify-center rounded-full bg-green-100 dark:bg-night-600"><ArrowLeft className="h-4 w-4 text-green-800 dark:text-white" /></button>
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 className="text-2xl font-extrabold text-green-950 dark:text-white">Accounting Center</h1>
            <p className="mb-3 mt-1 text-xs text-green-600 dark:text-night-300">Every naira in and out, what each provider costs us, and what is left. Prices come from the Prices tab, so nothing is guessed.</p>
          </div>
          <button onClick={exportCsv} className="mt-1 flex shrink-0 items-center gap-1 rounded-xl border border-green-200 px-3 py-2 text-xs font-bold text-green-800 dark:border-night-500 dark:text-white"><Download className="h-3.5 w-3.5" />CSV</button>
        </div>

        {/* period */}
        <div className="mb-3 flex flex-wrap gap-1.5">
          {PRESETS.map(([id, l]) => (
            <button key={id} onClick={() => { setPeriod(presetPeriod(id)); setCustom(false) }}
              className={`rounded-full px-3 py-1.5 text-xs font-bold ${!custom && period.label === presetPeriod(id).label ? 'bg-green-600 text-white' : 'bg-white text-green-800 dark:bg-night-600 dark:text-white'}`}>{l}</button>
          ))}
          <button onClick={() => setCustom(true)} className={`rounded-full px-3 py-1.5 text-xs font-bold ${custom ? 'bg-green-600 text-white' : 'bg-white text-green-800 dark:bg-night-600 dark:text-white'}`}>Custom</button>
        </div>
        {custom && (
          <div className="mb-3 flex items-center gap-2">
            <input type="date" className={input} value={period.start} max={period.end} onChange={(e) => setPeriod({ label: 'Custom', start: e.target.value, end: period.end })} aria-label="From" />
            <span className="text-xs text-green-600">to</span>
            <input type="date" className={input} value={period.end} min={period.start} max={ymd(new Date())} onChange={(e) => setPeriod({ label: 'Custom', start: period.start, end: e.target.value })} aria-label="To" />
          </div>
        )}

        <div className="mb-4 flex gap-1 overflow-x-auto rounded-xl bg-green-100 p-1 dark:bg-night-600" role="tablist">
          {TABS.map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
              className={`flex-1 whitespace-nowrap rounded-lg px-3 py-2 text-xs font-bold ${tab === t ? 'bg-white text-green-900 shadow dark:bg-night-800 dark:text-white' : 'text-green-700 dark:text-night-200'}`}>{t}</button>
          ))}
        </div>

        {tab === 'Overview' && <Overview rep={rep} series={seriesData} seriesLoading={seriesLoading || (!seriesData && !seriesError)} seriesError={seriesError} loading={isLoading} goPrices={() => setTab('Prices')} />}
        {tab === 'Services' && <Services rep={rep} loading={isLoading} />}
        {tab === 'Prices' && <Prices onChange={refresh} />}
        {tab === 'Expenses' && <Expenses period={period} onChange={refresh} />}
        {tab === 'Other income' && <OtherIncome period={period} onChange={refresh} />}
        {tab === 'Money trail' && <MoneyTrail period={period} />}
        {tab === 'Cash' && <div className="space-y-4"><CompanyFunds period={period} /><Cash /></div>}
      </div>
    </div>
  )
}

function Skeleton({ className = '' }: { className?: string }) {
  return <div className={`animate-pulse rounded-xl bg-green-100 dark:bg-night-600 ${className}`} />
}

function OverviewSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Calculating">
      <div className={card}><div className="grid grid-cols-2 gap-2 sm:grid-cols-3">{Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-16" />)}</div></div>
      <div className={card}><Skeleton className="mb-2 h-4 w-40" /><Skeleton className="h-56" /></div>
      <div className={card}><Skeleton className="mb-3 h-4 w-52" />{Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="mb-2 h-5" />)}</div>
    </div>
  )
}

function Overview({ rep, series, seriesLoading, seriesError, loading, goPrices }: { rep?: Report; series?: Report['series']; seriesLoading: boolean; seriesError: boolean; loading: boolean; goPrices: () => void }) {
  if (loading || !rep) return <OverviewSkeleton />
  const t = rep.totals
  const chart = (series ?? []).map((p) => ({ name: p.label, Revenue: p.revenue_kobo / 100, 'Provider cost': p.provider_cost_kobo / 100, Expenses: p.expenses_kobo / 100, Net: p.net_profit_kobo / 100 }))
  return (
    <div className="space-y-4">
      {rep.warnings.length > 0 && (
        <button onClick={goPrices} className="flex w-full items-start gap-2 rounded-2xl border border-amber-300 bg-amber-50 p-3 text-left dark:border-amber-700 dark:bg-amber-950/30">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <span className="text-xs text-amber-900 dark:text-amber-200"><b>{rep.warnings.length} cost{rep.warnings.length > 1 ? 's' : ''} have no price entered</b> ({rep.warnings.slice(0, 3).map((w) => w.label).join(', ')}{rep.warnings.length > 3 ? '…' : ''}). Their cost is counted as ₦0, so profit may look higher than it is. Tap to enter prices.</span>
        </button>
      )}
      <div className={card}>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          <Tile label="Revenue" value={money(t.revenue_kobo)} sub="our charges, plus markup and commission on bills" />
          <Tile label="Provider costs" value={money(t.provider_cost_kobo)} sub="providers + worker commissions (affiliated workers pay the provider themselves)" />
          <Tile label="Gross profit" value={money(t.gross_profit_kobo)} tone={tone(t.gross_profit_kobo)} sub="revenue minus provider costs" />
          <Tile label="Expenses" value={money(t.expenses_kobo)} sub="entered by directors" />
          <Tile label="Other income" value={money(t.other_income_kobo ?? 0)} sub="earned outside the app" />
          <Tile label="Net profit" value={money(t.net_profit_kobo)} tone={tone(t.net_profit_kobo)} sub="after expenses, plus other income" />
        </div>
      </div>
      {seriesLoading && <div className={card}><Skeleton className="mb-2 h-4 w-40" /><Skeleton className="h-56" /></div>}
      {seriesError && !seriesLoading && <div className={card}><p className="text-xs text-amber-700">The chart could not be loaded. The totals above are still correct. Change the period or reload to try again.</p></div>}
      {!seriesLoading && chart.length > 0 && (
        <div className={card}>
          <p className="mb-2 text-sm font-extrabold text-green-950 dark:text-white">Over the period (₦)</p>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={chart}>
                <CartesianGrid strokeDasharray="3 3" stroke="#d1fae5" />
                <XAxis dataKey="name" tick={{ fontSize: 10 }} />
                <YAxis tick={{ fontSize: 10 }} width={48} />
                <Tooltip formatter={(v: number) => `₦${v.toLocaleString('en-NG', { maximumFractionDigits: 2 })}`} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="Revenue" fill="#16a34a" radius={[4, 4, 0, 0]} />
                <Bar dataKey="Provider cost" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                <Bar dataKey="Expenses" fill="#94a3b8" radius={[4, 4, 0, 0]} />
                <Line type="monotone" dataKey="Net" stroke="#1d4ed8" strokeWidth={2} dot={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
      <PnlStatement rep={rep} />
    </div>
  )
}

const isKyc = (s: Service) => s.key.startsWith('techhub_kyc_nin')

function PnlStatement({ rep }: { rep: Report }) {
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const kyc = rep.services.filter(isKyc)
  const rest = rep.services.filter((s) => !isKyc(s))
  const groups = useMemo(() => {
    const m = new Map<string, Service[]>()
    rest.forEach((s) => m.set(s.group, [...(m.get(s.group) ?? []), s]))
    return [...m.entries()].map(([g, items]) => ({ g, items, revenue: items.reduce((a, s) => a + s.revenue_kobo, 0), cost: items.reduce((a, s) => a + s.cost_kobo, 0) })).sort((a, b) => b.revenue - a.revenue)
  }, [rep])
  const kycCost = kyc.reduce((a, s) => a + s.cost_kobo, 0)
  const kycRev = kyc.reduce((a, s) => a + s.revenue_kobo, 0)
  const kycCount = kyc.reduce((a, s) => a + s.count, 0)
  const income = rep.other_income?.by_source ?? []
  const incomeTotal = rep.other_income?.total_kobo ?? 0
  const t = rep.totals
  const row = 'border-t border-green-100 dark:border-night-500'
  return (
    <div className={card}>
      <p className="mb-1 text-sm font-extrabold text-green-950 dark:text-white">Profit and loss statement</p>
      <p className="mb-2 text-xs text-green-600 dark:text-night-300">Everything for the period in one place: services, onboarding checks, money earned outside the app, expenses, and the bottom line. Tap an area to see its lines.</p>
      <table className="w-full text-xs">
        <thead><tr className="text-left text-green-600 dark:text-night-300"><th className="py-1">Area</th><th className="text-right">Revenue</th><th className="text-right">Cost</th><th className="text-right">Profit</th></tr></thead>
        <tbody>
          {groups.map(({ g, items, revenue, cost }) => (
            <Fragment key={g}>
              <tr className={`${row} cursor-pointer`} onClick={() => setOpen((o) => ({ ...o, [g]: !o[g] }))}>
                <td className="py-1.5 font-semibold text-green-950 dark:text-white">{open[g] ? '▾' : '▸'} {g}</td>
                <td className="text-right">{money(revenue)}</td><td className="text-right">{money(cost)}</td>
                <td className={`text-right font-bold ${tone(revenue - cost)}`}>{money(revenue - cost)}</td>
              </tr>
              {open[g] && items.map((s) => (
                <tr key={s.key} className="text-[11px] text-green-700 dark:text-night-300">
                  <td className="py-1 pl-4">{s.label} <span className="opacity-70">({s.count.toLocaleString()})</span></td>
                  <td className="text-right">{money(s.revenue_kobo)}</td><td className="text-right">{money(s.cost_kobo)}</td>
                  <td className={`text-right ${tone(s.margin_kobo)}`}>{money(s.margin_kobo)}</td>
                </tr>
              ))}
            </Fragment>
          ))}
          <tr className={`${row} bg-green-50 font-extrabold dark:bg-night-600`}>
            <td className="py-1.5">Gross profit from services</td>
            <td className="text-right">{money(t.revenue_kobo)}</td><td className="text-right">{money(t.provider_cost_kobo)}</td>
            <td className={`text-right ${tone(t.gross_profit_kobo)}`}>{money(t.gross_profit_kobo)}</td>
          </tr>
          {kyc.length > 0 && (
            <tr className="border-t-2 border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20">
              <td className="py-1.5 font-semibold text-red-700 dark:text-red-300">KYC onboarding checks <span className="font-normal">({kycCount.toLocaleString()}, not charged to customers)</span></td>
              <td className="text-right">{money(kycRev)}</td><td className="text-right">{money(kycCost)}</td>
              <td className="text-right font-bold text-red-600">{money(kycRev - kycCost)}</td>
            </tr>
          )}
        </tbody>
      </table>

      <div className="mt-3 rounded-xl border-2 border-dashed border-amber-300 bg-amber-50 p-3 dark:border-amber-700 dark:bg-amber-950/20">
        <p className="text-xs font-extrabold text-amber-800 dark:text-amber-300">Other income (outside the app)</p>
        {income.length === 0 ? <p className="mt-1 text-[11px] text-amber-700 dark:text-amber-400">None recorded for this period. Add some in the Other income tab.</p> : (
          <>
            {income.map((i) => (
              <div key={i.source} className="flex justify-between border-t border-amber-200 py-1 text-xs first:border-0 dark:border-amber-900">
                <span>{i.source} <span className="opacity-70">({i.count})</span></span><b>{money(i.total_kobo)}</b>
              </div>
            ))}
            <div className="mt-1 flex justify-between border-t-2 border-amber-400 pt-1.5 text-sm font-extrabold text-amber-900 dark:text-amber-200"><span>Total other income</span><span>{money(incomeTotal)}</span></div>
          </>
        )}
      </div>

      {rep.expenses.by_category.length > 0 && (
        <div className="mt-3 rounded-xl border border-green-100 p-3 dark:border-night-500">
          <p className="text-xs font-extrabold text-green-950 dark:text-white">Expenses</p>
          {rep.expenses.by_category.map((c) => (
            <div key={c.category} className="flex justify-between border-t border-green-100 py-1 text-xs first:border-0 dark:border-night-500"><span>{c.category} <span className="opacity-70">({c.count})</span></span><b>{money(c.total_kobo)}</b></div>
          ))}
          <div className="mt-1 flex justify-between border-t-2 border-green-200 pt-1.5 text-sm font-extrabold dark:border-night-400"><span>Total expenses</span><span>{money(rep.expenses.total_kobo)}</span></div>
        </div>
      )}

      <div className="mt-3 space-y-1 rounded-xl bg-green-900 p-3 text-xs text-white">
        <div className="flex justify-between"><span>Gross profit from services (KYC cost included)</span><span>{money(t.gross_profit_kobo)}</span></div>
        <div className="flex justify-between"><span>+ Other income</span><span>{money(t.other_income_kobo ?? incomeTotal)}</span></div>
        <div className="flex justify-between"><span>− Expenses</span><span>{money(t.expenses_kobo)}</span></div>
        <div className="flex justify-between border-t border-green-600 pt-1.5 text-base font-extrabold"><span>Net profit</span><span>{money(t.net_profit_kobo)}</span></div>
      </div>
    </div>
  )
}

function Services({ rep, loading }: { rep?: Report; loading: boolean }) {
  if (loading || !rep) return <div className="space-y-4" aria-busy="true"><div className={card}>{Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="mb-2 h-10" />)}</div></div>
  const groups = [...new Set(rep.services.map((s) => s.group))]
  return (
    <div className="space-y-4">
      {groups.map((g) => (
        <div key={g} className={card}>
          <p className="mb-2 text-sm font-extrabold text-green-950 dark:text-white">{g}</p>
          {rep.services.filter((s) => s.group === g).map((s) => (
            <div key={s.key} className="border-t border-green-100 py-2 first:border-0 dark:border-night-500">
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-sm font-semibold text-green-950 dark:text-white">{s.label}</span>
                <span className={`text-sm font-extrabold ${tone(s.margin_kobo)}`}>{money(s.margin_kobo)}</span>
              </div>
              <p className="text-[11px] text-green-600 dark:text-night-300">
                {s.cost_source === 'commission'
                  ? <>{s.count.toLocaleString()} done · we earned {money(s.revenue_kobo)} (markup {money(s.markup_kobo ?? 0)} + commission {money(s.commission_kobo ?? 0)})</>
                  : <>{s.count.toLocaleString()} done · charged {money(s.revenue_kobo)} · our cost {money(s.cost_kobo)}</>}
                {s.volume_kobo > 0 && <> · {s.cost_source === 'commission' ? 'sales' : 'volume'} {money(s.volume_kobo)}</>}
              </p>
              <p className={`text-[10px] ${s.cost_source === 'missing' ? 'font-bold text-amber-600' : 'text-green-500 dark:text-night-400'}`}>
                {SOURCE_TEXT[s.cost_source] ?? s.cost_source}{s.unpriced_events > 0 && ` (${s.unpriced_events} without a price)`}
              </p>
              {s.margin_kobo < 0 && <p className="text-[10px] font-bold text-red-600">We lose money on this service in this period.</p>}
              {!!s.tiers?.length && (
                <div className="mt-1 space-y-0.5 border-l-2 border-green-200 pl-2 dark:border-night-400">
                  {s.tiers.filter((t) => t.count > 0).map((t) => (
                    <p key={t.tier} className="text-[10px] text-green-700 dark:text-night-200">{t.label}: {t.count} done{t.company_jobs != null && <> ({t.company_jobs} company, {t.affiliated_jobs ?? 0} affiliated)</>} · revenue {money(t.revenue_kobo)} · provider cost {money(t.provider_cost_kobo)} (company jobs) · worker commission {money(t.commission_kobo ?? 0)} · <span className={t.margin_kobo < 0 ? 'font-bold text-red-600' : ''}>margin {money(t.margin_kobo)}</span>{t.unpriced_events > 0 && ` · ${t.unpriced_events} company job${t.unpriced_events === 1 ? '' : 's'} without a provider price`}</p>
                  ))}
                </div>
              )}
              {s.note && <p className="text-[10px] italic text-green-500 dark:text-night-400">{s.note}</p>}
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}

function Prices({ onChange }: { onChange: () => void }) {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['acct-rates'], queryFn: async () => (await api.get<{ rates: Rate[] }>('/director/accounting/rates')).data.rates })
  const [editing, setEditing] = useState<string | null>(null)
  const [mode, setMode] = useState<'flat' | 'percent'>('flat')
  const [val, setVal] = useState('')
  const [cap, setCap] = useState('')
  const [from, setFrom] = useState('')
  const [note, setNote] = useState('')
  const open = (r: Rate) => { setEditing(r.key); setMode(r.current?.mode ?? r.mode); setVal(r.current ? String(r.current.value) : ''); setCap(r.current?.cap_kobo ? String(r.current.cap_kobo / 100) : ''); setFrom(''); setNote('') }
  const save = useMutation({
    mutationFn: (r: Rate) => api.post('/director/accounting/rates', { rate_key: r.key, mode, value: parseAmount(val) ?? 0, cap_kobo: mode === 'percent' && cap ? Math.round((parseAmount(cap) ?? 0) * 100) : null, effective_from: from || null, note: note || null }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['acct-rates'] }); onChange(); setEditing(null); toast.success('Price saved') },
    onError: (e) => toast.error(getErrorMessage(e)),
  })
  if (!data) return <p className="py-10 text-center text-sm text-green-600">Loading…</p>
  const customerPrice = (r: Rate) => (r.price_min_kobo == null ? '' : r.price_min_kobo === r.price_max_kobo ? `Customers pay ${money(r.price_min_kobo)}` : `Customers pay ${money(r.price_min_kobo)} to ${money(r.price_max_kobo ?? r.price_min_kobo)}`)
  const rateLine = (r: Rate, tier: boolean) => (
    <>
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <p className={`truncate font-semibold text-green-950 dark:text-white ${tier ? 'text-xs' : 'text-sm'}`}>{!tier && r.tiers?.length ? `${r.label} (default cost)` : r.label}</p>
          {customerPrice(r) && <p className="text-[11px] text-green-600 dark:text-night-300">{customerPrice(r)}</p>}
          <p className={`text-xs ${r.current ? 'text-green-600 dark:text-night-300' : tier ? 'text-green-500 dark:text-night-400' : 'font-bold text-amber-600'}`}>
            {r.current ? `We are charged ${r.current.mode === 'percent' ? `${r.current.value}% of the amount${r.current.cap_kobo ? `, max ${money(r.current.cap_kobo)}` : ''}` : `₦${r.current.value.toLocaleString('en-NG')} each`}` : tier ? 'No cost of its own: uses the default cost' : 'No price entered'}
          </p>
        </div>
        <button onClick={() => (editing === r.key ? setEditing(null) : open(r))} className="shrink-0 rounded-lg bg-green-100 px-3 py-1.5 text-xs font-bold text-green-800 dark:bg-night-600 dark:text-white">{editing === r.key ? 'Close' : r.current ? 'Change' : 'Set price'}</button>
      </div>
      {editing === r.key && (
        <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} className="mt-2 space-y-2 rounded-xl bg-green-50 p-3 dark:bg-night-600">
          <p className="text-[11px] text-green-700 dark:text-night-200">{r.hint}</p>
          <div className="flex gap-1">
            {(['flat', 'percent'] as const).map((m) => <button key={m} onClick={() => setMode(m)} className={`flex-1 rounded-lg px-2 py-1.5 text-xs font-bold ${mode === m ? 'bg-green-600 text-white' : 'bg-white text-green-800 dark:bg-night-700 dark:text-white'}`}>{m === 'flat' ? 'Fixed ₦ each' : '% of amount'}</button>)}
          </div>
          <input className={input} inputMode="decimal" placeholder={mode === 'flat' ? 'Price in ₦ (e.g. 30 or 3.5)' : 'Percent (e.g. 1.5)'} value={val} onChange={(e) => setVal(e.target.value)} />
          {mode === 'percent' && <input className={input} inputMode="decimal" placeholder="Maximum per transaction in ₦ (optional)" value={cap} onChange={(e) => setCap(e.target.value)} />}
          {r.current && <label className="block text-[11px] text-green-700 dark:text-night-200">Starts on (leave empty for today)<input type="date" className={`${input} mt-1`} value={from} onChange={(e) => setFrom(e.target.value)} /></label>}
          <input className={input} placeholder="Note (optional)" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
          <button className={btn} disabled={parseAmount(val) === null || save.isPending} onClick={() => save.mutate(r)}>Save price</button>
          {r.history.length > 1 && (
            <div className="pt-1 text-[10px] text-green-600 dark:text-night-300">
              History: {r.history.map((h) => `${h.mode === 'percent' ? `${h.value}%` : `₦${h.value}`} from ${h.effective_from.slice(0, 10)}`).join(' · ')}
            </div>
          )}
        </motion.div>
      )}
    </>
  )
  const groups = [...new Set(data.map((r) => r.group))]
  return (
    <div className="space-y-4">
      <div className={card}>
        <p className="text-xs text-green-700 dark:text-night-200">Type what each provider charges <b>us</b>. The system uses these to work out our costs and profit. <b>The first price you enter counts for all past activity</b>; when a provider changes its price, add the new one with the date it started and older periods keep the old price. Anything with no price is flagged, never guessed.</p>
      </div>
      {groups.map((g) => (
        <div key={g} className={card}>
          <p className="mb-2 text-sm font-extrabold text-green-950 dark:text-white">{g}</p>
          {data.filter((r) => r.group === g).map((r) => (
            <div key={r.key} className="border-t border-green-100 py-2 first:border-0 dark:border-night-500">
              {rateLine(r, false)}
              {!!r.tiers?.length && (
                <div className="mt-2 space-y-1 border-l-2 border-green-200 pl-3 dark:border-night-400">
                  <p className="text-[10px] font-bold uppercase tracking-wide text-green-600 dark:text-night-300">Tiers of {r.label}: what we are charged for each</p>
                  {r.tiers.map((t) => <div key={t.key} className="py-1">{rateLine(t, true)}</div>)}
                </div>
              )}
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}

function Expenses({ period, onChange }: { period: Period; onChange: () => void }) {
  const qc = useQueryClient()
  const { data } = useQuery({
    queryKey: ['acct-expenses', period.start, period.end],
    queryFn: async () => (await api.get<{ expenses: Expense[]; total_kobo: number; categories: string[] }>('/director/accounting/expenses', { params: { start: period.start, end: period.end } })).data,
  })
  const blank = { spent_on: ymd(new Date()), category: 'Other', description: '', amount: '' }
  const [form, setForm] = useState(blank)
  const [editId, setEditId] = useState<string | null>(null)
  useEffect(() => { if (data && !data.categories.includes(form.category)) setForm((f) => ({ ...f, category: data.categories[0] })) }, [data]) // eslint-disable-line react-hooks/exhaustive-deps
  const amount = parseAmount(form.amount)
  const valid = !!form.description.trim() && !!form.category.trim() && amount !== null && amount > 0
  const done = () => { qc.invalidateQueries({ queryKey: ['acct-expenses'] }); onChange(); setForm(blank); setEditId(null) }
  const body = () => ({ spent_on: form.spent_on, category: form.category, description: form.description, amount_naira: amount })
  const add = useMutation({ mutationFn: () => (editId ? api.put(`/director/accounting/expenses/${editId}`, body()) : api.post('/director/accounting/expenses', body())), onSuccess: () => { toast.success(editId ? 'Expense updated' : 'Expense added'); done() }, onError: (e) => toast.error(getErrorMessage(e)) })
  const del = useMutation({ mutationFn: (id: string) => api.delete(`/director/accounting/expenses/${id}`), onSuccess: () => { toast.success('Expense removed'); done() }, onError: (e) => toast.error(getErrorMessage(e)) })
  const edit = (x: Expense) => { setEditId(x.id); setForm({ spent_on: x.spent_on, category: x.category, description: x.description, amount: String(x.amount_kobo / 100) }) }
  return (
    <div className="space-y-4">
      <div className={card}>
        <p className="mb-2 text-sm font-extrabold text-green-950 dark:text-white">{editId ? 'Edit expense' : 'Add an expense'}</p>
        <p className="mb-2 text-[11px] text-green-600 dark:text-night-300">Any date works, including past months. You can edit or remove an expense at any time.</p>
        <div className="grid grid-cols-2 gap-2">
          <input type="date" className={input} value={form.spent_on} onChange={(e) => setForm({ ...form, spent_on: e.target.value })} aria-label="Date spent" />
          <input className={input} inputMode="decimal" placeholder="Amount ₦" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} aria-label="Amount" />
          <input className={`${input} col-span-2`} list="acct-cats" placeholder="Category" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} aria-label="Category" />
          <datalist id="acct-cats">{(data?.categories ?? []).map((c) => <option key={c} value={c} />)}</datalist>
          <input className={`${input} col-span-2`} placeholder="What was it for?" maxLength={300} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} aria-label="Description" />
        </div>
        <div className="mt-3 flex gap-2">
          <button className={`${btn} flex items-center gap-1`} disabled={!valid || add.isPending} onClick={() => add.mutate()}><Plus className="h-4 w-4" />{editId ? 'Save changes' : 'Add expense'}</button>
          {editId && <button className="rounded-xl bg-gray-100 px-4 py-2 text-sm font-bold dark:bg-night-600 dark:text-white" onClick={() => { setEditId(null); setForm(blank) }}>Cancel</button>}
        </div>
      </div>
      <div className={card}>
        <div className="mb-2 flex justify-between"><p className="text-sm font-extrabold text-green-950 dark:text-white">Expenses in this period</p><b className="text-sm">{money(data?.total_kobo ?? 0)}</b></div>
        {data && data.expenses.length === 0 && <p className="py-4 text-center text-xs text-green-600">No expenses recorded for these dates.</p>}
        {data?.expenses.map((x) => (
          <div key={x.id} className="flex items-center gap-2 border-t border-green-100 py-2 first:border-0 dark:border-night-500">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-green-950 dark:text-white">{x.description}</p>
              <p className="text-[11px] text-green-600 dark:text-night-300">{x.spent_on} · {x.category}</p>
            </div>
            <b className="text-sm">{money(x.amount_kobo)}</b>
            <button aria-label="Edit expense" onClick={() => edit(x)} className="rounded-lg p-1.5 text-green-700 hover:bg-green-100 dark:text-night-200"><Pencil className="h-4 w-4" /></button>
            <button aria-label="Delete expense" onClick={() => { if (window.confirm(`Remove "${x.description}" (${money(x.amount_kobo)})?`)) del.mutate(x.id) }} className="rounded-lg p-1.5 text-red-500 hover:bg-red-50"><Trash2 className="h-4 w-4" /></button>
          </div>
        ))}
      </div>
    </div>
  )
}

function OtherIncome({ period, onChange }: { period: Period; onChange: () => void }) {
  const qc = useQueryClient()
  const { data } = useQuery({
    queryKey: ['acct-income', period.start, period.end],
    queryFn: async () => (await api.get<{ income: Income[]; total_kobo: number; sources: string[] }>('/director/accounting/income', { params: { start: period.start, end: period.end } })).data,
  })
  const blank = { earned_on: ymd(new Date()), source: 'Other business', description: '', amount: '' }
  const [form, setForm] = useState(blank)
  const [editId, setEditId] = useState<string | null>(null)
  const amount = parseAmount(form.amount)
  const valid = !!form.description.trim() && !!form.source.trim() && amount !== null && amount > 0
  const done = () => { qc.invalidateQueries({ queryKey: ['acct-income'] }); onChange(); setForm(blank); setEditId(null) }
  const body = () => ({ earned_on: form.earned_on, source: form.source, description: form.description, amount_naira: amount })
  const add = useMutation({ mutationFn: () => (editId ? api.put(`/director/accounting/income/${editId}`, body()) : api.post('/director/accounting/income', body())), onSuccess: () => { toast.success(editId ? 'Income updated' : 'Income added'); done() }, onError: (e) => toast.error(getErrorMessage(e)) })
  const del = useMutation({ mutationFn: (id: string) => api.delete(`/director/accounting/income/${id}`), onSuccess: () => { toast.success('Income removed'); done() }, onError: (e) => toast.error(getErrorMessage(e)) })
  const edit = (x: Income) => { setEditId(x.id); setForm({ earned_on: x.earned_on, source: x.source, description: x.description, amount: String(x.amount_kobo / 100) }) }
  return (
    <div className="space-y-4">
      <div className={card}>
        <p className="mb-2 text-sm font-extrabold text-green-950 dark:text-white">{editId ? 'Edit income' : 'Add income earned outside the app'}</p>
        <p className="mb-2 text-[11px] text-green-600 dark:text-night-300">For profit from any other business or deal. It is added to your net profit for the date you pick. Any date works, and you can edit or remove an entry at any time.</p>
        <div className="grid grid-cols-2 gap-2">
          <input type="date" className={input} value={form.earned_on} onChange={(e) => setForm({ ...form, earned_on: e.target.value })} aria-label="Date earned" />
          <input className={input} inputMode="decimal" placeholder="Amount made ₦" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} aria-label="Amount" />
          <input className={`${input} col-span-2`} list="acct-income-sources" placeholder="Source (e.g. Other business)" value={form.source} onChange={(e) => setForm({ ...form, source: e.target.value })} aria-label="Source" />
          <datalist id="acct-income-sources">{(data?.sources ?? []).map((c) => <option key={c} value={c} />)}</datalist>
          <input className={`${input} col-span-2`} placeholder="Short description" maxLength={300} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} aria-label="Description" />
        </div>
        <div className="mt-3 flex gap-2">
          <button className={`${btn} flex items-center gap-1`} disabled={!valid || add.isPending} onClick={() => add.mutate()}><Plus className="h-4 w-4" />{editId ? 'Save changes' : 'Add income'}</button>
          {editId && <button className="rounded-xl bg-gray-100 px-4 py-2 text-sm font-bold dark:bg-night-600 dark:text-white" onClick={() => { setEditId(null); setForm(blank) }}>Cancel</button>}
        </div>
      </div>
      <div className={card}>
        <div className="mb-2 flex justify-between"><p className="text-sm font-extrabold text-green-950 dark:text-white">Other income in this period</p><b className="text-sm">{money(data?.total_kobo ?? 0)}</b></div>
        {data && data.income.length === 0 && <p className="py-4 text-center text-xs text-green-600">No outside income recorded for these dates.</p>}
        {data?.income.map((x) => (
          <div key={x.id} className="flex items-center gap-2 border-t border-green-100 py-2 first:border-0 dark:border-night-500">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-green-950 dark:text-white">{x.description}</p>
              <p className="text-[11px] text-green-600 dark:text-night-300">{x.earned_on} · {x.source}</p>
            </div>
            <b className="text-sm">{money(x.amount_kobo)}</b>
            <button aria-label="Edit income" onClick={() => edit(x)} className="rounded-lg p-1.5 text-green-700 hover:bg-green-100 dark:text-night-200"><Pencil className="h-4 w-4" /></button>
            <button aria-label="Delete income" onClick={() => { if (window.confirm(`Remove "${x.description}" (${money(x.amount_kobo)})?`)) del.mutate(x.id) }} className="rounded-lg p-1.5 text-red-500 hover:bg-red-50"><Trash2 className="h-4 w-4" /></button>
          </div>
        ))}
      </div>
    </div>
  )
}

const TREAT_TONE: Record<string, string> = {
  revenue: 'bg-green-100 text-green-800 dark:bg-night-600 dark:text-green-300',
  revenue_on_completion: 'bg-green-100 text-green-800 dark:bg-night-600 dark:text-green-300',
  pass_through: 'bg-blue-100 text-blue-800 dark:bg-night-600 dark:text-blue-300',
  refund: 'bg-amber-100 text-amber-800 dark:bg-night-600 dark:text-amber-300',
  customer_money: 'bg-slate-100 text-slate-700 dark:bg-night-600 dark:text-night-200',
  separate_ledger: 'bg-slate-100 text-slate-700 dark:bg-night-600 dark:text-night-200',
  unmapped: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300',
}
const TREAT_NAME: Record<string, string> = { revenue: 'Income', revenue_on_completion: 'Income when done', pass_through: 'Pass-through', refund: 'Refund', customer_money: "Customers' money", separate_ledger: 'Own ledger', unmapped: 'NOT COUNTED' }

/** Every wallet movement in the period and where the report counts it, so no money can quietly go missing. */
function MoneyTrail({ period }: { period: Period }) {
  const { data, isLoading } = useQuery({
    queryKey: ['acct-trail', period.start, period.end],
    queryFn: async () => (await api.get<Trail>('/director/accounting/money-trail', { params: { start: period.start, end: period.end }, timeout: REPORT_TIMEOUT })).data,
  })
  if (isLoading || !data) return <p className="py-10 text-center text-sm text-green-600">Loading…</p>
  return (
    <div className="space-y-4">
      {data.attention.length > 0 && (
        <div className="flex gap-2 rounded-2xl border border-red-200 bg-red-50 p-3 text-xs text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
          <p><b>{money(data.attention.reduce((t, l) => t + l.total_kobo, 0))}</b> moved in ways the report does not count ({data.attention.map(l => l.label).join(', ')}). Review it and record it as an expense or other income if it is real.</p>
        </div>
      )}
      {data.open_jobs.count > 0 && (
        <div className={card}><p className="text-xs text-green-700 dark:text-night-200"><b>{data.open_jobs.count}</b> service request(s) paid for in this period are still open, holding <b>{money(data.open_jobs.held_kobo)}</b>. It becomes income when a worker completes them, and goes back to the customer if they fail.</p></div>
      )}
      <div className={card}>
        <p className="mb-1 text-sm font-extrabold text-green-950 dark:text-white">Every wallet movement in this period</p>
        <p className="mb-3 text-xs text-green-600 dark:text-night-300">Each line shows how the report treats it. Anything marked NOT COUNTED needs your attention.</p>
        {data.lines.length === 0 ? <p className="py-6 text-center text-sm text-green-600">No wallet movement in this period.</p> : (
          <div className="divide-y divide-green-50 dark:divide-night-600">
            {data.lines.map((l, i) => (
              <div key={i} className="py-2.5">
                <div className="flex items-start justify-between gap-3">
                  <p className="min-w-0 text-sm font-semibold text-green-950 dark:text-white">{l.label}<span className="ml-1.5 text-[11px] font-normal text-green-600 dark:text-night-300">{l.count} × {l.type}</span></p>
                  <p className="flex-shrink-0 text-sm font-extrabold text-green-950 dark:text-white">{money(l.total_kobo)}</p>
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${TREAT_TONE[l.treatment] ?? ''}`}>{TREAT_NAME[l.treatment] ?? l.treatment}</span>
                  <span className="text-[11px] text-green-600 dark:text-night-300">{l.treatment_text}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function Cash() {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['acct-holdings'], queryFn: async () => (await api.get<Holdings>('/director/accounting/holdings')).data })
  const [days, setDays] = useState('')
  useEffect(() => { if (data) setDays(String(data.buffer_days)) }, [data?.buffer_days]) // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    mutationFn: () => api.put('/director/accounting/settings', { buffer_days: Math.max(0, Math.min(365, Math.floor(parseAmount(days) ?? 0))) }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['acct-holdings'] }); toast.success('Saved') },
    onError: (e) => toast.error(getErrorMessage(e)),
  })
  if (!data) return <p className="py-10 text-center text-sm text-green-600">Loading…</p>
  return (
    <div className="space-y-4">
      <div className={card}>
        <p className="mb-1 text-sm font-extrabold text-green-950 dark:text-white">How much the company should hold right now</p>
        <p className="mb-3 text-xs text-green-600 dark:text-night-300">Customer money is not ours: it must stay available. On top of that, keep enough to cover provider costs and expenses for the buffer period.</p>
        <div className="grid grid-cols-2 gap-2">
          <Tile label="Customer & worker wallets" value={money(data.wallet_balances_kobo)} sub="owed to wallet holders" />
          <Tile label="Withdrawals waiting" value={money(data.pending_payouts_kobo)} sub="requested, not yet paid" />
          <Tile label="Jobs being processed" value={money(data.in_progress_jobs_kobo ?? 0)} sub={`${data.in_progress_jobs ?? 0} paid for, not finished: refunded if they fail`} />
          <Tile label="Commissions owed" value={money(data.owed_commissions_kobo ?? 0)} sub="workers and affiliated officers, not yet paid out" />
          <Tile label={`Buffer (${data.buffer_days} days)`} value={money(data.buffer_kobo)} sub={`about ${money(data.avg_daily_outgoings_kobo)} a day (last 30 days)`} />
          <Tile label="Should hold" value={money(data.should_hold_kobo)} tone="text-green-700 dark:text-green-300" sub="total of the above" />
        </div>
      </div>
      <div className={card}>
        <label className="text-xs font-bold text-green-800 dark:text-night-200">Buffer days (how many days of costs and expenses to keep spare)</label>
        <div className="mt-2 flex gap-2">
          <input className={input} inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
          <button className={btn} disabled={parseAmount(days) === null || save.isPending} onClick={() => save.mutate()}>Save</button>
        </div>
        <p className="mt-2 text-[11px] text-green-600 dark:text-night-300">Compare "Should hold" with your real Monnify and bank balances. Profit you can safely take out is shown on the Overview as net profit.</p>
      </div>
    </div>
  )
}
