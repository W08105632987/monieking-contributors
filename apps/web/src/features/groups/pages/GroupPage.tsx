import { useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { CalendarClock, Copy, FileText, LogOut, Plus, ReceiptText, Share2, Sparkles, UserPlus } from 'lucide-react'
import { formatNaira } from '@/lib/utils'
import { useAuthStore } from '@/store/auth.store'
import { downloadFromApi } from '@/lib/download'
import { uploadDocument } from '@/lib/uploadDocument'
import toast from '@/lib/notify'
import { BankPickerModal, type Bank } from '@/components/settings/BankPickerModal'
import { PaymentSuccess } from '@/components/ui/PaymentSuccess'
import { Contributions } from '../Contributions'
import { newKey } from '../../coop/auth'
import { FREQ, STATUS, bpsText, post, postIdem, put, useGAction, useGQ, useGroupsConfig, KIND,
  type Beneficiary, type Dashboard, type ExitQuote, type MemberRow, type PlanChange, type PreviewOut, type Quote, type Readiness, type Receipt, type Warning, type Withdrawal, type WithdrawalDetail } from '../api'
import { ActionSheet, Bar, BigButton, Card, Empty, Field, GroupsPage, MoneyInput, MoreButton, Pill, SectionTitle, Sheet, Skel, Stat, Tabs, dShort, inputCls, toKobo, useCap } from '../ui'

type Tab = 'overview' | 'members' | 'money' | 'manage'
const isOfficer = (r?: string | null) => r === 'admin' || r === 'officer'

/** One group: the numbers, who has paid, the money going in and out, and (for officers) how it is run. */
export default function GroupPage() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const { data: d, error } = useGQ<Dashboard>('dash', `/groups/${id}`)
  const [tab, setTab] = useState<Tab>('overview')
  if (error) return <GroupsPage title="Group" back="/groups"><Card>You are not part of this group, or it does not exist.</Card></GroupsPage>
  if (!d) return <GroupsPage title="Group" back="/groups"><Skel h="h-40" /></GroupsPage>
  const officer = isOfficer(d.my_role)
  const tabs: { key: Tab; label: string }[] = [{ key: 'overview', label: 'Overview' }, { key: 'members', label: 'Members' }, { key: 'money', label: 'Money' }, ...(officer ? [{ key: 'manage' as Tab, label: 'Manage' }] : [])]
  return (
    <GroupsPage title={d.group.name} subtitle={`${d.group.group_no} · ${d.group.status === 'draft' ? 'being set up' : d.group.status}${d.group.is_test ? ' · test money' : ''}`} back="/groups"
      right={d.group.tier === 'premium' ? <Pill tone="amber"><Sparkles className="h-3 w-3" />Premium</Pill> : undefined}>
      <Tabs tabs={tabs} value={tab} onChange={setTab} />
      {tab === 'overview' && <Overview d={d} id={id} onManage={() => setTab('manage')} />}
      {tab === 'members' && <Members d={d} id={id} />}
      {tab === 'money' && <Money d={d} id={id} />}
      {tab === 'manage' && officer && <Manage d={d} id={id} onLeft={() => nav('/groups')} />}
    </GroupsPage>
  )
}

/* ───────────────────────────── overview ───────────────────────────── */
function Overview({ d, id, onManage }: { d: Dashboard; id: string; onManage: () => void }) {
  const [pay, setPay] = useState(false)
  const [stmt, setStmt] = useState(false)
  const [exit, setExit] = useState(false)
  const p = d.plan
  const canSee = d.my_role === 'admin' || d.my_role === 'officer' || d.group.amount_visibility === 'members'
  const auto = useGAction((on: boolean) => post(`/groups/${id}/auto-pay`, { on }), { success: 'Saved' })
  return (
    <div className="space-y-3 pb-6">
      <Card>
        <div className="grid grid-cols-2 gap-3">
          <Stat label="Group balance" value={formatNaira(d.balance_kobo)} sub={d.reserved_kobo ? `${formatNaira(d.reserved_kobo)} promised to requests` : 'Matches the group ledger'} />
          <Stat label="Collected" value={formatNaira(d.contributions_collected_kobo)} sub={`${d.members_total} member${d.members_total === 1 ? '' : 's'}`} />
        </div>
        {p && (<div className="mt-3">
          <div className="mb-1 flex justify-between text-xs font-bold text-green-700 dark:text-night-100"><span>Target {formatNaira(p.target_kobo)}</span><span>{Math.min(100, Math.round(p.target_progress_pct ?? 0))}%</span></div>
          <Bar value={p.target_progress_pct ?? 0} />
          {p.outstanding_to_target_kobo != null && <p className="mt-1 text-[11px] text-green-600 dark:text-night-200">{formatNaira(p.outstanding_to_target_kobo)} still to reach the target by {p.end_date}</p>}
        </div>)}
      </Card>

      {d.group.status === 'draft' && (
        <Card><p className="font-extrabold text-amber-800">This group is still being set up</p><p className="mt-1 text-xs text-green-700 dark:text-night-200">It goes live once it has a plan, an admin and {2} officers, and every member has accepted the terms.</p>
          {isOfficer(d.my_role) && <div className="mt-3"><BigButton onClick={onManage}>Continue setting up</BigButton></div>}</Card>)}

      {p && d.group.status === 'active' && (<>
        <Card>
          <div className="flex items-center gap-2 text-sm font-extrabold text-green-900 dark:text-white"><CalendarClock className="h-4 w-4" />{FREQ[p.frequency]}: {formatNaira(p.amount_kobo)} each</div>
          {p.next_due_date && <p className="mt-1 text-xs text-green-700 dark:text-night-200">Next due {p.next_due_date}</p>}
          {d.current_cycle && (
            <div className="mt-3 grid grid-cols-3 gap-2 text-center">
              <div className="rounded-xl bg-green-100 p-2 dark:bg-night-600"><p className="text-lg font-extrabold text-green-800 dark:text-green-300">{d.current_cycle.paid}</p><p className="text-[10px] font-bold uppercase text-green-600 dark:text-night-200">Paid</p></div>
              <div className="rounded-xl bg-amber-100 p-2 dark:bg-amber-500/15"><p className="text-lg font-extrabold text-amber-800 dark:text-amber-300">{d.current_cycle.yet_to_pay}</p><p className="text-[10px] font-bold uppercase text-amber-700 dark:text-amber-200">Yet to pay</p></div>
              <div className="rounded-xl bg-red-100 p-2 dark:bg-red-500/15"><p className="text-lg font-extrabold text-red-700 dark:text-red-300">{d.current_cycle.overdue}</p><p className="text-[10px] font-bold uppercase text-red-600 dark:text-red-200">Overdue</p></div>
            </div>)}
          {canSee && d.overdue?.amount_kobo ? <p className="mt-2 text-xs text-red-700 dark:text-red-300">{formatNaira(d.overdue.amount_kobo)} overdue across {d.overdue.count} payment(s)</p> : null}
        </Card>
        <BigButton onClick={() => setPay(true)}>Pay my contribution</BigButton>
        <Card className="!p-3"><label className="flex items-center justify-between gap-3 text-sm font-bold text-green-900 dark:text-white">
          <span>Pay automatically on the due date<span className="block text-[11px] font-medium text-green-600 dark:text-night-200">Taken from your wallet. If it is short you are told and nothing is taken.</span></span>
          <input type="checkbox" className="h-5 w-5" checked={!!d.my_auto_pay} disabled={auto.isPending} onChange={(e) => auto.mutate(e.target.checked)} /></label></Card>
      </>)}

      <div className="grid grid-cols-2 gap-2">
        <BigButton tone="ghost" onClick={() => setStmt(true)}><ReceiptText className="h-4 w-4" />My statement</BigButton>
        {d.my_role && d.my_role !== 'admin' && d.group.status === 'active' ? <BigButton tone="ghost" onClick={() => setExit(true)}><LogOut className="h-4 w-4" />Leave group</BigButton> : <span />}
      </div>
      <PaySheet open={pay} onClose={() => setPay(false)} id={id} />
      <StatementSheet open={stmt} onClose={() => setStmt(false)} id={id} name={d.group.name} />
      <ExitSheet open={exit} onClose={() => setExit(false)} id={id} />
    </div>
  )
}

function PaySheet({ open, onClose, id }: { open: boolean; onClose: () => void; id: string }) {
  const [amt, setAmt] = useState('')
  const [quote, setQuote] = useState<Quote | null>(null)
  const [done, setDone] = useState<Receipt | null>(null)
  const key = useRef(newKey())
  const close = () => { setAmt(''); setQuote(null); setDone(null); key.current = newKey(); onClose() }
  const q = useGAction(() => post<Quote>(`/groups/${id}/pay/quote`, { amount_kobo: toKobo(amt) }), { onSuccess: (r) => setQuote(r) })
  const pay = useGAction(() => postIdem<Receipt>(`/groups/${id}/pay`, { amount_kobo: toKobo(amt) }, key.current), { onSuccess: (r) => setDone(r) })
  return (
    <Sheet open={open} onClose={close} title={done ? 'Payment received' : 'Pay into the group'}>
      {done ? (
        <PaymentSuccess title="Payment received" amountKobo={done.amount_kobo} reference={done.reference}
          rows={[
            ...done.applied.map((a) => ({ label: `Payment ${a.cycle_no} · due ${a.due_date}`, value: `${formatNaira(a.amount_kobo)} · ${a.now === 'paid' ? 'fully paid' : a.now.replace(/_/g, ' ')}` })),
            ...(done.carried_forward_kobo > 0 ? [{ label: 'Carried to your next payment', value: formatNaira(done.carried_forward_kobo) }] : []),
            ...(done.fee_kobo > 0 ? [{ label: 'Charge', value: formatNaira(done.fee_kobo) }] : []),
            { label: 'Left your wallet', value: formatNaira(done.wallet_debit_kobo) },
            { label: `${done.group} now holds`, value: formatNaira(done.group_balance_kobo), strong: true },
          ]}
          testNote={done.is_test ? 'Test money: nothing left your real wallet.' : undefined}>
          <BigButton onClick={close}>Done</BigButton>
        </PaymentSuccess>
      ) : (
        <div className="space-y-3">
          <Field label="Amount"><MoneyInput value={amt} onChange={(v) => { setAmt(v); setQuote(null) }} autoFocus /></Field>
          {quote ? (
            <Card className="!p-3 text-sm text-green-900 dark:text-white">
              <div className="flex justify-between"><span>Goes to the group</span><b>{formatNaira(quote.group_credit_kobo)}</b></div>
              <div className="flex justify-between"><span>Charge</span><b>{formatNaira(quote.fee_kobo)}</b></div>
              <div className="flex justify-between border-t border-green-100 pt-1 dark:border-night-500"><span>Leaves your wallet</span><b>{formatNaira(quote.wallet_debit_kobo)}</b></div>
              <p className="mt-1 text-[11px] text-green-600 dark:text-night-200">{quote.charge_disclosure}</p>
              {quote.total_due_kobo > 0 && <p className="mt-1 text-[11px] text-green-600 dark:text-night-200">You currently owe {formatNaira(quote.total_due_kobo)}.</p>}
            </Card>) : null}
          {!quote ? <BigButton loading={q.isPending} disabled={!toKobo(amt)} onClick={() => q.mutate(undefined)}>See the breakdown</BigButton>
            : <BigButton loading={pay.isPending} onClick={() => pay.mutate(undefined)}>Confirm and pay {formatNaira(quote.wallet_debit_kobo)}</BigButton>}
        </div>)}
    </Sheet>
  )
}

function StatementSheet({ open, onClose, id, name }: { open: boolean; onClose: () => void; id: string; name: string }) {
  const { data } = useGQ<{ total_contributed_kobo: number; outstanding_kobo: number; entries: { at: string; type: string; amount_kobo: number; balance_after_kobo: number; reference: string }[] }>('stmt', `/groups/${id}/statement`, undefined, open)
  return (
    <Sheet open={open} onClose={onClose} title="My statement">
      {!data ? <Skel /> : (<div className="space-y-3">
        <Card className="!p-3"><div className="grid grid-cols-2 gap-3"><Stat label="I have paid in" value={formatNaira(data.total_contributed_kobo)} /><Stat label="I still owe" value={formatNaira(data.outstanding_kobo)} /></div></Card>
        <div className="max-h-64 space-y-1 overflow-y-auto">{data.entries.length ? data.entries.map((e, i) => (
          <div key={i} className="flex justify-between rounded-lg bg-white px-3 py-2 text-xs dark:bg-night-700"><span>{dShort(e.at)} · {e.type.replace(/_/g, ' ')}</span><b className={e.amount_kobo < 0 ? 'text-red-600' : 'text-green-700'}>{formatNaira(e.amount_kobo)}</b></div>)) : <p className="text-xs text-green-600">Nothing yet.</p>}</div>
        <BigButton onClick={() => downloadFromApi(`/groups/${id}/statement.pdf`, `${name} - my statement.pdf`, { label: 'Statement' })}><FileText className="h-4 w-4" />Download my statement (PDF)</BigButton>
        <BigButton tone="ghost" onClick={() => downloadFromApi(`/groups/${id}/statement.csv`, `${name} - my statement.csv`, { label: 'Statement' })}>Spreadsheet version (CSV)</BigButton>
      </div>)}
    </Sheet>
  )
}

function ExitSheet({ open, onClose, id }: { open: boolean; onClose: () => void; id: string }) {
  const { data } = useGQ<ExitQuote>('exitq', `/groups/${id}/exit/quote`, undefined, open)
  const go = useGAction(() => post(`/groups/${id}/exit`, {}), { success: 'Your exit request was sent to the group officers.', onSuccess: onClose })
  return (
    <Sheet open={open} onClose={onClose} title="Leave this group">
      {!data ? <Skel /> : (<div className="space-y-3 text-sm text-green-900 dark:text-white">
        <Card className="!p-3">
          <div className="flex justify-between"><span>Your share of what the group holds</span><b>{formatNaira(data.share_kobo)}</b></div>
          <div className="flex justify-between"><span>Group's leaving charge</span><b>− {formatNaira(data.group_exit_charge_kobo)}</b></div>
          <div className="flex justify-between"><span>Payment charge ({bpsText(data.platform_fee_bps)})</span><b>− {formatNaira(data.platform_fee_kobo)}</b></div>
          <div className="flex justify-between border-t border-green-100 pt-1 dark:border-night-500"><span>You receive</span><b>{formatNaira(data.net_payable_kobo)}</b></div>
          {data.outstanding_obligations_kobo > 0 && <p className="mt-2 text-xs text-amber-700">You have {formatNaira(data.outstanding_obligations_kobo)} of payments not yet made. They are recorded.</p>}
        </Card>
        <p className="text-xs text-green-700 dark:text-night-200">{data.explanation}</p>
        {data.exit_policy_text && <p className="whitespace-pre-wrap rounded-xl bg-green-100 p-3 text-xs dark:bg-night-600">{data.exit_policy_text}</p>}
        <BigButton tone="red" loading={go.isPending} onClick={() => go.mutate(undefined)}>Ask to leave</BigButton>
      </div>)}
    </Sheet>
  )
}

/* ───────────────────────────── members ───────────────────────────── */
function Members({ d, id }: { d: Dashboard; id: string }) {
  const { data } = useGQ<{ members: MemberRow[] }>('members', `/groups/${id}/members`)
  const officer = isOfficer(d.my_role)
  const mcap = useCap(data?.members.length ?? 0, 10)
  const [link, setLink] = useState('')
  const invite = useGAction(() => post<{ token: string }>(`/groups/${id}/invites`, { as_link: true, max_uses: 50 }), { onSuccess: (r) => setLink(`${window.location.origin}/groups/join?token=${r.token}`) })
  const role = useGAction((v: { u: string; role: string }) => post(`/groups/${id}/members/${v.u}/role`, { role: v.role }), { success: 'Role changed' })
  const status = useGAction((v: { u: string; status: string }) => post(`/groups/${id}/members/${v.u}/status`, { status: v.status }), { success: 'Updated' })
  const PAY = { paid: { tone: 'green' as const, label: 'Paid' }, not_paid: { tone: 'amber' as const, label: 'Not paid' }, overdue: { tone: 'red' as const, label: 'Overdue' } }
  return (
    <div className="space-y-3 pb-6">
      {officer && d.group.status !== 'closed' && <BigButton tone="ghost" loading={invite.isPending} onClick={() => invite.mutate(undefined)}><UserPlus className="h-4 w-4" />Invite people</BigButton>}
      {link && (<Card className="!p-3"><p className="text-xs font-bold text-green-800 dark:text-night-100">Send this link. It expires and can be used by up to 50 people.</p><p className="mt-1 break-all text-xs text-green-700 dark:text-night-200">{link}</p>
        <div className="mt-2 grid grid-cols-2 gap-2"><BigButton tone="ghost" onClick={() => { navigator.clipboard?.writeText(link); toast.success('Link copied') }}><Copy className="h-4 w-4" />Copy</BigButton>
          <BigButton onClick={() => (navigator.share ? navigator.share({ title: d.group.name, text: `Join ${d.group.name} on MonieKing Groups`, url: link }) : window.open(`https://wa.me/?text=${encodeURIComponent(link)}`))}><Share2 className="h-4 w-4" />Share</BigButton></div></Card>)}
      {data && <Contributions rows={data.members as any} groupId={id} officer={officer} active={d.group.status === 'active'} />}
      <SectionTitle>Members</SectionTitle>
      {!data ? <Skel h="h-32" /> : data.members.slice(0, mcap.shown).map((m) => {
        const pt = m.payment_status ? PAY[m.payment_status] : null
        return (
          <Card key={m.user_id} className="!p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="min-w-0"><p className="truncate text-sm font-extrabold text-green-900 dark:text-white">{m.name}</p><p className="text-[11px] text-green-600 dark:text-night-200">{m.role === 'admin' ? 'Admin' : m.role === 'officer' ? 'Officer' : 'Member'}{m.status === 'suspended' ? ' · suspended' : ''}</p></div>
              {pt && d.group.status === 'active' && <Pill tone={pt.tone}>{pt.label}</Pill>}
            </div>
            {(m.contributed_kobo != null) && <p className="mt-1 text-xs text-green-700 dark:text-night-200">Paid in {formatNaira(m.contributed_kobo)}{m.outstanding_kobo ? ` · owes ${formatNaira(m.outstanding_kobo)}` : ''}</p>}
            {officer && m.role !== 'admin' && (
              <div className="mt-2 flex flex-wrap gap-2 text-[11px] font-bold">
                {d.my_role === 'admin' && <button className="rounded-full border border-green-200 px-3 py-1 text-green-800 dark:text-night-100" onClick={() => role.mutate({ u: m.user_id, role: m.role === 'officer' ? 'member' : 'officer' })}>{m.role === 'officer' ? 'Make member' : 'Make officer'}</button>}
                <button className="rounded-full border border-green-200 px-3 py-1 text-green-800 dark:text-night-100" onClick={() => status.mutate({ u: m.user_id, status: m.status === 'suspended' ? 'active' : 'suspended' })}>{m.status === 'suspended' ? 'Reinstate' : 'Suspend'}</button>
              </div>)}
          </Card>)
      })}
      <MoreButton cap={mcap} />
    </div>
  )
}

/* ───────────────────────────── money ───────────────────────────── */
function Money({ d, id }: { d: Dashboard; id: string }) {
  const me = useAuthStore((s) => s.user)
  const officer = isOfficer(d.my_role)
  const { data } = useGQ<{ withdrawals: Withdrawal[]; available_kobo: number }>('wd', `/groups/${id}/withdrawals`)
  const wcap = useCap(data?.withdrawals.length ?? 0, 8)
  const [req, setReq] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  const [acct, setAcct] = useState(false)
  return (
    <div className="space-y-3 pb-6">
      <Card><Stat label="Available to withdraw" value={formatNaira(data?.available_kobo ?? d.available_kobo)} sub="Money already promised to a request is held back" /></Card>
      {officer && d.group.status === 'active' && <BigButton onClick={() => setReq(true)}><Plus className="h-4 w-4" />Request a withdrawal</BigButton>}
      <SectionTitle>Requests</SectionTitle>
      {!data ? <Skel /> : !data.withdrawals.length ? <Empty icon={<FileText className="h-7 w-7" />} title="No requests yet" text="Every withdrawal needs approval from the group's officers and then MonieKing, and members are told at each step." /> :
        <>{data.withdrawals.slice(0, wcap.shown).map((w) => <WithdrawalCard key={w.id} w={w} mine={w.requested_by === me?.id} officer={officer} admin={d.my_role === 'admin'} open={open === w.id} onToggle={() => setOpen(open === w.id ? null : w.id)} />)}<MoreButton cap={wcap} /></>}
      {officer && (<><SectionTitle right={<button className="text-xs font-bold text-green-700 underline" onClick={() => setAcct(true)}>Add account</button>}>Payout accounts</SectionTitle><Accounts id={id} /></>)}
      <RequestSheet open={req} onClose={() => setReq(false)} id={id} />
      <AccountSheet open={acct} onClose={() => setAcct(false)} id={id} />
    </div>
  )
}

function WithdrawalCard({ w, mine, officer, admin, open, onToggle }: { w: Withdrawal; mine: boolean; officer: boolean; admin: boolean; open: boolean; onToggle: () => void }) {
  const t = STATUS[w.status] ?? { tone: 'grey' as const, label: w.status }
  const { data: det } = useGQ<WithdrawalDetail>('wdd', `/groups/withdrawals/${w.id}`, undefined, open)
  const [mode, setMode] = useState<null | 'approve' | 'reject' | 'cancel' | 'confirm' | 'dispute'>(null)
  const [reason, setReason] = useState('')
  const back = () => { setMode(null); setReason('') }
  const finish = () => { setMode(null); setReason(''); onToggle() }
  const approve = useGAction((a: { approve: boolean; reason?: string }) => post(`/groups/withdrawals/${w.id}/approve`, a), { success: 'Recorded', onSuccess: finish })
  const cancel = useGAction(() => post(`/groups/withdrawals/${w.id}/cancel`, { reason }), { success: 'Cancelled', onSuccess: finish })
  const confirm = useGAction(() => post(`/groups/withdrawals/${w.id}/confirm`), { success: 'Thank you. Receipt confirmed.', onSuccess: finish })
  const dispute = useGAction(() => post(`/groups/withdrawals/${w.id}/dispute`, { reason }), { success: 'Dispute sent to MonieKing', onSuccess: finish })
  const votes = det?.approvals ?? []
  const cap = useCap(votes.length, 6)
  const canVote = officer && w.status === 'pending_group_approval' && !mine
  const canCancel = (mine || admin) && ['pending_group_approval', 'awaiting_monieking_approval', 'approved'].includes(w.status)
  const canConfirm = officer && w.status === 'paid_awaiting_confirmation'
  const btn = 'rounded-full px-4 py-2 text-xs font-extrabold'
  return (
    <>
      <Card onClick={onToggle}>
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0"><p className="text-xs font-semibold text-green-500 dark:text-night-300">{KIND[w.kind]} · {w.ref_no} · {dShort(w.created_at)}</p><p className="text-lg font-extrabold text-green-900 dark:text-white">{formatNaira(w.amount_kobo)}</p><p className="truncate text-xs text-green-700 dark:text-night-200">{w.purpose}</p></div>
          <Pill tone={t.tone}>{t.label}</Pill>
        </div>
        <p className="mt-1 text-xs text-green-700 dark:text-night-200">Paid out {formatNaira(w.net_kobo)}{w.beneficiary ? ` to ${w.beneficiary.account_name}` : w.destination === 'wallet' ? " to the member's wallet" : ''}</p>
        {(canVote || canConfirm) && <p className="mt-1 text-[11px] font-bold text-amber-700">Needs your decision · tap to open</p>}
      </Card>

      <Sheet open={open && !mode} onClose={onToggle} title={`${KIND[w.kind]} ${w.ref_no}`}>
        <div className="space-y-3 text-xs text-green-800 dark:text-night-100">
          <div><p className="text-2xl font-extrabold text-green-900 dark:text-white">{formatNaira(w.amount_kobo)}</p><p>{w.purpose}</p><div className="mt-1"><Pill tone={t.tone}>{t.label}</Pill></div></div>
          <p>Charge {bpsText(w.fee_bps)} = {formatNaira(w.fee_kobo)} · paid out <b>{formatNaira(w.net_kobo)}</b>{w.beneficiary ? ` to ${w.beneficiary.account_name} (${w.beneficiary.account_masked})` : ''}</p>
          {w.exception_status === 'pending' && <p className="rounded-lg bg-amber-50 p-2 text-[11px] text-amber-900 dark:bg-amber-500/10 dark:text-amber-200">Above the daily limit: waiting for MonieKing to approve an exception.</p>}
          {!det ? <Skel h="h-16" /> : <>
            <p className="font-bold">Group approvals {votes.filter((a) => a.stage === 'group' && a.round === det.round && a.decision === 'approve').length} of {w.group_approvals_required}{w.directors_required ? ` · MonieKing approvals needed: ${w.directors_required}` : ''}</p>
            <div className="space-y-1">{votes.slice(0, cap.shown).map((a, i) => <p key={i}>{a.approver}: {a.decision === 'approve' ? 'approved' : `rejected (${a.reason})`}</p>)}<MoreButton cap={cap} /></div>
            {w.bank_reference && <p>Bank reference: <b>{w.bank_reference}</b></p>}
            {det.proof_ref && /^https?:/.test(det.proof_ref) && <a className="font-bold underline" href={det.proof_ref} target="_blank" rel="noreferrer">View the transfer receipt</a>}
          </>}
          {w.closed_reason && <p className="text-red-700">{w.closed_reason}</p>}
          <div className="flex flex-wrap gap-2 pt-1">
            {canVote && (<><button className={`${btn} bg-green-700 text-white`} onClick={() => setMode('approve')}>Approve</button><button className={`${btn} border border-red-300 text-red-700`} onClick={() => setMode('reject')}>Reject</button></>)}
            {canConfirm && (<><button className={`${btn} bg-green-700 text-white`} onClick={() => setMode('confirm')}>Money arrived: confirm</button><button className={`${btn} border border-red-300 text-red-700`} onClick={() => setMode('dispute')}>It did not arrive</button></>)}
            {canCancel && <button className={`${btn} border border-green-300`} onClick={() => setMode('cancel')}>Cancel request</button>}
          </div>
        </div>
      </Sheet>

      <ActionSheet open={mode === 'approve'} onClose={back} title="Approve this request?" tone="green" confirm="Yes, approve" busy={approve.isPending} error={approve.error}
        intro={<>You are approving <b>{formatNaira(w.amount_kobo)}</b> for “{w.purpose}”. You will be asked for your PIN or password. This vote cannot be changed afterwards.</>}
        onConfirm={() => approve.mutate({ approve: true })} />
      <ActionSheet open={mode === 'reject' || mode === 'cancel' || mode === 'dispute'} onClose={back} tone="red" busy={approve.isPending || cancel.isPending || dispute.isPending}
        error={mode === 'reject' ? approve.error : mode === 'cancel' ? cancel.error : dispute.error}
        title={mode === 'reject' ? 'Reject this request' : mode === 'cancel' ? 'Cancel this request' : 'Raise a dispute'}
        intro={mode === 'reject' ? 'The requester and the group are told why. Give a clear reason.' : mode === 'cancel' ? 'The money held for this request goes back to the group.' : 'MonieKing will investigate the payment. Say what you found.'}
        confirm={mode === 'reject' ? 'Reject request' : mode === 'cancel' ? 'Cancel request' : 'Send dispute'} disabled={reason.trim().length < 3}
        onConfirm={() => (mode === 'reject' ? approve.mutate({ approve: false, reason }) : mode === 'cancel' ? cancel.mutate(undefined) : dispute.mutate(undefined))}>
        <Field label="Reason"><textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} className={inputCls} /></Field>
      </ActionSheet>
      <ActionSheet open={mode === 'confirm'} onClose={back} title="Did the money arrive?" confirm="Yes, it arrived" busy={confirm.isPending} error={confirm.error}
        intro={<>Only confirm once <b>{formatNaira(w.net_kobo)}</b> is really in the account. This closes the request.</>} onConfirm={() => confirm.mutate(undefined)} />
    </>
  )
}

function RequestSheet({ open, onClose, id }: { open: boolean; onClose: () => void; id: string }) {
  const { data: bens } = useGQ<{ beneficiaries: Beneficiary[] }>('benef', `/groups/${id}/beneficiaries`, undefined, open)
  const usable = (bens?.beneficiaries ?? []).filter((b) => b.status === 'active' && b.kind !== 'member_account')
  const [amt, setAmt] = useState('')
  const [purpose, setPurpose] = useState('')
  const [ben, setBen] = useState('')
  const [pv, setPv] = useState<PreviewOut | null>(null)
  const key = useRef(newKey())
  const preview = useGAction(() => post<PreviewOut>(`/groups/${id}/withdrawals/preview`, { amount_kobo: toKobo(amt) }), { onSuccess: setPv })
  const send = useGAction(() => postIdem(`/groups/${id}/withdrawals`, { amount_kobo: toKobo(amt), purpose, beneficiary_id: ben || usable[0]?.id }, key.current),
    { success: 'Request sent. The other officers have been asked to approve.', onSuccess: () => { setAmt(''); setPurpose(''); setPv(null); key.current = newKey(); onClose() } })
  return (
    <Sheet open={open} onClose={onClose} title="Request a withdrawal">
      {!usable.length ? <p className="text-sm text-green-800 dark:text-night-100">Add and verify a payout account first. New accounts wait before they can receive money, for everyone's protection.</p> : (
        <div className="space-y-3">
          <Field label="Amount"><MoneyInput value={amt} onChange={(v) => { setAmt(v); setPv(null) }} /></Field>
          <Field label="What is it for?"><input value={purpose} onChange={(e) => setPurpose(e.target.value)} className={inputCls} maxLength={300} /></Field>
          <Field label="Pay to"><select value={ben || usable[0].id} onChange={(e) => setBen(e.target.value)} className={inputCls}>{usable.map((b) => <option key={b.id} value={b.id}>{b.account_name} · {b.bank_name} {b.account_masked}</option>)}</select></Field>
          {pv && (<Card className="!p-3 text-sm text-green-900 dark:text-white">
            <div className="flex justify-between"><span>Taken from the group</span><b>{formatNaira(pv.gross_kobo)}</b></div>
            <div className="flex justify-between"><span>Charge ({bpsText(pv.fee_bps)})</span><b>− {formatNaira(pv.fee_kobo)}</b></div>
            <div className="flex justify-between border-t border-green-100 pt-1 dark:border-night-500"><span>Paid out</span><b>{formatNaira(pv.net_kobo)}</b></div>
            {!pv.enough_funds && <p className="mt-1 text-xs font-bold text-red-700">The group only has {formatNaira(pv.available_kobo)} available.</p>}
            <p className="mt-1 text-[11px] text-green-600 dark:text-night-200">Needs {pv.group_approvals_required} officer approvals{pv.directors_required ? `, then ${pv.directors_required} MonieKing director${pv.directors_required > 1 ? 's' : ''}` : ''}.{pv.needs_limit_exception ? ` This is above the ${formatNaira(pv.daily_limit_kobo)} daily limit, so MonieKing must approve an exception first.` : ''}</p>
          </Card>)}
          {!pv ? <BigButton loading={preview.isPending} disabled={!toKobo(amt) || purpose.trim().length < 3} onClick={() => preview.mutate(undefined)}>See the charge</BigButton>
            : <BigButton loading={send.isPending} disabled={!pv.enough_funds} onClick={() => send.mutate(undefined)}>Send request</BigButton>}
        </div>)}
    </Sheet>
  )
}

const ACCT: Record<string, { tone: 'amber' | 'green' | 'red' | 'grey' | 'blue'; label: string }> = {
  pending_review: { tone: 'amber', label: 'Being checked' }, pending_second_approval: { tone: 'amber', label: 'Second check' }, cooling: { tone: 'blue', label: 'Security wait' },
  active: { tone: 'green', label: 'Ready' }, rejected: { tone: 'red', label: 'Not accepted' }, retired: { tone: 'grey', label: 'Retired' } }

function Accounts({ id }: { id: string }) {
  const { data } = useGQ<{ beneficiaries: Beneficiary[] }>('benef', `/groups/${id}/beneficiaries`)
  const [why, setWhy] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  const object = useGAction(() => post(`/groups/${id}/beneficiaries/${why}/object`, { reason }), { success: 'Account stopped', onSuccess: () => { setWhy(null); setReason('') } })
  if (!data) return <Skel />
  if (!data.beneficiaries.length) return <Card className="!p-3 text-xs text-green-700 dark:text-night-200">No payout account yet.</Card>
  return (<div className="space-y-2">{data.beneficiaries.map((b) => { const t = ACCT[b.status] ?? { tone: 'grey' as const, label: b.status }; return (
    <Card key={b.id} className="!p-3"><div className="flex items-start justify-between gap-2"><div className="min-w-0"><p className="truncate text-sm font-extrabold text-green-900 dark:text-white">{b.account_name}</p><p className="text-xs text-green-700 dark:text-night-200">{b.bank_name} · {b.account_masked}</p></div><Pill tone={t.tone}>{t.label}</Pill></div>
      {b.status === 'cooling' && b.usable_after && <p className="mt-1 text-[11px] text-green-600 dark:text-night-200">Can receive money after {dShort(b.usable_after)}.</p>}
      {b.review_note && <p className="mt-1 text-[11px] text-red-700">{b.review_note}</p>}
      {['pending_review', 'pending_second_approval', 'cooling'].includes(b.status) && <button className="mt-2 text-[11px] font-bold text-red-700 underline" onClick={() => setWhy(b.id)}>I do not agree to this account</button>}</Card>) })}
    <Sheet open={!!why} onClose={() => setWhy(null)} title="Stop this account"><div className="space-y-3"><Field label="Why?"><textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} className={inputCls} /></Field>
      <BigButton tone="red" disabled={reason.trim().length < 3} loading={object.isPending} onClick={() => object.mutate(undefined)}>Stop it</BigButton></div></Sheet></div>)
}

function AccountSheet({ open, onClose, id }: { open: boolean; onClose: () => void; id: string }) {
  const { data: mem } = useGQ<{ members: MemberRow[] }>('members', `/groups/${id}/members`, undefined, open)
  const [kind, setKind] = useState('group_account')
  const [bank, setBank] = useState<Bank | null>(null)
  const [pick, setPick] = useState(false)
  const [num, setNum] = useState('')
  const [owner, setOwner] = useState('')
  const [docs, setDocs] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const officers = (mem?.members ?? []).filter((m) => m.role !== 'member')
  const add = useGAction(() => post(`/groups/${id}/beneficiaries`, { kind, bank_code: bank!.code, bank_name: bank!.name, account_number: num, owner_user_id: kind === 'officer_account' ? (owner || officers[0]?.user_id) : null, documents: docs }),
    { success: 'Account sent for checking. It can be used after the security wait.', onSuccess: () => { setNum(''); setBank(null); setDocs([]); onClose() } })
  const up = async (files: FileList | null) => { if (!files) return; setBusy(true); try { const out: string[] = []; for (const f of Array.from(files).slice(0, 5)) out.push(await uploadDocument(f)); setDocs((x) => [...x, ...out]) } catch { toast.error('Could not upload that file') } finally { setBusy(false) } }
  return (
    <Sheet open={open} onClose={onClose} title="Add a payout account">
      <div className="space-y-3">
        <Field label="Whose account is it?"><select value={kind} onChange={(e) => setKind(e.target.value)} className={inputCls}><option value="group_account">The group's own account (preferred)</option><option value="officer_account">An officer's account (needs documents)</option></select></Field>
        {kind === 'officer_account' && <Field label="Which officer"><select value={owner || officers[0]?.user_id} onChange={(e) => setOwner(e.target.value)} className={inputCls}>{officers.map((m) => <option key={m.user_id} value={m.user_id}>{m.name}</option>)}</select></Field>}
        <Field label="Bank"><button onClick={() => setPick(true)} className={`${inputCls} text-left`}>{bank?.name ?? 'Choose the bank'}</button></Field>
        <Field label="Account number" hint="The bank gives us the name on the account. It must match the group or the officer."><input inputMode="numeric" value={num} onChange={(e) => setNum(e.target.value.replace(/\D/g, '').slice(0, 10))} className={inputCls} /></Field>
        {kind === 'officer_account' && (<Field label="Documents" hint="The group's resolution or minutes authorising this account, the holder's ID, and a bank confirmation.">
          <input type="file" multiple accept="image/*,application/pdf" onChange={(e) => up(e.target.files)} className="text-xs" />{busy && <p className="text-[11px] text-green-600">Uploading…</p>}{docs.length > 0 && <p className="text-[11px] text-green-700">{docs.length} file(s) attached</p>}</Field>)}
        <BigButton loading={add.isPending} disabled={!bank || num.length !== 10 || (kind === 'officer_account' && !docs.length)} onClick={() => add.mutate(undefined)}>Send for checking</BigButton>
      </div>
      <BankPickerModal open={pick} onClose={() => setPick(false)} onSelect={(x) => { setBank(x); setPick(false) }} selectedCode={bank?.code} />
    </Sheet>
  )
}

/* ───────────────────────────── manage ───────────────────────────── */
function Manage({ d, id, onLeft }: { d: Dashboard; id: string; onLeft: () => void }) {
  const { data: cfg } = useGroupsConfig()
  const admin = d.my_role === 'admin'
  const draft = d.group.status === 'draft'
  const { data: ready } = useGQ<Readiness>('ready', `/groups/${id}/readiness`, undefined, draft)
  const { data: terms } = useGQ<{ digest: string; accepted: boolean }>('terms', `/groups/${id}/terms`)
  const { data: pc } = useGQ<{ changes: PlanChange[] }>('pc', `/groups/${id}/plan-changes`, undefined, !draft)
  const [warn, setWarn] = useState<Warning[]>([])
  const [ack, setAck] = useState(false)
  const [change, setChange] = useState(false)
  const [closing, setClosing] = useState(false)
  const accept = useGAction(() => post(`/groups/${id}/terms/accept`, { digest: terms!.digest }), { success: 'You have accepted the terms.' })
  const activate = useGAction(() => post(`/groups/${id}/activate`, { acknowledge_warnings: ack }), { success: 'The group is now active.' })
  const decide = useGAction((v: { cid: string; approve: boolean }) => post(`/groups/${id}/plan-changes/${v.cid}/decision`, { approve: v.approve }), { success: 'Recorded' })
  const premium = useGAction(() => postIdem(`/groups/${id}/premium`, {}, newKey()), { success: 'Premium is on' })
  return (
    <div className="space-y-3 pb-6">
      {draft && (<>
        {admin && <PlanForm id={id} plan={d.plan} onWarn={setWarn} />}
        {!!warn.length && <Card className="!p-3">{warn.map((w, i) => <p key={i} className={`text-xs ${w.severity === 'error' ? 'font-bold text-red-700' : 'text-amber-800'}`}>⚠ {w.message}</p>)}</Card>}
        <SectionTitle>Ready to go live?</SectionTitle>
        <Card>
          {!ready ? <Skel h="h-16" /> : ready.ready ? <p className="text-sm font-bold text-green-700">Everything is in place.</p> : <ul className="space-y-1">{ready.problems.map((p, i) => <li key={i} className="text-xs text-red-700">• {p}</li>)}</ul>}
          {!!ready?.warnings.length && ready.warnings.map((w, i) => <p key={i} className="mt-1 text-xs text-amber-800">⚠ {w.message}</p>)}
        </Card>
        {terms && !terms.accepted && d.plan && <BigButton tone="ghost" loading={accept.isPending} onClick={() => accept.mutate(undefined)}>I accept the group's terms</BigButton>}
        {admin && (<>
          {!!ready?.warnings.length && <label className="flex items-center gap-2 text-xs font-bold text-green-800 dark:text-night-100"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />I have read the warnings and want to continue</label>}
          <BigButton loading={activate.isPending} disabled={!ready?.ready || (!!ready?.warnings.length && !ack)} onClick={() => activate.mutate(undefined)}>Activate the group</BigButton></>)}
      </>)}

      {!draft && d.plan && (<>
        <SectionTitle>The plan</SectionTitle>
        <Card><ul className="space-y-1 text-sm text-green-900 dark:text-white"><li>{formatNaira(d.plan.amount_kobo)} per member, {FREQ[d.plan.frequency].toLowerCase()}, {d.plan.cycles_count} payments</li><li>{d.plan.start_date} to {d.plan.end_date}</li><li>Target {formatNaira(d.plan.target_kobo)} · grace {d.plan.grace_days} day(s)</li></ul>
          <p className="mt-2 text-[11px] text-green-600 dark:text-night-200">The plan cannot be changed by one person. A change needs approval from other officers and starts from the next cycle.</p>
          {d.group.status === 'active' && <div className="mt-2"><BigButton tone="ghost" onClick={() => setChange(true)}>Propose a change</BigButton></div>}</Card>
        {pc?.changes.filter((c) => c.status === 'pending').map((c) => (
          <Card key={c.id}><p className="text-sm font-extrabold text-green-900 dark:text-white">Proposed change from cycle {c.effective_cycle_no}</p><p className="text-xs text-green-700 dark:text-night-200">{Object.entries(c.proposal).map(([k, v]) => `${k.replace(/_kobo$/, '').replace(/_/g, ' ')}: ${k.endsWith('_kobo') ? formatNaira(Number(v)) : String(v)}`).join(' · ')}</p><p className="mt-1 text-xs text-green-600">{c.reason}</p>
            {!c.proposed_by_me && !c.i_voted ? <div className="mt-2 grid grid-cols-2 gap-2"><BigButton onClick={() => decide.mutate({ cid: c.id, approve: true })}>Approve</BigButton><BigButton tone="ghost" onClick={() => decide.mutate({ cid: c.id, approve: false })}>Reject</BigButton></div> : <p className="mt-2 text-[11px] text-green-600">{c.approvals} approval(s) so far.</p>}</Card>))}
        <ChangeSheet open={change} onClose={() => setChange(false)} id={id} />
      </>)}

      {admin && d.group.tier === 'free' && !!cfg?.premium_annual_price_kobo && d.group.status !== 'closed' && (
        <Card><p className="font-extrabold text-green-900 dark:text-white">Premium: {formatNaira(cfg.premium_annual_price_kobo)} a year</p><p className="text-xs text-green-700 dark:text-night-200">Advanced reports and analytics for the whole group. Paid from your own wallet, never from the group's money. Your members' statements, the group's money and its records are never locked behind a package.</p>
          <div className="mt-2"><BigButton tone="ghost" loading={premium.isPending} onClick={() => premium.mutate(undefined)}>Upgrade the group</BigButton></div></Card>)}
      {admin && d.group.status === 'active' && <BigButton tone="ghost" onClick={() => setClosing(true)}>Close the group</BigButton>}
      <CloseSheet open={closing} onClose={() => setClosing(false)} id={id} onDone={onLeft} />
    </div>
  )
}

function PlanForm({ id, plan, onWarn }: { id: string; plan: Dashboard['plan']; onWarn: (w: Warning[]) => void }) {
  const { data: cfg } = useGroupsConfig()
  const [f, setF] = useState({ amount: plan ? String(plan.amount_kobo / 100) : '', frequency: plan?.frequency ?? 'monthly', start: plan?.start_date ?? '', cycles: plan ? String(plan.cycles_count) : '', target: plan ? String(plan.target_kobo / 100) : '',
    grace: String(plan?.grace_days ?? 0), partial: plan?.allow_partial ?? false, overpay: plan?.allow_overpay ?? true })
  const save = useGAction(() => put<{ warnings: Warning[] }>(`/groups/${id}/plan`, { amount_kobo: toKobo(f.amount), frequency: f.frequency, start_date: f.start, cycles_count: Number(f.cycles), target_kobo: toKobo(f.target),
    grace_days: Number(f.grace || 0), allow_partial: f.partial, allow_overpay: f.overpay }), { success: 'Plan saved. Members must accept it again.', onSuccess: (r) => onWarn(r.warnings) })
  const expected = Number(f.amount || 0) * Number(f.cycles || 0)
  return (
    <Card>
      <p className="mb-2 font-extrabold text-green-900 dark:text-white">Contribution plan</p>
      <div className="space-y-3">
        <Field label="Each member pays"><MoneyInput value={f.amount} onChange={(v) => setF({ ...f, amount: v })} /></Field>
        <div className="grid grid-cols-2 gap-2">
          <Field label="How often"><select value={f.frequency} onChange={(e) => setF({ ...f, frequency: e.target.value as any })} className={inputCls}><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></Field>
          <Field label="Number of payments"><input inputMode="numeric" value={f.cycles} onChange={(e) => setF({ ...f, cycles: e.target.value.replace(/\D/g, '') })} className={inputCls} /></Field>
        </div>
        <Field label="First payment date"><input type="date" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} className={inputCls} /></Field>
        <Field label="Group target" hint={expected ? `One member paying every time puts in ${formatNaira(expected * 100)}.` : undefined}><MoneyInput value={f.target} onChange={(v) => setF({ ...f, target: v })} /></Field>
        <Field label="Grace period (days)" hint={`At most ${cfg?.grace_days_max ?? 7}`}><input inputMode="numeric" value={f.grace} onChange={(e) => setF({ ...f, grace: e.target.value.replace(/\D/g, '') })} className={inputCls} /></Field>
        <label className="flex items-center gap-2 text-xs font-bold text-green-800 dark:text-night-100"><input type="checkbox" checked={f.partial} onChange={(e) => setF({ ...f, partial: e.target.checked })} />Allow part payments</label>
        <label className="flex items-center gap-2 text-xs font-bold text-green-800 dark:text-night-100"><input type="checkbox" checked={f.overpay} onChange={(e) => setF({ ...f, overpay: e.target.checked })} />Carry extra money to the member's next payment</label>
        <BigButton loading={save.isPending} disabled={!toKobo(f.amount) || !toKobo(f.target) || !f.start || !Number(f.cycles)} onClick={() => save.mutate(undefined)}>Save plan</BigButton>
      </div>
    </Card>
  )
}

function ChangeSheet({ open, onClose, id }: { open: boolean; onClose: () => void; id: string }) {
  const [amt, setAmt] = useState('')
  const [why, setWhy] = useState('')
  const go = useGAction(() => post(`/groups/${id}/plan-changes`, { changes: { amount_kobo: toKobo(amt) }, reason: why }), { success: 'Sent to the other officers for approval', onSuccess: () => { setAmt(''); setWhy(''); onClose() } })
  return (
    <Sheet open={open} onClose={onClose} title="Propose a change"><div className="space-y-3">
      <Field label="New amount per payment" hint="Starts from the next cycle. Nothing already paid or running changes."><MoneyInput value={amt} onChange={setAmt} /></Field>
      <Field label="Why is it needed?"><textarea value={why} onChange={(e) => setWhy(e.target.value)} rows={3} className={inputCls} /></Field>
      <BigButton loading={go.isPending} disabled={!toKobo(amt) || why.trim().length < 3} onClick={() => go.mutate(undefined)}>Send for approval</BigButton></div></Sheet>
  )
}

function CloseSheet({ open, onClose, id, onDone }: { open: boolean; onClose: () => void; id: string; onDone: () => void }) {
  const [why, setWhy] = useState('')
  const go = useGAction(() => post(`/groups/${id}/close`, { reason: why }), { success: 'Closing started. Each member\'s share was worked out from what they paid in.', onSuccess: () => { onClose(); onDone() } })
  return (
    <Sheet open={open} onClose={onClose} title="Close the group"><div className="space-y-3">
      <p className="text-xs text-green-700 dark:text-night-200">What is left is shared in proportion to what each member paid in, not equally. Each payment is approved by the officers and MonieKing, and each member's payment charge applies.</p>
      <Field label="Why is the group closing?"><textarea value={why} onChange={(e) => setWhy(e.target.value)} rows={3} className={inputCls} /></Field>
      <BigButton tone="red" loading={go.isPending} disabled={why.trim().length < 3} onClick={() => go.mutate(undefined)}>Close the group</BigButton></div></Sheet>
  )
}
