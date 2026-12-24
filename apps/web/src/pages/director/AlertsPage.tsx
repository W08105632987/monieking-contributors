import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, Bell, CheckCircle2, XCircle, Mail, MessageSquare, Radio, ChevronRight, Send, ShieldCheck } from 'lucide-react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import toast from '@/lib/notify'
import { api, getErrorMessage } from '@/lib/api'
import { cn, formatDateTime } from '@/lib/utils'

interface Alert { id: string; severity: 'info' | 'warning' | 'critical'; category: string; title: string; detail: Record<string, unknown>; occurrences: number
  status: 'open' | 'acknowledged' | 'resolved'; created_at: string; last_seen_at: string; emailed_at: string | null; email_ok: boolean | null; resolved_at: string | null }
interface Channels { email_enabled: boolean; email_transport: string; from: string; reply_to: string | null; recipients: string[]; recipient_count: number; phones: number; sms_configured: boolean
  email_last_ok: string | null; email_last_fail: string | null; email_last_fail_reason: string | null; sms_last_ok: string | null; sms_last_fail: string | null
  heartbeat_configured: boolean; sentry_configured: boolean; problems: string[]; ready: boolean }

const SEV: Record<string, string> = {
  critical: 'bg-red-100 text-red-700 dark:bg-red-500/20 dark:text-red-200', warning: 'bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200', info: 'bg-blue-100 text-blue-700 dark:bg-blue-500/20 dark:text-blue-200' }

export default function DirectorAlertsPage() {
  const nav = useNavigate()
  const qc = useQueryClient()
  const [tab, setTab] = useState<'active' | 'resolved'>('active')

  const { data } = useQuery({ queryKey: ['system-alerts', tab], refetchInterval: 30_000,
    queryFn: async () => (await api.get<{ alerts: Alert[]; active: number; critical: number }>('/system-alerts', { params: { status: tab } })).data })
  const { data: ch } = useQuery({ queryKey: ['system-alerts-status'], queryFn: async () => (await api.get<Channels>('/system-alerts/status')).data })
  const refresh = () => { qc.invalidateQueries({ queryKey: ['system-alerts'] }); qc.invalidateQueries({ queryKey: ['system-alerts-summary'] }); qc.invalidateQueries({ queryKey: ['system-alerts-status'] }) }

  const test = useMutation({
    mutationFn: async (include_sms: boolean) => (await api.post<{ email_sent: boolean; recipients: string[]; email_last_fail_reason: string | null }>('/system-alerts/test', { include_sms })).data,
    onSuccess: (r) => { r.email_sent ? toast.success(`Test email sent to ${r.recipients.join(', ')}`) : toast.error(`Email NOT delivered: ${r.email_last_fail_reason ?? 'unknown reason'}`); refresh() },
    onError: (e) => toast.error(getErrorMessage(e)),
  })

  const emailSwitch = useMutation({
    mutationFn: async (enabled: boolean) => (await api.put<{ email_enabled: boolean }>('/system-alerts/email-switch', { enabled })).data,
    onSuccess: (r) => { toast.success(r.email_enabled ? 'Alert emails are ON' : 'Alert emails are OFF. Alerts still show here.'); refresh() },
    onError: (e) => toast.error(getErrorMessage(e)),
  })

  const row = (label: string, ok: boolean, value: string) => (
    <div className="flex items-start gap-2 py-1.5 text-xs">
      {ok ? <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-green-600" /> : <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-500" />}
      <span className="w-24 shrink-0 font-semibold text-green-800 dark:text-night-100">{label}</span><span className="min-w-0 break-words text-green-600 dark:text-night-200">{value}</span>
    </div>
  )

  return (
    <div className="min-h-dvh flex flex-col bg-green-50 dark:bg-night-800">
      <header className="flex items-center gap-3 px-4 py-3">
        <button onClick={() => nav(-1)} aria-label="Back" className="flex h-9 w-9 items-center justify-center rounded-full border border-green-100 bg-white dark:border-night-500 dark:bg-night-700"><ArrowLeft className="h-4 w-4 text-green-700 dark:text-night-100" /></button>
        <h1 className="text-lg font-extrabold text-green-900 dark:text-white">System alerts</h1>
      </header>
      <div className="flex-1 overflow-y-auto px-4 pb-safe-nav">
        {/* Can the alert system actually reach you? */}
        <div className={cn('mb-4 rounded-2xl border p-4', ch?.ready ? 'border-green-100 bg-white dark:border-night-500 dark:bg-night-700' : 'border-red-300 bg-red-50 dark:border-red-500/50 dark:bg-red-500/10')}>
          <p className="mb-1 flex items-center gap-2 text-sm font-extrabold text-green-900 dark:text-white"><Bell className="h-4 w-4" />How alerts reach you</p>
          {ch && (
            <>
              {/* Director's switch: stops alert EMAILS only. Alerts still appear on this page and critical ones are still texted. */}
              <div className="mb-2 flex items-center justify-between gap-3 rounded-xl bg-green-50 p-3 dark:bg-night-600">
                <div className="min-w-0">
                  <p className="text-xs font-extrabold text-green-900 dark:text-white">Email alerts: {ch.email_enabled ? 'ON' : 'OFF'}</p>
                  <p className="text-[11px] text-green-600 dark:text-night-300">{ch.email_enabled ? 'Alerts are emailed to the recipients below.' : 'No alert emails are sent. Alerts still show on this page, and critical ones are still texted.'}</p>
                </div>
                <button role="switch" aria-checked={ch.email_enabled} aria-label="Email alerts" disabled={emailSwitch.isPending} onClick={() => emailSwitch.mutate(!ch.email_enabled)}
                  className={cn('relative h-7 w-12 shrink-0 rounded-full transition-colors disabled:opacity-50', ch.email_enabled ? 'bg-green-600' : 'bg-gray-300 dark:bg-night-400')}>
                  <span className={cn('absolute top-0.5 h-6 w-6 rounded-full bg-white shadow transition-all', ch.email_enabled ? 'left-[22px]' : 'left-0.5')} />
                </button>
              </div>
              {ch.email_enabled && <>
                {row('Email', ch.email_transport !== 'none', `${ch.email_transport === 'none' ? 'not configured' : ch.email_transport} · from ${ch.from}`)}
                {row('Recipients', ch.recipient_count > 0, ch.recipient_count ? ch.recipients.join(', ') : 'none: set ALERT_EMAIL_TO')}
                {row('Last email', !ch.email_last_fail || (!!ch.email_last_ok && ch.email_last_ok > ch.email_last_fail), ch.email_last_ok ? `worked ${formatDateTime(ch.email_last_ok)}` : 'never sent yet')}
                {ch.email_last_fail_reason && ch.email_last_fail && (!ch.email_last_ok || ch.email_last_fail > ch.email_last_ok) && row('Failure', false, ch.email_last_fail_reason)}
              </>}
              {row('SMS', ch.sms_configured && ch.phones > 0, ch.sms_configured ? `${ch.phones} phone(s) for critical alerts` : 'not configured')}
              {row('Watchdog', ch.heartbeat_configured, ch.heartbeat_configured ? 'external heartbeat on' : 'none: nothing can tell you if the whole server is down')}
              {ch.problems.length > 0 && <ul className="mt-2 list-disc space-y-1 pl-5 text-[11px] text-amber-800 dark:text-amber-200">{ch.problems.map(p => <li key={p}>{p}</li>)}</ul>}
              <div className="mt-3 grid grid-cols-2 gap-2">
                <button disabled={test.isPending} onClick={() => test.mutate(false)} className="flex items-center justify-center gap-1.5 rounded-xl bg-green-900 py-2.5 text-xs font-bold text-white disabled:opacity-50 dark:bg-night-100 dark:text-night-900"><Mail className="h-3.5 w-3.5" />Send test email</button>
                <button disabled={test.isPending} onClick={() => test.mutate(true)} className="flex items-center justify-center gap-1.5 rounded-xl border-2 border-green-200 py-2.5 text-xs font-bold text-green-800 disabled:opacity-50 dark:border-night-500 dark:text-night-100"><MessageSquare className="h-3.5 w-3.5" />Test email + SMS</button>
              </div>
            </>
          )}
        </div>

        <div className="mb-3 flex gap-2">
          {(['active', 'resolved'] as const).map(t => (
            <button key={t} onClick={() => setTab(t)} className={cn('rounded-full border px-4 py-2 text-xs font-bold capitalize', tab === t ? 'border-transparent bg-green-900 text-white dark:bg-night-100 dark:text-night-900' : 'border-green-100 bg-white text-green-700 dark:border-night-500 dark:bg-night-700 dark:text-night-100')}>
              {t}{t === 'active' && data ? ` (${data.active})` : ''}
            </button>
          ))}
        </div>

        {data?.alerts.length === 0 && <p className="py-10 text-center text-sm text-green-500 dark:text-night-300">{tab === 'active' ? 'Nothing is wrong right now.' : 'No resolved alerts yet.'}</p>}
        <FundGuardCard />
        {data?.alerts.map(a => (
          <button key={a.id} onClick={() => nav(`/director/alerts/${a.id}`)}
            className="mb-2.5 flex w-full items-start gap-3 overflow-hidden rounded-2xl border border-green-100 bg-white p-3.5 text-left shadow-card transition-transform active:scale-[0.99] dark:border-night-500 dark:bg-night-700">
            <span className={cn('mt-0.5 rounded-full px-2 py-0.5 text-[10px] font-extrabold uppercase', SEV[a.severity])}>{a.severity}</span>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-bold leading-snug text-green-950 dark:text-white">{a.title}</span>
              <span className="mt-0.5 block text-[11px] text-green-500 dark:text-night-300">
                {a.category} · first {formatDateTime(a.created_at)}{a.occurrences > 1 ? ` · seen ${a.occurrences}×` : ''}{a.status === 'acknowledged' ? ' · being handled' : ''}
              </span>
              <span className="mt-1 block text-[11px] font-bold text-green-700 dark:text-night-100">Open the full explanation</span>
            </span>
            <ChevronRight className="mt-1 h-4 w-4 shrink-0 text-green-400" />
          </button>
        ))}
        <p className="flex items-center gap-1.5 py-4 text-[11px] text-green-400 dark:text-night-400"><Radio className="h-3 w-3" />Refreshes every 30 seconds. <Send className="h-3 w-3" />Recovered problems are resolved automatically.</p>
      </div>
    </div>
  )
}


const GUARD = [
  { key: 'off', label: 'Off', text: 'No automatic checks on how money reaches wallets.' },
  { key: 'alert', label: 'Alert only', text: 'Raise a critical alert when money reaches a wallet with no legitimate source. Nothing is frozen. Recommended while you are watching for false alarms.' },
  { key: 'freeze', label: 'Alert and freeze', text: 'The same, and freeze that wallet at once. The customer sees "frozen due to suspicious events, contact support" with a WhatsApp button. You unfreeze from their page.' },
] as const

/** The automatic protection against money that reaches a wallet without a legitimate source (Monnify, a signed-in director, or an internal move). */
function FundGuardCard() {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['fund-guard'], queryFn: async () => (await api.get<{ mode: string }>('/system-alerts/fund-guard')).data })
  const [ask, setAsk] = useState(false)
  const set = useMutation({
    mutationFn: async (mode: string) => (await api.put('/system-alerts/fund-guard', { mode })).data,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['fund-guard'] }); toast.success('Protection updated'); setAsk(false) },
    onError: (e) => toast.error(getErrorMessage(e)),
  })
  if (!data) return null
  return (
    <div className="mb-4 rounded-2xl border border-green-100 bg-white p-4 shadow-card dark:border-night-500 dark:bg-night-700">
      <div className="flex items-center gap-2"><ShieldCheck className="h-5 w-5 text-green-700 dark:text-night-100" /><p className="text-sm font-extrabold text-green-900 dark:text-white">Automatic wallet protection</p></div>
      <p className="mt-1 text-xs leading-snug text-green-600 dark:text-night-300">Checked every minute, and the moment money is added. Real payments (Monnify, a director funding by hand, commission, cooperative payouts) are never flagged.</p>
      <div className="mt-3 grid grid-cols-3 gap-1.5" role="radiogroup" aria-label="Protection mode">
        {GUARD.map((g) => (
          <button key={g.key} role="radio" aria-checked={data.mode === g.key} disabled={set.isPending}
            onClick={() => (g.key === 'freeze' ? setAsk(true) : set.mutate(g.key))}
            className={cn('rounded-xl px-2 py-2.5 text-xs font-extrabold transition-colors', data.mode === g.key ? 'bg-green-900 text-white dark:bg-copper-400 dark:text-green-950' : 'bg-green-50 text-green-800 dark:bg-night-600 dark:text-night-100')}>{g.label}</button>
        ))}
      </div>
      <p className="mt-2 text-[11px] leading-snug text-green-700 dark:text-night-200">{GUARD.find((g) => g.key === data.mode)?.text}</p>
      {ask && (
        <div className="mt-3 rounded-xl border border-amber-300 bg-amber-50 p-3 dark:border-amber-500/30 dark:bg-amber-500/10">
          <p className="text-xs font-extrabold text-amber-950 dark:text-amber-100">Turn on freezing?</p>
          <p className="mt-1 text-[11px] leading-snug text-amber-900 dark:text-amber-200">A wallet will be frozen the moment unsourced money reaches it. A balance you change by hand in the database also counts. Run on "Alert only" for a few days first and check that every alert is a real problem.</p>
          <div className="mt-2 flex gap-2">
            <button onClick={() => set.mutate('freeze')} className="rounded-full bg-red-600 px-4 py-2 text-xs font-bold text-white active:scale-95">Yes, freeze</button>
            <button onClick={() => setAsk(false)} className="rounded-full border border-amber-400 px-4 py-2 text-xs font-bold text-amber-900 dark:text-amber-200">Not yet</button>
          </div>
        </div>
      )}
    </div>
  )
}
