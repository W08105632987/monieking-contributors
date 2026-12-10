import { useState } from 'react'
import { Check, Copy, FastForward, Landmark, RotateCcw, ShieldCheck } from 'lucide-react'
import { formatNaira } from '@/lib/utils'
import { useAuthStore } from '@/store/auth.store'
import { uploadDocument } from '@/lib/uploadDocument'
import toast from '@/lib/notify'
import { api, getErrorMessage } from '@/lib/api'
import { bpsText, post, put, useGAction, useGQ } from '../api'
import { ActionSheet, BigButton, Card, Empty, Field, GroupsPage, MoneyInput, MoreButton, Pill, SectionTitle, Sheet, Skel, Stat, Tabs, dShort, inputCls, toKobo, useCap } from '../ui'

const A = '/groups-admin'
type Tab = 'queue' | 'treasury' | 'settings' | 'freezes' | 'roles' | 'pilot'

/** MonieKing's side of Groups: approve and pay withdrawals, move and prove the money, change the rules, freeze a group. */
export default function StaffGroupsPage() {
  const [tab, setTab] = useState<Tab>('queue')
  const [live, setLive] = useState(false)
  const { data: me } = useGQ<{ system_role: string; finance_roles: string[] }>('me', `${A}/me`)
  const { data: q } = useGQ<any>('queue', `${A}/queue`)
  const open = q ? ['awaiting_director_approval', 'ready_to_claim', 'processing', 'open_disputes', 'limit_exceptions', 'accounts_to_verify', 'transfers_to_confirm', 'adjustments_to_approve', 'flags'].reduce((n, k) => n + (q[k]?.length ?? 0), 0) : 0
  return (
    <GroupsPage title="Groups: MonieKing desk" subtitle={me ? `${me.system_role}${me.finance_roles.length ? ' · ' + me.finance_roles.map((r) => r.replace('_', ' ')).join(', ') : ''}` : undefined} back="/director/dashboard">
      <Tabs tabs={[{ key: 'queue', label: 'To do', badge: open }, { key: 'treasury', label: 'Money' }, { key: 'settings', label: 'Rules' }, { key: 'freezes', label: 'Freezes' }, ...(me?.system_role === 'director' ? [{ key: 'roles' as const, label: 'Roles' }, { key: 'pilot' as const, label: 'Pilot' }] : [])]} value={tab} onChange={setTab} />
      {(tab === 'queue' || tab === 'treasury') && <label className="mb-3 flex items-center gap-2 text-xs font-bold text-green-800 dark:text-night-100"><input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} />Show real money (off = test money)</label>}
      {tab === 'queue' && <Queue q={q} me={me} />}
      {tab === 'treasury' && <Treasury live={live} />}
      {tab === 'settings' && <Settings director={me?.system_role === 'director'} />}
      {tab === 'freezes' && <Freezes />}
      {tab === 'roles' && <Roles />}
      {tab === 'pilot' && <Pilot />}
    </GroupsPage>
  )
}

/* ───────────── finance roles: which director may do which money job in Groups ───────────── */
const FINANCE_ROLES: { key: string; label: string; what: string }[] = [
  { key: 'finance_officer', label: 'Finance Officer', what: 'Moves group money between Monnify and the bank, verifies members\' payout accounts, proposes corrections and settles MonieKing\'s withdrawal charges.' },
  { key: 'finance_supervisor', label: 'Finance Supervisor', what: 'The second pair of eyes: approves corrections, bank accounts and fee settlements, resolves disputes, reassigns claimed withdrawals and closes the day.' },
  { key: 'accountant', label: 'Accountant', what: 'Records the bank-balance check, proposes corrections and closes the day.' },
  { key: 'risk_officer', label: 'Risk Officer', what: 'Gives second-level approval on payout accounts, resolves disputes and approves withdrawal-limit exceptions.' },
]

function Roles() {
  const { data: dirs } = useGQ<{ directors: { id: string; name: string }[] }>('role-directors', `${A}/directors`)
  const { data } = useGQ<{ roles: { user_id: string; name: string; role: string }[] }>('roles', `${A}/staff-roles`)
  const [removing, setRemoving] = useState<null | { id: string; name: string; role: string; label: string }>(null)
  const grant = useGAction((v: { id: string; role: string }) => post(`${A}/staff-roles`, { user_id: v.id, role: v.role }), { success: 'Role given' })
  const revoke = useGAction((v: { id: string; role: string }) => api.delete(`${A}/staff-roles/${v.id}/${v.role}`), { success: 'Role removed', onSuccess: () => setRemoving(null) })
  const has = (id: string, role: string) => (data?.roles ?? []).some((r) => r.user_id === id && r.role === role)
  return (
    <div className="space-y-2 pb-6">
      <p className="text-xs text-green-700 dark:text-night-200">Directors can already approve and pay group withdrawals. These four finance roles split the money work between different people, so no one person can move money and also approve it. Tap a role to give it to a director; tap again to take it away. Every change is recorded.</p>
      {!dirs || !data ? <Skel h="h-40" /> : !dirs.directors.length ? <Empty icon={<span className="text-2xl">👤</span>} title="No directors" text="There are no director accounts to give roles to." /> : dirs.directors.map((d) => (
        <Card key={d.id} className="!p-3">
          <p className="mb-2 text-sm font-extrabold text-green-900 dark:text-white">{d.name}</p>
          <div className="flex flex-wrap gap-2">
            {FINANCE_ROLES.map((r) => {
              const on = has(d.id, r.key)
              return (
                <button key={r.key} type="button" aria-pressed={on} disabled={grant.isPending || revoke.isPending}
                  onClick={() => (on ? setRemoving({ id: d.id, name: d.name, role: r.key, label: r.label }) : grant.mutate({ id: d.id, role: r.key }))}
                  className={`rounded-full border px-3 py-1 text-xs font-bold transition disabled:opacity-50 ${on ? 'border-green-700 bg-green-700 text-white' : 'border-green-300 text-green-800 dark:border-night-500 dark:text-night-100'}`}>
                  {on ? '✓ ' : '+ '}{r.label}
                </button>
              )
            })}
          </div>
        </Card>))}
      <SectionTitle>What each role does</SectionTitle>
      {FINANCE_ROLES.map((r) => (
        <Card key={r.key} className="!p-3"><p className="text-sm font-extrabold text-green-900 dark:text-white">{r.label}</p><p className="mt-0.5 text-[11px] text-green-600 dark:text-night-200">{r.what}</p></Card>))}
      <Sheet open={!!removing} onClose={() => setRemoving(null)} title="Take this role away?">
        {removing && <div className="space-y-3">
          <p className="text-sm text-green-800 dark:text-night-100"><b>{removing.name}</b> will no longer be a <b>{removing.label}</b>. Anything already waiting for them in that role stays in the queue.</p>
          <BigButton loading={revoke.isPending} onClick={() => revoke.mutate({ id: removing.id, role: removing.role })}>Yes, take it away</BigButton>
        </div>}
      </Sheet>
    </div>
  )
}

/* ───────────── pilot testers: only these customers may create groups while 'Pilot only' is on ───────────── */
function Pilot() {
  const { data } = useGQ<{ users: { user_id: string; name: string; phone: string }[] }>('pilot', `${A}/pilot-users`)
  const [q, setQ] = useState('')
  const { data: found } = useGQ<{ users: { user_id: string; name: string; phone: string }[] }>('pilot-find', `${A}/pilot-users/search`, { q: q.trim() }, q.trim().length >= 2)
  const add = useGAction((id: string) => post(`${A}/pilot-users`, { user_id: id }), { success: 'Added to the pilot', onSuccess: () => setQ('') })
  const remove = useGAction((id: string) => api.delete(`${A}/pilot-users/${id}`), { success: 'Removed from the pilot' })
  const onList = new Set((data?.users ?? []).map((u) => u.user_id))
  return (
    <div className="space-y-2 pb-6">
      <p className="text-xs text-green-700 dark:text-night-200">While the pilot is on, only the people below can create a group. Everyone else can still join a group they are invited to. Turn the pilot off under Rules, "Pilot only".</p>
      <Field label="Find a customer to add"><input value={q} onChange={(e) => setQ(e.target.value)} className={inputCls} placeholder="Name or phone number" /></Field>
      {found?.users.map((u) => (
        <Card key={u.user_id} className="!p-3"><div className="flex items-center justify-between gap-2"><div className="min-w-0"><p className="truncate text-sm font-extrabold">{u.name}</p><p className="text-[11px] text-green-600">{u.phone}</p></div>
          {onList.has(u.user_id) ? <Pill tone="green">On the list</Pill> : <button className="rounded-full bg-green-700 px-3 py-1 text-xs font-bold text-white" disabled={add.isPending} onClick={() => add.mutate(u.user_id)}>Add</button>}</div></Card>))}
      {q.trim().length >= 2 && found && !found.users.length && <p className="text-xs text-green-600">No customer matches that.</p>}
      <SectionTitle>Pilot testers{data ? ` (${data.users.length})` : ''}</SectionTitle>
      {!data ? <Skel /> : !data.users.length ? <Empty icon={<span className="text-2xl">👥</span>} title="Nobody yet" text="Search above and add the customers who should test Groups." /> : data.users.map((u) => (
        <Card key={u.user_id} className="!p-3"><div className="flex items-center justify-between gap-2"><div className="min-w-0"><p className="truncate text-sm font-extrabold">{u.name}</p><p className="text-[11px] text-green-600">{u.phone}</p></div>
          <button className="rounded-full border border-red-300 px-3 py-1 text-xs font-bold text-red-700" disabled={remove.isPending} onClick={() => remove.mutate(u.user_id)}>Remove</button></div></Card>))}
      <PracticeTools />
    </div>
  )
}

/* ───────────── practice tools: move the clock and clear the practice data (test money only, refuses when anything is real) ───────────── */
function PracticeTools() {
  const { data: st } = useGQ<any>('pilot-tools', `${A}/pilot-tools`)
  const [days, setDays] = useState(7)
  const [txt, setTxt] = useState('')
  const adv = useGAction((d: number) => post(`${A}/pilot-tools/advance`, { days: d }), {
    onSuccess: (r: any) => toast.success(`Clock moved. It is now ${r.practice_date}. ${r.jobs?.reminders ?? 0} reminder(s), ${r.jobs?.auto_paid ?? 0} automatic payment(s).`),
  })
  const reset = useGAction(() => post(`${A}/pilot-tools/reset`, { confirm: txt }), { success: 'Practice data cleared', onSuccess: () => setTxt('') })
  if (!st) return <Skel />
  if (!st.available) return (
    <Card><p className="font-extrabold text-green-900 dark:text-white">Practice tools are locked</p>
      <p className="mt-1 text-sm text-green-700 dark:text-night-200">They only work while every group uses test money. {(st.blocked_because ?? []).join(' ')}</p></Card>
  )
  return (
    <div className="space-y-3">
      <SectionTitle>Practice tools (test money only)</SectionTitle>
      <Card>
        <p className="font-extrabold text-green-900 dark:text-white">Time travel</p>
        <p className="mt-1 text-sm text-green-700 dark:text-night-200">Move the Groups clock forward to test due dates, late payments, reminders and automatic payments. It affects every tester. Today in Groups: <b>{st.practice_date}</b> ({st.offset_days} day{st.offset_days === 1 ? '' : 's'} ahead).</p>
        <div className="mt-3 flex flex-wrap gap-2">{[1, 7, 14, 30, 90].map((d) => <button key={d} onClick={() => setDays(d)} className={`rounded-full px-3 py-1.5 text-sm font-bold ${days === d ? 'bg-green-700 text-white' : 'border border-green-200 text-green-800 dark:border-night-400 dark:text-night-100'}`}>+{d}d</button>)}</div>
        <div className="mt-3"><BigButton tone="amber" loading={adv.isPending} onClick={() => adv.mutate(days)}><FastForward className="h-4 w-4" />Move forward {days} day{days > 1 ? 's' : ''}</BigButton></div>
        <p className="mt-2 text-[11px] text-green-600 dark:text-night-300">The clock only moves forward. Clearing the practice data puts it back to today.</p>
      </Card>
      <Card>
        <p className="font-extrabold text-green-900 dark:text-white">Clear all practice data</p>
        <p className="mt-1 text-sm text-green-700 dark:text-night-200">Deletes every practice group and everything inside them: members, plans, payments, withdrawals, ledgers and notes ({st.counts.groups} group{st.counts.groups === 1 ? '' : 's'}, {st.counts.members} member{st.counts.members === 1 ? '' : 's'} now). The rules, the pilot tester list, staff roles and SMS choices are kept. It refuses if any real money exists.</p>
        <input value={txt} onChange={(e) => setTxt(e.target.value)} placeholder="Type RESET" className="mt-3 w-full rounded-xl border border-green-200 bg-white px-3 py-3 text-sm dark:border-night-400 dark:bg-night-800 dark:text-white" />
        <div className="mt-2"><BigButton tone="red" disabled={txt !== 'RESET'} loading={reset.isPending} onClick={() => reset.mutate(undefined)}><RotateCcw className="h-4 w-4" />Clear everything</BigButton></div>
      </Card>
    </div>
  )
}

/* ───────────── a tiny sheet that asks for a reason ───────────── */
function ReasonSheet({ title, open, onClose, onSend, busy, label = 'Reason', danger }: { title: string; open: boolean; onClose: () => void; onSend: (r: string) => void; busy?: boolean; label?: string; danger?: boolean }) {
  const [r, setR] = useState('')
  return (<Sheet open={open} onClose={onClose} title={title}><div className="space-y-3"><Field label={label}><textarea value={r} onChange={(e) => setR(e.target.value)} rows={3} className={inputCls} /></Field>
    <BigButton tone={danger ? 'red' : 'green'} disabled={r.trim().length < 3} loading={busy} onClick={() => onSend(r)}>Send</BigButton></div></Sheet>)
}

function Row({ k, v }: { k: string; v: React.ReactNode }) { return <div className="flex justify-between gap-3 text-xs"><span className="text-green-600 dark:text-night-200">{k}</span><b className="text-right text-green-900 dark:text-white">{v}</b></div> }

/* ───────────── the to-do queue ───────────── */
function Queue({ q, me }: { q: any; me?: { system_role: string; finance_roles: string[] } }) {
  const user = useAuthStore((s) => s.user)
  const director = me?.system_role === 'director'
  const supervisor = !!me && (me.finance_roles.includes('finance_supervisor') || me.finance_roles.includes('risk_officer') || director)
  const [rej, setRej] = useState<any>(null)
  const [pay, setPay] = useState<any>(null)
  const [reassign, setReassign] = useState<any>(null)
  const [resolve, setResolve] = useState<any>(null)
  const [exc, setExc] = useState<any>(null)
  const [acct, setAcct] = useState<any>(null)
  const [ask, setAsk] = useState<null | { kind: 'approve' | 'claim' | 'wallet'; w: any }>(null)
  const dec = useGAction((v: { id: string; approve: boolean; reason?: string }) => post(`${A}/withdrawals/${v.id}/director-decision`, { approve: v.approve, reason: v.reason }), { success: 'Recorded', onSuccess: () => { setRej(null); setAsk(null) } })
  const claim = useGAction((id: string) => post(`${A}/withdrawals/${id}/claim`), { success: 'You now own this request. Nothing has been paid yet.', onSuccess: () => setAsk(null) })
  const wallet = useGAction((id: string) => post(`${A}/withdrawals/${id}/pay-wallet`, {}), { success: 'Paid into the wallet', onSuccess: () => setAsk(null) })
  const exd = useGAction((v: { id: string; approve: boolean; reason: string }) => post(`${A}/exceptions/${v.id}/decision`, v), { success: 'Recorded', onSuccess: () => setExc(null) })
  const sweepC = useGAction((v: { id: string; received: boolean }) => post(`${A}/treasury/sweeps/${v.id}/confirm`, { received: v.received }), { success: 'Recorded', onSuccess: () => setAsk2(null) })
  const flag = useGAction((id: string) => post(`${A}/flags/${id}/review`), { success: 'Marked reviewed', onSuccess: () => setAsk2(null) })
  const adj = useGAction((v: { id: string; approve: boolean; reason: string }) => post(`${A}/adjustments/${v.id}/decision`, v), { success: 'Recorded', onSuccess: () => { setAsk2(null); setWhy('') } })
  const [ask2, setAsk2] = useState<null | { kind: 'adj' | 'sweep' | 'flag'; item: any; yes?: boolean }>(null)
  const [why, setWhy] = useState('')
  if (!q) return <Skel h="h-40" />
  const W = (w: any, actions: React.ReactNode) => (
    <Card key={w.id} className="!p-3"><div className="flex items-start justify-between gap-2"><div className="min-w-0"><p className="text-[11px] font-semibold text-green-500">{w.group} · {w.ref_no}</p><p className="text-lg font-extrabold text-green-900 dark:text-white">{formatNaira(w.amount_kobo)}</p><p className="truncate text-xs text-green-700 dark:text-night-200">{w.purpose}</p></div>
      <Pill tone={w.is_test ? 'amber' : 'green'}>{w.is_test ? 'Test' : 'Real'}</Pill></div>
      <p className="mt-1 text-[11px] text-green-700 dark:text-night-200">Charge {bpsText(w.fee_bps)} {formatNaira(w.fee_kobo)} · pay {formatNaira(w.net_kobo)}{w.beneficiary ? ` → ${w.beneficiary.account_name}, ${w.beneficiary.bank_name} ${w.beneficiary.account_masked}` : w.destination === 'wallet' ? ' → member wallet' : ''}</p>
      {w.exception_status === 'pending' && <p className="mt-1 text-[11px] font-bold text-amber-700">Above the daily limit: needs an exception first.</p>}
      <div className="mt-2 flex flex-wrap gap-2">{actions}</div></Card>)
  const btn = (label: string, on: () => void, tone: 'g' | 'r' | 'o' = 'g') => <button key={label} onClick={on} className={`rounded-full px-4 py-1.5 text-xs font-extrabold ${tone === 'g' ? 'bg-green-700 text-white' : tone === 'r' ? 'border border-red-300 text-red-700' : 'border border-green-300 text-green-800'}`}>{label}</button>
  const none = !['awaiting_director_approval', 'ready_to_claim', 'processing', 'open_disputes', 'limit_exceptions', 'accounts_to_verify', 'transfers_to_confirm', 'adjustments_to_approve', 'flags'].some((k) => q[k]?.length)
  return (
    <div className="space-y-2 pb-6">
      {none && <Empty icon={<span className="text-2xl">✓</span>} title="Nothing waiting" text="Approvals, payments to record, accounts to check and disputes will appear here." />}
      {!!q.awaiting_director_approval.length && <SectionTitle>Waiting for a director</SectionTitle>}
      <Capped items={q.awaiting_director_approval} render={(w: any) => W(w, director ? [btn('Review', () => setAsk({ kind: 'approve', w })), btn('Reject', () => setRej(w), 'r')] : <span className="text-[11px] text-green-600">Directors only</span>)} />
      {!!q.ready_to_claim.length && <SectionTitle>Approved: ready to be claimed</SectionTitle>}
      <Capped items={q.ready_to_claim} render={(w: any) => W(w, director ? (w.destination === 'wallet' ? btn('Pay into wallet', () => setAsk({ kind: 'wallet', w })) : btn('Claim it', () => setAsk({ kind: 'claim', w }))) : null)} />
      {!!q.processing.length && <SectionTitle>Being paid</SectionTitle>}
      <Capped items={q.processing} render={(w: any) => W(w, [w.claimed_by === user?.id ? btn('Record the payment', () => setPay(w)) : <span key="o" className="text-[11px] text-green-600">Owned by another director</span>, supervisor && btn('Reassign', () => setReassign(w), 'o')])} />
      {!!q.awaiting_group_confirmation.length && <SectionTitle>Paid: waiting for the group to confirm</SectionTitle>}
      <Capped items={q.awaiting_group_confirmation} render={(w: any) => W(w, <span className="text-[11px] text-green-600">Ref {w.bank_reference}</span>)} />
      {!!q.limit_exceptions.length && <SectionTitle>Limit exceptions</SectionTitle>}
      <Capped items={q.limit_exceptions} render={(e: any) => <Card key={e.id} className="!p-3"><p className="text-xs">Day total would be <b>{formatNaira(e.total_requested_kobo)}</b> against a limit of {formatNaira(e.limit_kobo)}.</p><div className="mt-2 flex gap-2">{btn('Approve', () => setExc({ ...e, approve: true }))}{btn('Decline', () => setExc({ ...e, approve: false }), 'r')}</div></Card>} />
      {!!q.open_disputes.length && <SectionTitle>Disputes</SectionTitle>}
      <Capped items={q.open_disputes} render={(d: any) => <Card key={d.id} className="!p-3"><p className="text-xs text-red-700">{d.reason}</p><div className="mt-2">{btn('Resolve', () => setResolve(d))}</div></Card>} />
      {!!q.accounts_to_verify.length && <SectionTitle>Payout accounts to check</SectionTitle>}
      <Capped items={q.accounts_to_verify} render={(b: any) => <Card key={b.id} className="!p-3"><p className="text-sm font-extrabold">{b.account_name}</p><p className="text-xs text-green-700">{b.group} · {b.bank_name} {b.account_masked} · {b.kind.replace('_', ' ')}</p><p className={`text-[11px] font-bold ${b.name_match ? 'text-green-700' : 'text-red-700'}`}>{b.name_match ? 'Bank name matches' : 'Bank name does NOT match'}</p><div className="mt-2">{btn(b.status === 'pending_review' ? 'Check it' : 'Second approval', () => setAcct(b))}</div></Card>} />
      {!!q.transfers_to_confirm.length && <SectionTitle>Transfers to confirm (someone else recorded them)</SectionTitle>}
      <Capped items={q.transfers_to_confirm} render={(s: any) => <Card key={s.id} className="!p-3"><p className="text-sm font-extrabold">{formatNaira(s.amount_kobo)} {s.direction === 'to_bank' ? 'Monnify → bank' : 'bank → Monnify'}</p><p className="text-xs text-green-700">Ref {s.reference} · {s.transfer_date}</p><div className="mt-2 flex gap-2">{s.recorded_by !== user?.id ? [btn('It arrived', () => setAsk2({ kind: 'sweep', item: s, yes: true })), btn('It did not', () => setAsk2({ kind: 'sweep', item: s, yes: false }), 'r')] : <span className="text-[11px] text-green-600">A different person must confirm</span>}</div></Card>} />
      {!!q.adjustments_to_approve.length && <SectionTitle>Corrections to approve</SectionTitle>}
      <Capped items={q.adjustments_to_approve} render={(a: any) => <Card key={a.id} className="!p-3"><p className="text-sm font-extrabold">{formatNaira(a.delta_kobo)}</p><p className="text-xs text-green-700">{a.reason}</p><div className="mt-2 flex gap-2">{btn('Approve', () => { setWhy(''); setAsk2({ kind: 'adj', item: a, yes: true }) })}{btn('Reject', () => { setWhy(''); setAsk2({ kind: 'adj', item: a, yes: false }) }, 'r')}</div></Card>} />
      {!!q.flags.length && <SectionTitle>Flags</SectionTitle>}
      <Capped items={q.flags} render={(f: any) => <Card key={f.id} className="!p-3"><p className="text-xs font-extrabold">{f.kind.replace(/_/g, ' ')}</p><p className="text-[11px] text-green-700 break-all">{JSON.stringify(f.detail)}</p><div className="mt-2">{btn('Mark reviewed', () => setAsk2({ kind: 'flag', item: f }), 'o')}</div></Card>} />

      <ReasonSheet title="Reject this request" open={!!rej} onClose={() => setRej(null)} busy={dec.isPending} danger onSend={(r) => dec.mutate({ id: rej.id, approve: false, reason: r })} />
      <ReasonSheet title={exc?.approve ? 'Approve the exception' : 'Decline the exception'} open={!!exc} onClose={() => setExc(null)} busy={exd.isPending} danger={!exc?.approve} onSend={(r) => exd.mutate({ id: exc.id, approve: exc.approve, reason: r })} />
      <ActionSheet open={ask2?.kind === 'adj'} onClose={() => setAsk2(null)} title={ask2?.yes ? 'Approve this correction?' : 'Reject this correction?'} tone={ask2?.yes ? 'green' : 'red'}
        confirm={ask2?.yes ? 'Approve correction' : 'Reject correction'} busy={adj.isPending} error={adj.error} disabled={why.trim().length < 3}
        intro={ask2 && <>A correction of <b>{formatNaira(ask2.item.delta_kobo)}</b>: “{ask2.item.reason}”. Your reason is saved with the decision.</>}
        onConfirm={() => ask2 && adj.mutate({ id: ask2.item.id, approve: !!ask2.yes, reason: why.trim() })}>
        <Field label="Your reason"><textarea value={why} onChange={(e) => setWhy(e.target.value)} rows={3} className={inputCls} /></Field>
      </ActionSheet>
      <ActionSheet open={ask2?.kind === 'sweep'} onClose={() => setAsk2(null)} title={ask2?.yes ? 'Did the money arrive?' : 'Report: it did not arrive'} tone={ask2?.yes ? 'green' : 'red'}
        confirm={ask2?.yes ? 'Yes, it arrived' : 'It did not arrive'} busy={sweepC.isPending} error={sweepC.error}
        intro={ask2 && <>{formatNaira(ask2.item.amount_kobo)} {ask2.item.direction === 'to_bank' ? 'from Monnify to the bank' : 'from the bank to Monnify'} (ref {ask2.item.reference}). Check the bank or Monnify statement before you answer.</>}
        onConfirm={() => ask2 && sweepC.mutate({ id: ask2.item.id, received: !!ask2.yes })} />
      <ActionSheet open={ask2?.kind === 'flag'} onClose={() => setAsk2(null)} title="Mark this flag reviewed?" confirm="Mark reviewed" busy={flag.isPending} error={flag.error}
        intro="This tells the other directors you have looked at it. It does not change any money." onConfirm={() => ask2 && flag.mutate(ask2.item.id)} />
      <ActionSheet open={ask?.kind === 'approve'} onClose={() => setAsk(null)} title="Approve this payout?" confirm="Yes, approve" busy={dec.isPending} error={dec.error}
        intro={ask && <>Approve <b>{formatNaira(ask.w.amount_kobo)}</b> for {ask.w.group} ({ask.w.purpose}). It then becomes ready for a director to claim and pay. You will be asked for your PIN.</>} onConfirm={() => ask && dec.mutate({ id: ask.w.id, approve: true })} />
      <ActionSheet open={ask?.kind === 'claim'} onClose={() => setAsk(null)} title="Claim this request?" confirm="Yes, claim it" busy={claim.isPending} error={claim.error}
        intro={ask && <>Claiming makes you the director responsible for paying <b>{formatNaira(ask.w.net_kobo)}</b> to {ask.w.beneficiary?.account_name ?? 'the account'}. Nothing is paid yet; you record the bank payment next. If the Cooperative bank balance recorded in the app cannot cover it, the app will say so here.</>} onConfirm={() => ask && claim.mutate(ask.w.id)} />
      <ActionSheet open={ask?.kind === 'wallet'} onClose={() => setAsk(null)} title="Pay into the member's wallet?" confirm="Pay now" busy={wallet.isPending} error={wallet.error}
        intro={ask && <>This moves <b>{formatNaira(ask.w.net_kobo)}</b> into the member's wallet straight away. You will be asked for your PIN.</>} onConfirm={() => ask && wallet.mutate(ask.w.id)} />
      <PaidSheet w={pay} onClose={() => setPay(null)} />
      <ReassignSheet w={reassign} onClose={() => setReassign(null)} />
      <ResolveSheet d={resolve} onClose={() => setResolve(null)} />
      <AccountReview b={acct} onClose={() => setAcct(null)} />
    </div>
  )
}

function Capped({ items, render }: { items: any[]; render: (x: any) => React.ReactNode }) {
  const cap = useCap(items.length, 10)
  return <>{items.slice(0, cap.shown).map(render)}<MoreButton cap={cap} /></>
}

function PaidSheet({ w, onClose }: { w: any; onClose: () => void }) {
  const { data: dirs } = useGQ<{ directors: { id: string; name: string }[] }>('dirs', `${A}/directors`, undefined, !!w)
  const [f, setF] = useState({ ref: '', details: '', proof: '', init: '', appr: '' })
  const [busy, setBusy] = useState(false)
  const go = useGAction(() => post(`${A}/withdrawals/${w.id}/paid`, { bank_reference: f.ref, payment_details: f.details, proof_ref: f.proof, transfer_initiator_id: f.init, transfer_approver_id: f.appr }), { success: 'Recorded. The group has been asked to confirm.', onSuccess: onClose })
  const up = async (fl: FileList | null) => { if (!fl?.[0]) return; setBusy(true); try { setF({ ...f, proof: await uploadDocument(fl[0]) }) } catch { toast.error('Could not upload that file') } finally { setBusy(false) } }
  const [showAcct, setShowAcct] = useState(false)
  return (
    <>
    <Sheet open={!!w} onClose={onClose} title="Record the bank payment">
      {w && <div className="space-y-3">
        <p className="text-xs text-green-700 dark:text-night-200">Pay <b>{formatNaira(w.net_kobo)}</b> to {w.beneficiary?.account_name} ({w.beneficiary?.bank_name} {w.beneficiary?.account_masked}) through the Cooperative's banking channel first. Then record it here.</p>
        <button type="button" onClick={() => setShowAcct(true)} className="flex w-full items-center justify-center gap-2 rounded-2xl border-2 border-green-700 py-2.5 text-sm font-extrabold text-green-800 transition active:scale-[0.99] dark:border-green-400 dark:text-green-300"><Landmark className="h-4 w-4" />See payout details</button>
        <Field label="Bank transfer reference"><input value={f.ref} onChange={(e) => setF({ ...f, ref: e.target.value })} className={inputCls} /></Field>
        <Field label="Payment details"><input value={f.details} onChange={(e) => setF({ ...f, details: e.target.value })} className={inputCls} placeholder="Bank, date, time" /></Field>
        <Field label="Transfer receipt" hint="Required. No receipt, no payment."><input type="file" accept="image/*,application/pdf" onChange={(e) => up(e.target.files)} className="text-xs" />{busy && <span className="text-[11px]">Uploading…</span>}{f.proof && <span className="text-[11px] text-green-700">Attached ✓</span>}</Field>
        <Field label="Director who started the transfer"><select value={f.init} onChange={(e) => setF({ ...f, init: e.target.value })} className={inputCls}><option value="">Choose</option>{dirs?.directors.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
        <Field label="Second director who approved it at the bank"><select value={f.appr} onChange={(e) => setF({ ...f, appr: e.target.value })} className={inputCls}><option value="">Choose</option>{dirs?.directors.filter((d) => d.id !== f.init).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
        <BigButton loading={go.isPending} disabled={!f.ref.trim() || !f.proof || !f.init || !f.appr} onClick={() => go.mutate(undefined)}>Mark as paid</BigButton></div>}
    </Sheet>
    <PayoutDetailsSheet w={w} open={showAcct && !!w} onClose={() => setShowAcct(false)} />
    </>
  )
}

/** The real account to send the money to. Only the director who claimed the payment can open it, and each look is recorded on the server. */
function PayoutDetailsSheet({ w, open, onClose }: { w: any; open: boolean; onClose: () => void }) {
  const { data, error, isLoading } = useGQ<{ ref_no: string; amount_kobo: number; bank_name: string; account_number: string; account_name: string; name_match: boolean }>(
    'payout-account', `${A}/withdrawals/${w?.id}/payout-account`, undefined, open && !!w)
  const [copied, setCopied] = useState<string | null>(null)
  const copy = async (key: string, text: string, label: string) => {
    try { await navigator.clipboard.writeText(text) } catch { toast.error('Could not copy. Press and hold the number to copy it.'); return }
    setCopied(key); toast.success(`${label} copied`)
    setTimeout(() => setCopied((c) => (c === key ? null : c)), 1800)
  }
  const copyBtn = (key: string, text: string, label: string) => (
    <button type="button" aria-label={`Copy ${label.toLowerCase()}`} onClick={() => copy(key, text, label)}
      className={`flex h-9 shrink-0 items-center gap-1.5 rounded-full px-3 text-xs font-extrabold transition active:scale-95 ${copied === key ? 'bg-green-600 text-white' : 'bg-white/15 text-white hover:bg-white/25'}`}>
      {copied === key ? <><Check className="h-3.5 w-3.5" />Copied</> : <><Copy className="h-3.5 w-3.5" />Copy</>}
    </button>)
  const spaced = (n: string) => n.replace(/(\d{4})(?=\d)/g, '$1 ')
  return (
    <Sheet open={open} onClose={onClose} title="Payout account" top>
      {isLoading ? <Skel h="h-48" /> : error ? (
        <p role="alert" className="py-6 text-center text-sm font-semibold text-red-600">{getErrorMessage(error)}</p>
      ) : data && (
        <div className="space-y-4">
          <div className="overflow-hidden rounded-3xl bg-gradient-to-br from-green-800 via-green-700 to-green-900 p-5 text-white shadow-lg">
            <div className="flex items-center gap-3">
              <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-white/15"><Landmark className="h-5 w-5" /></span>
              <div className="min-w-0"><p className="text-[11px] font-bold uppercase tracking-wider text-green-200">Bank</p><p className="truncate text-lg font-extrabold">{data.bank_name}</p></div>
            </div>
            <div className="mt-5">
              <p className="text-[11px] font-bold uppercase tracking-wider text-green-200">Account number</p>
              <div className="mt-1 flex items-center justify-between gap-3">
                <p className="select-all font-mono text-[26px] font-extrabold leading-none tracking-wider">{spaced(data.account_number)}</p>
                {copyBtn('number', data.account_number, 'Account number')}
              </div>
            </div>
            <div className="mt-5 border-t border-white/15 pt-4">
              <p className="text-[11px] font-bold uppercase tracking-wider text-green-200">Account name</p>
              <div className="mt-1 flex items-center justify-between gap-3">
                <p className="text-base font-extrabold leading-snug">{data.account_name}</p>
                {copyBtn('name', data.account_name, 'Account name')}
              </div>
            </div>
          </div>
          <div className="flex items-center justify-between rounded-2xl bg-green-50 px-4 py-3 dark:bg-night-600">
            <span className="text-xs font-bold text-green-700 dark:text-night-200">Amount to send · {data.ref_no}</span>
            <b className="text-base text-green-900 dark:text-white">{formatNaira(data.amount_kobo)}</b>
          </div>
          <p className={`flex items-start gap-2 text-xs font-semibold ${data.name_match ? 'text-green-700 dark:text-green-300' : 'text-red-700'}`}>
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />{data.name_match ? 'The bank confirmed this account name when it was added.' : 'The bank\'s name did not match when this account was added. Check carefully before you pay.'}
          </p>
          <p className="text-[11px] text-green-600 dark:text-night-300">Only you can see this because you claimed the payment. Each time it is opened, it is recorded.</p>
        </div>
      )}
    </Sheet>
  )
}

function ReassignSheet({ w, onClose }: { w: any; onClose: () => void }) {
  const { data: dirs } = useGQ<{ directors: { id: string; name: string }[] }>('dirs', `${A}/directors`, undefined, !!w)
  const [to, setTo] = useState('')
  const [why, setWhy] = useState('')
  const go = useGAction(() => post(`${A}/withdrawals/${w.id}/reassign`, { new_director_id: to, reason: why }), { success: 'Reassigned. Approvals are unchanged.', onSuccess: onClose })
  return (<Sheet open={!!w} onClose={onClose} title="Reassign to another director"><div className="space-y-3">
    <Field label="New director"><select value={to} onChange={(e) => setTo(e.target.value)} className={inputCls}><option value="">Choose</option>{dirs?.directors.filter((d) => d.id !== w?.claimed_by).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
    <Field label="Reason"><textarea value={why} onChange={(e) => setWhy(e.target.value)} rows={3} className={inputCls} /></Field>
    <BigButton loading={go.isPending} disabled={!to || why.trim().length < 3} onClick={() => go.mutate(undefined)}>Reassign</BigButton></div></Sheet>)
}

function ResolveSheet({ d, onClose }: { d: any; onClose: () => void }) {
  const [outcome, setOutcome] = useState('dismissed')
  const [note, setNote] = useState('')
  const go = useGAction(() => post(`${A}/disputes/${d.id}/resolve`, { outcome, note }), { success: 'Dispute resolved', onSuccess: onClose })
  return (<Sheet open={!!d} onClose={onClose} title="Resolve the dispute"><div className="space-y-3">
    <p className="text-xs text-red-700">{d?.reason}</p>
    <Field label="What was found?"><select value={outcome} onChange={(e) => setOutcome(e.target.value)} className={inputCls}><option value="dismissed">The money arrived. Dismiss.</option><option value="transfer_failed">The transfer failed. Put the money and charge back.</option></select></Field>
    <Field label="Note"><textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} className={inputCls} /></Field>
    <BigButton loading={go.isPending} disabled={note.trim().length < 3} onClick={() => go.mutate(undefined)}>Resolve</BigButton></div></Sheet>)
}

function AccountReview({ b, onClose }: { b: any; onClose: () => void }) {
  const [note, setNote] = useState('')
  const url = b?.status === 'pending_second_approval' ? 'second-approval' : 'review'
  const go = useGAction((approve: boolean) => post(`${A}/beneficiaries/${b.id}/${url}`, { approve, note }), { success: 'Recorded', onSuccess: onClose })
  return (<Sheet open={!!b} onClose={onClose} title={b?.status === 'pending_second_approval' ? 'Second approval' : 'Check this account'}><div className="space-y-3">
    <p className="text-xs">{b?.account_name} · {b?.bank_name} {b?.account_masked}</p><p className={`text-xs font-bold ${b?.name_match ? 'text-green-700' : 'text-red-700'}`}>{b?.name_match ? 'The bank\'s name matches.' : 'The bank\'s name does not match: check the documents carefully.'}</p>
    <Field label="Note"><textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} className={inputCls} /></Field>
    <div className="grid grid-cols-2 gap-2"><BigButton loading={go.isPending} onClick={() => go.mutate(true)}>Approve</BigButton><BigButton tone="red" disabled={note.trim().length < 3} onClick={() => go.mutate(false)}>Reject</BigButton></div></div></Sheet>)
}

/* ───────────── treasury ───────────── */
function Treasury({ live }: { live: boolean }) {
  const { data: p } = useGQ<any>('pos', `${A}/treasury/position`, { live })
  const { data: rev } = useGQ<any>('rev', `${A}/treasury/revenue`, { live })
  const { data: sw } = useGQ<{ sweeps: any[] }>('sweeps', `${A}/treasury/sweeps`)
  const [s, setS] = useState<null | 'sweep' | 'recon' | 'settle' | 'close'>(null)
  if (!p) return <Skel h="h-40" />
  const ok = Object.entries(p.checks).filter(([, v]) => typeof v === 'boolean').every(([, v]) => v)
  return (
    <div className="space-y-3 pb-6">
      {p.alerts.map((a: string, i: number) => <p key={i} className="rounded-xl bg-red-50 p-3 text-xs font-bold text-red-800 dark:bg-red-500/10 dark:text-red-200">{a}</p>)}
      <Card><div className="grid grid-cols-2 gap-3">
        <Stat label="Held in Monnify for groups" value={formatNaira(p.held_in_monnify_for_groups_kobo)} />
        <Stat label="On the way" value={formatNaira(p.in_transit_kobo)} />
        <Stat label="Expected in Cooperative bank" value={formatNaira(p.expected_cooperative_bank_kobo)} />
        <Stat label="Owed to the groups" value={formatNaira(p.owed_to_groups_kobo)} />
        <Stat label="Owed to MonieKing" value={formatNaira(p.owed_to_monieking_kobo)} sub="Withdrawal charges not yet settled" />
        <Stat label="Approved, not yet paid" value={formatNaira(p.approved_unpaid_kobo + p.processing_kobo)} />
      </div>
        <p className={`mt-3 text-xs font-bold ${ok ? 'text-green-700' : 'text-red-700'}`}>{ok ? '✓ The books balance and match the group ledgers.' : '✗ A check failed. Stop and investigate.'}</p>
        <p className="text-[11px] text-green-600">{p.last_bank_check ? `Last bank check ${p.last_bank_check.as_of}: difference ${formatNaira(p.last_bank_check.difference_kobo)}` : 'No bank check recorded yet.'}</p></Card>
      <div className="grid grid-cols-2 gap-2"><BigButton tone="ghost" onClick={() => setS('sweep')}>Record a transfer</BigButton><BigButton tone="ghost" onClick={() => setS('recon')}>Bank check</BigButton><BigButton tone="ghost" onClick={() => setS('settle')}>Settle charges</BigButton><BigButton tone="ghost" onClick={() => setS('close')}>Close the day</BigButton></div>
      {rev && (<><SectionTitle>MonieKing's income from Groups</SectionTitle><Card>{[['subscription', 'Premium subscriptions'], ['withdrawal_fee', 'Withdrawal charges'], ['sms', 'SMS charges'], ['contribution_fee', 'Contribution charges']].map(([k, l]) => <Row key={k} k={l} v={formatNaira(rev[k].amount_kobo)} />)}
        <div className="mt-1 border-t border-green-100 pt-1 dark:border-night-500"><Row k="Total" v={formatNaira(rev.total_kobo)} /></div><p className="mt-1 text-[11px] text-green-600">Group contributions are never income. They are money held for the groups.</p></Card></>)}
      <SectionTitle>Recent transfers</SectionTitle>
      {sw?.sweeps.slice(0, 8).map((x) => <Card key={x.id} className="!p-3"><div className="flex justify-between"><b className="text-sm">{formatNaira(x.amount_kobo)} {x.direction === 'to_bank' ? 'to bank' : 'to Monnify'}</b><Pill tone={x.status === 'received' ? 'green' : x.status === 'failed' ? 'red' : 'amber'}>{x.status.replace('_', ' ')}</Pill></div><p className="text-[11px] text-green-600">{x.transfer_date} · {x.reference}{x.is_test ? ' · test' : ''}</p></Card>)}
      <SweepSheet open={s === 'sweep'} onClose={() => setS(null)} />
      <ReconSheet open={s === 'recon'} onClose={() => setS(null)} expected={p.expected_cooperative_bank_kobo} />
      <SettleSheet open={s === 'settle'} onClose={() => setS(null)} owed={p.owed_to_monieking_kobo} />
      <CloseDaySheet open={s === 'close'} onClose={() => setS(null)} />
    </div>
  )
}

function ProofField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const [busy, setBusy] = useState(false)
  return (<Field label="Receipt or proof" hint="Required."><input type="file" accept="image/*,application/pdf" onChange={async (e) => { const f = e.target.files?.[0]; if (!f) return; setBusy(true); try { onChange(await uploadDocument(f)) } catch { toast.error('Could not upload that file') } finally { setBusy(false) } }} className="text-xs" />{busy && <span className="text-[11px]">Uploading…</span>}{value && <span className="text-[11px] text-green-700"> Attached ✓</span>}</Field>)
}

function SweepSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [f, setF] = useState({ dir: 'to_bank', amt: '', ref: '', date: new Date().toISOString().slice(0, 10), proof: '' })
  const go = useGAction(() => post(`${A}/treasury/sweeps`, { direction: f.dir, amount_kobo: toKobo(f.amt), transfer_date: f.date, reference: f.ref, proof_ref: f.proof }), { success: 'Recorded. A different person must confirm it arrived.', onSuccess: onClose })
  return (<Sheet open={open} onClose={onClose} title="Record a transfer between Monnify and the bank"><div className="space-y-3">
    <Field label="Direction"><select value={f.dir} onChange={(e) => setF({ ...f, dir: e.target.value })} className={inputCls}><option value="to_bank">Monnify → Cooperative bank</option><option value="to_monnify">Cooperative bank → Monnify</option></select></Field>
    <Field label="Amount"><MoneyInput value={f.amt} onChange={(v) => setF({ ...f, amt: v })} /></Field>
    <Field label="Transfer date"><input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} className={inputCls} /></Field>
    <Field label="Reference"><input value={f.ref} onChange={(e) => setF({ ...f, ref: e.target.value })} className={inputCls} /></Field>
    <ProofField value={f.proof} onChange={(v) => setF({ ...f, proof: v })} />
    <BigButton loading={go.isPending} disabled={!toKobo(f.amt) || !f.ref.trim() || !f.proof} onClick={() => go.mutate(undefined)}>Record</BigButton></div></Sheet>)
}

function ReconSheet({ open, onClose, expected }: { open: boolean; onClose: () => void; expected: number }) {
  const [amt, setAmt] = useState('')
  const [note, setNote] = useState('')
  const go = useGAction(() => post<{ matches: boolean; difference_kobo: number }>(`${A}/treasury/bank-check`, { as_of: new Date().toISOString().slice(0, 10), actual_kobo: toKobo(amt), note }),
    { onSuccess: (r) => { toast[r.matches ? 'success' : 'error'](r.matches ? 'The bank matches.' : `Difference ${formatNaira(r.difference_kobo)}. It has been flagged.`); onClose() } })
  return (<Sheet open={open} onClose={onClose} title="Compare with the real bank balance"><div className="space-y-3">
    <p className="text-xs text-green-700">The system expects <b>{formatNaira(expected)}</b> of group money in the Cooperative bank.</p>
    <Field label="Balance on the bank statement"><MoneyInput value={amt} onChange={setAmt} /></Field>
    <Field label="Note"><input value={note} onChange={(e) => setNote(e.target.value)} className={inputCls} /></Field>
    <BigButton loading={go.isPending} disabled={!amt} onClick={() => go.mutate(undefined)}>Record the check</BigButton></div></Sheet>)
}

function SettleSheet({ open, onClose, owed }: { open: boolean; onClose: () => void; owed: number }) {
  const { data: roles } = useGQ<{ roles: { user_id: string; name: string; role: string }[] }>('roles', `${A}/staff-roles`, undefined, open)
  const sup = (roles?.roles ?? []).filter((r) => r.role === 'finance_supervisor')
  const [f, setF] = useState({ appr: '', period: new Date().toISOString().slice(0, 7), ref: '', proof: '' })
  const go = useGAction(() => post(`${A}/treasury/settle-fees`, { approver_id: f.appr, period_label: f.period, reference: f.ref, proof_ref: f.proof }), { success: 'Settlement recorded', onSuccess: onClose })
  return (<Sheet open={open} onClose={onClose} title="Settle MonieKing's withdrawal charges"><div className="space-y-3">
    <p className="text-xs text-green-700">MonieKing is owed <b>{formatNaira(owed)}</b>. Pay it from the Cooperative bank first, then record it with the proof. A finance supervisor must approve.</p>
    <Field label="Period"><input value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })} className={inputCls} /></Field>
    <Field label="Transfer reference"><input value={f.ref} onChange={(e) => setF({ ...f, ref: e.target.value })} className={inputCls} /></Field>
    <ProofField value={f.proof} onChange={(v) => setF({ ...f, proof: v })} />
    <Field label="Approved by (finance supervisor)"><select value={f.appr} onChange={(e) => setF({ ...f, appr: e.target.value })} className={inputCls}><option value="">Choose</option>{sup.map((s) => <option key={s.user_id} value={s.user_id}>{s.name}</option>)}</select></Field>
    <BigButton loading={go.isPending} disabled={!f.appr || !f.ref.trim() || !f.proof || owed <= 0} onClick={() => go.mutate(undefined)}>Record settlement</BigButton></div></Sheet>)
}

function CloseDaySheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [d, setD] = useState(new Date().toISOString().slice(0, 10))
  const go = useGAction(() => post<{ balanced: boolean }>(`${A}/treasury/day-close`, { closing_date: d }), { onSuccess: (r) => { toast[r.balanced ? 'success' : 'error'](r.balanced ? 'Day closed. Everything balanced.' : 'Day closed, but a check failed. Investigate.'); onClose() } })
  return (<Sheet open={open} onClose={onClose} title="Close the day"><div className="space-y-3"><Field label="Date"><input type="date" value={d} onChange={(e) => setD(e.target.value)} className={inputCls} /></Field>
    <BigButton loading={go.isPending} onClick={() => go.mutate(undefined)}>Close and keep the snapshot</BigButton></div></Sheet>)
}

/* ───────────── rules ───────────── */
function Settings({ director }: { director: boolean }) {
  const { data } = useGQ<{ settings: { key: string; section: string; label: string; kind: string; what: string; choices: string[]; value: string; default: string }[] }>('settings', `${A}/settings`)
  const [edit, setEdit] = useState<any>(null)
  const [val, setVal] = useState('')
  const [why, setWhy] = useState('')
  const { data: hist } = useGQ<{ history: any[] }>('hist', `${A}/settings/${edit?.key}/history`, undefined, !!edit)
  const go = useGAction(() => put(`${A}/settings/${edit.key}`, { value: edit.kind === 'int' && /kobo/.test(edit.key) ? String(toKobo(val)) : val, reason: why }), { success: 'Changed and recorded', onSuccess: () => { setEdit(null); setWhy('') } })
  if (!data) return <Skel h="h-40" />
  const sections = [...new Set(data.settings.map((s) => s.section))]
  const show = (s: any) => s.kind === 'int' && /kobo/.test(s.key) ? formatNaira(Number(s.value)) : s.kind === 'int' && s.key.endsWith('_bps') ? bpsText(Number(s.value)) : s.value === '' ? '—' : s.value
  return (
    <div className="space-y-2 pb-6">
      <p className="text-xs text-green-700 dark:text-night-200">Everything here can be changed without a software update. Every change is kept with its reason, who made it and when.{!director && ' Only directors can change them.'}</p>
      {sections.map((sec) => (<div key={sec}><SectionTitle>{sec}</SectionTitle><div className="space-y-2">{data.settings.filter((s) => s.section === sec).map((s) => (
        <Card key={s.key} className="!p-3" onClick={director ? () => { setEdit(s); setVal(s.kind === 'int' && /kobo/.test(s.key) ? String(Number(s.value) / 100) : s.value) } : undefined}>
          <div className="flex justify-between gap-3"><p className="text-sm font-bold text-green-900 dark:text-white">{s.label}</p><b className="text-sm text-green-700">{show(s)}</b></div>{s.what && <p className="mt-0.5 text-[11px] text-green-600 dark:text-night-200">{s.what}</p>}</Card>))}</div></div>))}
      <Sheet open={!!edit} onClose={() => setEdit(null)} title={edit?.label ?? ''}>{edit && <div className="space-y-3">
        <p className="text-xs text-green-700">{edit.what}</p>
        {edit.kind === 'bool' ? <select value={val} onChange={(e) => setVal(e.target.value)} className={inputCls}><option value="true">On</option><option value="false">Off</option></select>
          : edit.kind === 'enum' ? <select value={val} onChange={(e) => setVal(e.target.value)} className={inputCls}>{edit.choices.map((c: string) => <option key={c}>{c}</option>)}</select>
          : edit.kind === 'int' && /kobo/.test(edit.key) ? <MoneyInput value={val} onChange={setVal} /> : <input value={val} onChange={(e) => setVal(e.target.value)} className={inputCls} />}
        <Field label="Reason for the change" hint="Kept with the change, permanently."><textarea value={why} onChange={(e) => setWhy(e.target.value)} rows={2} className={inputCls} /></Field>
        <BigButton loading={go.isPending} disabled={why.trim().length < 3} onClick={() => go.mutate(undefined)}>Save</BigButton>
        {!!hist?.history.length && <div className="text-[11px] text-green-700">{hist.history.slice(0, 4).map((h, i) => <p key={i}>{dShort(h.at)} · {h.by}: {h.old} → {h.new} ({h.reason})</p>)}</div>}</div>}</Sheet>
    </div>
  )
}

/* ───────────── freezes ───────────── */
function Freezes() {
  const { data } = useGQ<{ freezes: any[] }>('freezes', `${A}/freezes`)
  const [q, setQ] = useState('')
  const { data: found } = useGQ<{ groups: any[] }>('find', `${A}/groups`, { q }, q.trim().length >= 2)
  const [target, setTarget] = useState<any>(null)
  const [lift, setLift] = useState<any>(null)
  const [upd, setUpd] = useState<any>(null)
  const [f, setF] = useState({ scope: 'withdrawals', reason: '', evidence: '' })
  const freeze = useGAction(() => post(`${A}/groups/${target.id}/freeze`, f), { success: 'Group frozen. Members were told.', onSuccess: () => { setTarget(null); setQ('') } })
  const lifted = useGAction((v: { id: string; reason: string }) => post(`${A}/freezes/${v.id}/lift`, { reason: v.reason }), { success: 'Freeze lifted', onSuccess: () => setLift(null) })
  const updated = useGAction((v: { id: string; reason: string }) => post(`${A}/freezes/${v.id}/update`, { actions_taken: v.reason, tell_members: true }), { success: 'Members were updated', onSuccess: () => setUpd(null) })
  return (
    <div className="space-y-2 pb-6">
      <Field label="Find a group to freeze"><input value={q} onChange={(e) => setQ(e.target.value)} className={inputCls} placeholder="Group name or MG-number" /></Field>
      {found?.groups.map((g) => <Card key={g.id} className="!p-3" onClick={() => setTarget(g)}><p className="text-sm font-extrabold">{g.name}</p><p className="text-[11px] text-green-600">{g.group_no} · {g.status} · {formatNaira(g.balance_kobo)}</p></Card>)}
      <SectionTitle>Frozen groups</SectionTitle>
      {!data ? <Skel /> : !data.freezes.length ? <p className="text-xs text-green-600">No group is frozen.</p> : data.freezes.map((x) => (
        <Card key={x.id} className="!p-3"><div className="flex justify-between"><p className="text-sm font-extrabold">{x.group}</p><Pill tone={x.overdue ? 'red' : 'amber'}>{x.overdue ? 'Review overdue' : x.scope === 'all' ? 'All payments paused' : 'Withdrawals paused'}</Pill></div>
          <p className="mt-1 text-xs text-green-700">{x.reason}</p><p className="text-[11px] text-green-600">Review due {dShort(x.investigation_due_at)}</p>
          <div className="mt-2 flex gap-2"><button className="rounded-full border border-green-300 px-3 py-1 text-xs font-bold" onClick={() => setUpd(x)}>Update members</button><button className="rounded-full bg-green-700 px-3 py-1 text-xs font-bold text-white" onClick={() => setLift(x)}>Lift</button></div></Card>))}
      <Sheet open={!!target} onClose={() => setTarget(null)} title={`Freeze ${target?.name ?? ''}`}><div className="space-y-3">
        <Field label="What to pause"><select value={f.scope} onChange={(e) => setF({ ...f, scope: e.target.value })} className={inputCls}><option value="withdrawals">Withdrawals only</option><option value="all">Payments in and out</option></select></Field>
        <Field label="Reason (credible concern)"><textarea value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} rows={3} className={inputCls} /></Field>
        <Field label="Evidence"><textarea value={f.evidence} onChange={(e) => setF({ ...f, evidence: e.target.value })} rows={2} className={inputCls} /></Field>
        <BigButton tone="red" loading={freeze.isPending} disabled={f.reason.trim().length < 5} onClick={() => freeze.mutate(undefined)}>Freeze the group</BigButton></div></Sheet>
      <ReasonSheet title="Lift the freeze" open={!!lift} onClose={() => setLift(null)} busy={lifted.isPending} onSend={(r) => lifted.mutate({ id: lift.id, reason: r })} />
      <ReasonSheet title="Update the members" label="What is happening" open={!!upd} onClose={() => setUpd(null)} busy={updated.isPending} onSend={(r) => updated.mutate({ id: upd.id, reason: r })} />
    </div>
  )
}
