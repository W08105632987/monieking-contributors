import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { useQuery } from '@tanstack/react-query'
import { ChevronRight, FileSignature, Banknote, Users } from 'lucide-react'
import { api, getErrorMessage } from '@/lib/api'
import { formatNaira, cn } from '@/lib/utils'
import { haptic } from '@/lib/haptics'
import { AnimatedSize, FlowButton, paneMotion } from '@/components/flow'
import { Card, Field, MoneyInput, Pill, Sheet, SectionTitle, inputCls, loanTone } from '../ui'
import type { InviteDetail, InviteRow, LoanCard } from '../api'
import { Consent, PaidFrom } from './parts'
import {
  actingCall, actingMoney, toKobo, useActingLoan, useActingLoans, useActingPool, useActingStatus, useOfficerAction,
  type OfficerCustomerDetail,
} from './officerApi'

const LIVE = new Set(['seeking_guarantors', 'awaiting_approval', 'awaiting_acceptance', 'awaiting_payout', 'repaying', 'awaiting_final_release'])
const as = (id: string) => ({ headers: { 'X-Acting-As': id } })
const Err = ({ text }: { text: string }) => text ? <p role="alert" className="mt-3 text-center text-xs font-semibold text-red-600">{text}</p> : null

/* ───────────────────────── loans block on the customer page ───────────────────────── */
export function LoansBlock({ c, onOpen, onNew }: { c: OfficerCustomerDetail; onOpen: (id: string) => void; onNew: () => void }) {
  const { data: loans, isLoading } = useActingLoans(c.id)
  const live = (loans ?? []).filter((l) => LIVE.has(l.status))
  return (
    <>
      <SectionTitle>Loans</SectionTitle>
      {isLoading ? <div className="h-20 animate-pulse rounded-2xl bg-green-100 dark:bg-night-600" /> : live.length ? (
        <div className="space-y-2">
          {live.map((l) => <LoanRow key={l.id} l={l} onClick={() => onOpen(l.id)} />)}
        </div>
      ) : (
        <Card>
          <div className="flex items-center gap-3">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-green-100 text-green-700 dark:bg-night-600 dark:text-night-100"><Banknote className="h-5 w-5" /></span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-extrabold text-green-900 dark:text-white">No loan right now</p>
              <p className="text-xs text-green-600 dark:text-night-200">The customer must be with you to ask for one.</p>
            </div>
          </div>
          <div className="mt-3"><FlowButton onClick={onNew}>Request a loan</FlowButton></div>
        </Card>
      )}
    </>
  )
}

function LoanRow({ l, onClick }: { l: LoanCard; onClick: () => void }) {
  const t = loanTone(l.status)
  return (
    <Card onClick={onClick}>
      <div className="flex items-center gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2"><p className="truncate text-sm font-extrabold text-green-900 dark:text-white">{l.loan_no}</p><Pill tone={t.tone}>{t.label}</Pill></div>
          <p className="mt-0.5 text-xs text-green-600 dark:text-night-200">{formatNaira(l.principal_kobo)} · {l.term_months} months{l.overdue ? ' · overdue' : ''}</p>
        </div>
        <ChevronRight className="h-5 w-5 text-green-400" />
      </div>
    </Card>
  )
}

/* ───────────────────────── request a loan ───────────────────────── */
export function NewLoanSheet({ open, onClose, c }: { open: boolean; onClose: () => void; c: OfficerCustomerDetail }) {
  const { data: st } = useActingStatus(open ? c.id : undefined)
  const rules = st?.rules
  const [amount, setAmount] = useState('')
  const [term, setTerm] = useState(3)
  const [purpose, setPurpose] = useState('')
  const [present, setPresent] = useState(false)
  useEffect(() => { if (open) { setAmount(''); setTerm(3); setPurpose(''); setPresent(false) } }, [open])
  const kobo = toKobo(amount)
  const maxTerm = rules?.loan_term_months ?? 6
  const pv = useQuery({
    queryKey: ['coop-officer', c.id, 'loan-preview', kobo, term], enabled: open && kobo >= (rules?.loan_min_kobo ?? 1),
    queryFn: async () => (await api.get('/coop/loans/preview', { ...as(c.id), params: { amount_kobo: kobo, term_months: term } })).data as { total_kobo: number; interest_kobo: number; instalment_kobo?: number; net_payout_kobo: number; fee_kobo: number; cover_needed_kobo: number; min_kobo: number; max_kobo: number },
    retry: false,
  })
  const create = useOfficerAction(() => actingCall(c.id, 'post', '/coop/loans', { amount_kobo: kobo, term_months: term, purpose: purpose.trim() || undefined }),
    { success: 'Loan request started. Now add guarantors.', onSuccess: () => { haptic('success'); onClose() } })

  return (
    <Sheet open={open} onClose={onClose} title="Request a loan">
      <Field label="Amount" hint={rules ? `Between ${formatNaira(rules.loan_min_kobo)} and ${formatNaira(rules.loan_max_kobo)}.` : undefined}><MoneyInput value={amount} onChange={setAmount} autoFocus /></Field>
      <div className="mt-4">
        <p className="mb-1 text-xs font-bold text-green-800 dark:text-night-100">Repay over</p>
        <div className="flex items-center gap-3 rounded-2xl border border-green-200 bg-white p-2 dark:border-night-500 dark:bg-night-800">
          <button onClick={() => setTerm((t) => Math.max(1, t - 1))} aria-label="Fewer months" className="h-10 w-10 rounded-xl bg-green-100 text-xl font-bold text-green-800 active:scale-95 transition-transform dark:bg-night-600 dark:text-white">−</button>
          <p className="flex-1 text-center text-base font-extrabold text-green-900 dark:text-white">{term} month{term === 1 ? '' : 's'}</p>
          <button onClick={() => setTerm((t) => Math.min(maxTerm, t + 1))} aria-label="More months" className="h-10 w-10 rounded-xl bg-green-100 text-xl font-bold text-green-800 active:scale-95 transition-transform dark:bg-night-600 dark:text-white">+</button>
        </div>
      </div>
      <div className="mt-4"><Field label="What is it for? (optional)"><input value={purpose} onChange={(e) => setPurpose(e.target.value)} maxLength={120} placeholder="e.g. stock for the shop" className={inputCls} /></Field></div>
      <AnimatedSize>
        <AnimatePresence initial={false} mode="popLayout">
          {pv.data && (
            <motion.div key="pv" {...paneMotion} className="mt-4 rounded-2xl bg-green-50 p-4 dark:bg-night-600">
              <PRow k="They get" v={formatNaira(pv.data.net_payout_kobo)} />
              <PRow k="Interest" v={formatNaira(pv.data.interest_kobo)} />
              <PRow k="Total to repay" v={formatNaira(pv.data.total_kobo)} bold />
              <p className="mt-2 text-[11px] text-green-600 dark:text-night-200">Guarantors must cover {formatNaira(pv.data.cover_needed_kobo)}. Full interest is payable even if repaid early.</p>
            </motion.div>
          )}
        </AnimatePresence>
      </AnimatedSize>
      {pv.isError && <Err text={getErrorMessage(pv.error)} />}
      <div className="mt-4"><Consent checked={present} onChange={setPresent}>The customer is with me and asked for this loan.</Consent></div>
      <div className="mt-4"><FlowButton onClick={() => create.mutate()} loading={create.isPending} disabled={!present || kobo <= 0}>Start the request</FlowButton></div>
    </Sheet>
  )
}
const PRow = ({ k, v, bold }: { k: string; v: string; bold?: boolean }) => (
  <div className="flex items-baseline justify-between py-0.5"><span className="text-xs text-green-700 dark:text-night-200">{k}</span><span className={cn('text-sm', bold ? 'font-extrabold text-green-900 dark:text-white' : 'font-bold text-green-900 dark:text-white')}>{v}</span></div>
)

/* ───────────────────────── one loan ───────────────────────── */
export function LoanSheet({ open, onClose, c, loanId }: { open: boolean; onClose: () => void; c: OfficerCustomerDetail; loanId: string | null }) {
  const { data: l } = useActingLoan(open ? c.id : undefined, loanId ?? undefined)
  const { data: pool } = useActingPool(c.id, open && l?.status === 'seeking_guarantors')
  const [pickId, setPickId] = useState<string | null>(null)
  const [gAmount, setGAmount] = useState('')
  const [repay, setRepay] = useState('')
  const [present, setPresent] = useState(false)
  const [err, setErr] = useState('')
  useEffect(() => { if (open) { setPickId(null); setGAmount(''); setRepay(''); setPresent(false); setErr('') } }, [open, loanId])

  const invite = useOfficerAction(() => actingCall(c.id, 'post', `/coop/loans/${loanId}/invites`, { guarantor_member_id: pickId, amount_kobo: toKobo(gAmount) }),
    { success: 'Invitation sent', onSuccess: () => { setPickId(null); setGAmount('') } })
  const accept = useOfficerAction(() => actingMoney(c.id, 'post', `/coop/loans/${loanId}/accept`, {}, { title: 'Confirm with your PIN', message: `Enter your 4-digit PIN to accept this loan for ${c.name}.` }, 'Accepting the loan…'),
    { success: 'Loan accepted', onSuccess: () => haptic('success') })
  const decline = useOfficerAction(() => actingCall(c.id, 'post', `/coop/loans/${loanId}/decline-offer`), { success: 'Offer declined', onSuccess: onClose })
  const cancel = useOfficerAction(() => actingCall(c.id, 'post', `/coop/loans/${loanId}/cancel`), { success: 'Loan request cancelled', onSuccess: onClose })
  const pay = useOfficerAction(() => actingMoney(c.id, 'post', `/coop/loans/${loanId}/repay`, { amount_kobo: toKobo(repay), source: 'wallet' },
    { title: 'Confirm with your PIN', message: `Enter your 4-digit PIN to pay ${formatNaira(toKobo(repay))} towards ${c.name}'s loan from your wallet.` }, 'Paying…'),
    { success: 'Repayment recorded', onSuccess: () => { setRepay(''); haptic('success') } })

  const t = l ? loanTone(l.status) : null
  return (
    <Sheet open={open} onClose={onClose} title={l?.loan_no ?? 'Loan'}>
      {!l ? <div className="h-40 animate-pulse rounded-2xl bg-green-100 dark:bg-night-600" /> : (
        <>
          <div className="rounded-2xl bg-green-50 p-4 dark:bg-night-600">
            <div className="flex items-center justify-between"><p className="text-xs font-bold text-green-600 dark:text-night-300">Loan</p>{t && <Pill tone={t.tone}>{t.label}</Pill>}</div>
            <p className="mt-1 text-2xl font-extrabold text-green-900 dark:text-white">{formatNaira(l.principal_kobo)}</p>
            <p className="text-xs text-green-600 dark:text-night-200">{l.term_months} months · total {formatNaira(l.total_kobo)}</p>
            {l.status === 'repaying' && <p className="mt-2 text-sm font-bold text-green-800 dark:text-night-100">Due now: {formatNaira(l.due_now_kobo ?? l.total_due_kobo)}</p>}
          </div>

          {l.status === 'seeking_guarantors' && (
            <>
              <SectionTitle>Guarantors</SectionTitle>
              <p className="mb-2 text-xs text-green-600 dark:text-night-200">Covered {formatNaira(l.guaranteed_kobo)} of {formatNaira(l.cover_needed_kobo)}. {l.still_needed_kobo > 0 ? `${formatNaira(l.still_needed_kobo)} still needed.` : ''}</p>
              {l.guarantors.map((g) => (
                <div key={g.guarantee_id} className="mb-1.5 flex items-center justify-between rounded-xl border border-green-100 px-3 py-2 dark:border-night-500">
                  <span className="truncate text-sm font-bold text-green-900 dark:text-white">{g.name}</span>
                  <span className="text-xs font-semibold text-green-600 dark:text-night-200">{formatNaira(g.amount_kobo)} · {g.status}</span>
                </div>
              ))}
              <p className="mb-1 mt-3 text-xs font-bold text-green-800 dark:text-night-100">Invite a member to guarantee</p>
              <div className="max-h-44 space-y-1.5 overflow-y-auto">
                {(pool ?? []).length === 0 && <p className="text-xs text-green-600 dark:text-night-200">No members have offered to guarantee yet.</p>}
                {(pool ?? []).map((p) => (
                  <button key={p.member_id} onClick={() => { setPickId(p.member_id); setGAmount(String(Math.floor(Math.min(p.offer_kobo, l.still_needed_kobo || p.offer_kobo) / 100))) }}
                    className={cn('flex w-full items-center justify-between rounded-xl border-2 px-3 py-2 text-left transition-colors', pickId === p.member_id ? 'border-green-600 bg-green-50 dark:bg-green-900/20' : 'border-green-100 dark:border-night-500')}>
                    <span className="truncate text-sm font-bold text-green-900 dark:text-white">{p.name}</span>
                    <span className="text-xs text-green-600 dark:text-night-200">up to {formatNaira(p.offer_kobo)}</span>
                  </button>
                ))}
              </div>
              {pickId && (
                <div className="mt-3 space-y-3">
                  <Field label="Amount they guarantee"><MoneyInput value={gAmount} onChange={setGAmount} /></Field>
                  <Consent checked={present} onChange={setPresent}>The customer is with me and chose this guarantor.</Consent>
                  <FlowButton onClick={() => invite.mutate()} loading={invite.isPending} disabled={!present || toKobo(gAmount) <= 0}>Send invitation</FlowButton>
                </div>
              )}
              <div className="mt-3"><FlowButton variant="text" onClick={() => cancel.mutate()} loading={cancel.isPending}>Cancel this request</FlowButton></div>
            </>
          )}

          {l.offer && (
            <>
              <SectionTitle>Offer</SectionTitle>
              <div className="rounded-2xl bg-amber-50 p-4 dark:bg-amber-500/10">
                <PRow k="They receive" v={formatNaira(l.offer.net_payout_kobo)} />
                <PRow k="Fee" v={formatNaira(l.offer.fee_kobo)} />
                <PRow k="Total to repay" v={formatNaira(l.offer.total_repay_kobo)} bold />
              </div>
              <div className="mt-3"><Consent checked={present} onChange={setPresent}>The customer is with me and accepts this offer.</Consent></div>
              <div className="mt-3 space-y-1">
                <FlowButton onClick={() => accept.mutate()} loading={accept.isPending} disabled={!present}>Accept the loan</FlowButton>
                <FlowButton variant="text" onClick={() => decline.mutate()} loading={decline.isPending}>Decline</FlowButton>
              </div>
            </>
          )}

          {l.status === 'repaying' && (
            <>
              <SectionTitle>Repay</SectionTitle>
              <Field label="Amount"><MoneyInput value={repay} onChange={setRepay} /></Field>
              <div className="mt-3"><PaidFrom amountKobo={toKobo(repay) || undefined} /></div>
              <div className="mt-3"><FlowButton onClick={() => pay.mutate()} loading={pay.isPending} disabled={toKobo(repay) < 100}>Pay {repay ? formatNaira(toKobo(repay)) : '…'}</FlowButton></div>
            </>
          )}
          <Err text={err} />
        </>
      )}
    </Sheet>
  )
}

/* ───────────────────────── guarantee invitations this customer received ───────────────────────── */
export function InvitesBlock({ c, onOpen }: { c: OfficerCustomerDetail; onOpen: (id: string) => void }) {
  const { data } = useQuery({ queryKey: ['coop-officer', c.id, 'invites'], queryFn: async () => (await api.get<InviteRow[]>('/coop/invites', as(c.id))).data })
  const waiting = (data ?? []).filter((i) => i.status === 'invited' || i.status === 'viewed')
  if (!waiting.length) return null
  return (
    <>
      <SectionTitle>Asked to guarantee</SectionTitle>
      <div className="space-y-2">
        {waiting.map((i) => (
          <Card key={i.guarantee_id} onClick={() => onOpen(i.guarantee_id)}>
            <div className="flex items-center gap-3">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300"><Users className="h-5 w-5" /></span>
              <div className="min-w-0 flex-1"><p className="truncate text-sm font-extrabold text-green-900 dark:text-white">{i.borrower}</p><p className="text-xs text-green-600 dark:text-night-200">Guarantee {formatNaira(i.amount_kobo)} · loan {formatNaira(i.principal_kobo)}</p></div>
              <ChevronRight className="h-5 w-5 text-green-400" />
            </div>
          </Card>
        ))}
      </div>
    </>
  )
}

export function InviteSheet({ open, onClose, c, gid }: { open: boolean; onClose: () => void; c: OfficerCustomerDetail; gid: string | null }) {
  const { data: inv } = useQuery({ queryKey: ['coop-officer', c.id, 'invite', gid], enabled: open && !!gid, queryFn: async () => (await api.get<InviteDetail>(`/coop/invites/${gid}`, as(c.id))).data })
  const [ticks, setTicks] = useState<Record<string, boolean>>({})
  const [name, setName] = useState('')
  const [present, setPresent] = useState(false)
  useEffect(() => { if (open) { setTicks({}); setName(''); setPresent(false) } }, [open, gid])
  const sign = useOfficerAction(() => actingCall(c.id, 'post', `/coop/invites/${gid}/sign`, { ticks, typed_name: name.trim() }), { success: 'Signed. The guarantee is in place.', onSuccess: () => { haptic('success'); onClose() } })
  const decline = useOfficerAction(() => actingCall(c.id, 'post', `/coop/invites/${gid}/decline`), { success: 'Declined', onSuccess: onClose })
  const allTicked = !!inv && inv.ticks.every((t) => ticks[t.key])
  return (
    <Sheet open={open} onClose={onClose} title="Guarantee a loan">
      {!inv ? <div className="h-40 animate-pulse rounded-2xl bg-green-100 dark:bg-night-600" /> : (
        <>
          <div className="rounded-2xl bg-green-50 p-4 dark:bg-night-600">
            <p className="text-xs font-bold text-green-600 dark:text-night-300">{inv.borrower.name} asks {c.name} to guarantee</p>
            <p className="mt-1 text-2xl font-extrabold text-green-900 dark:text-white">{formatNaira(inv.amount_kobo)}</p>
            <p className="text-xs text-green-600 dark:text-night-200">on a loan of {formatNaira(inv.loan.principal_kobo)}, {inv.loan.term_months} months</p>
          </div>
          {!inv.eligible && <p className="mt-3 rounded-xl bg-red-50 p-3 text-xs font-semibold text-red-700 dark:bg-red-500/10 dark:text-red-300">They do not have enough free money to guarantee this ({formatNaira(inv.free_kobo)} free, {formatNaira(inv.needs_free_kobo)} needed).</p>}
          {inv.contract_text && <div className="mt-3 max-h-40 overflow-y-auto rounded-2xl border border-green-100 p-3 text-xs leading-relaxed text-green-800 dark:border-night-500 dark:text-night-100">{inv.contract_text}</div>}
          <div className="mt-3 space-y-2">
            {inv.ticks.map((t) => <Consent key={t.key} checked={!!ticks[t.key]} onChange={(v) => setTicks((x) => ({ ...x, [t.key]: v }))}>{t.label}</Consent>)}
          </div>
          <div className="mt-3"><Field label="Customer types their full name to sign" hint={`Exactly: ${c.verified_name ?? c.name}`}><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Full name" className={inputCls} /></Field></div>
          <div className="mt-3"><Consent checked={present} onChange={setPresent}><FileSignature className="mr-1 inline h-3.5 w-3.5" />The customer is with me, read this and agrees.</Consent></div>
          <div className="mt-4 space-y-1">
            <FlowButton onClick={() => sign.mutate()} loading={sign.isPending} disabled={!present || !allTicked || name.trim().length < 3 || !inv.eligible}>Sign the guarantee</FlowButton>
            <FlowButton variant="text" onClick={() => decline.mutate()} loading={decline.isPending}>Decline</FlowButton>
          </div>
        </>
      )}
    </Sheet>
  )
}
