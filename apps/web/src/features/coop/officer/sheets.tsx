import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, BellRing, Fingerprint, Landmark, Pencil, ScanLine, ShieldAlert, ShieldCheck } from 'lucide-react'
import { api, getErrorMessage } from '@/lib/api'
import { withPin, isPinCancelled } from '@/lib/pin'
import { haptic } from '@/lib/haptics'
import { fireConfetti } from '@/lib/confetti'
import { formatNaira, cn } from '@/lib/utils'
import { BankPickerModal, type Bank } from '@/components/settings/BankPickerModal'
import { AnimatedSize, CheckDraw, CodeBoxes, FlowButton, paneMotion } from '@/components/flow'
import { Field, MoneyInput, Sheet, inputCls } from '../ui'
import { Consent, PaidFrom, Switch } from './parts'
import {
  actingCall, actingMoney, toKobo, useActingSms, useOfficerAction,
  type NinPreview, type OfficerCustomerDetail, type WithdrawPreview,
} from './officerApi'

interface SheetProps { open: boolean; onClose: () => void; c: OfficerCustomerDetail }

const Err = ({ text }: { text: string }) => text ? <p role="alert" className="mt-3 text-center text-xs font-semibold text-red-600">{text}</p> : null

/* ───────────────────────── join ───────────────────────── */
export function JoinSheet({ open, onClose, c, onVerifyNin }: SheetProps & { onVerifyNin: () => void }) {
  const [amount, setAmount] = useState('')
  const [present, setPresent] = useState(false)
  const [choice, setChoice] = useState<'verify' | 'skip' | null>(null)
  useEffect(() => { if (open) { setAmount(''); setPresent(false); setChoice(null) } }, [open])

  const fee = c.rules.membership_fee_timing === 'on_join' ? c.rules.membership_fee_kobo : 0
  const minTotal = c.rules.registration_min_kobo + fee
  const kobo = toKobo(amount)
  const needNin = c.rules.nin_required && !c.nin_verified

  const join = useOfficerAction(
    () => actingMoney(c.id, 'post', '/coop/join', { amount_kobo: kobo, nin_bypass: needNin, customer_present: true },
      { title: 'Confirm with your PIN', message: `Enter your 4-digit PIN to join ${c.name} with ${formatNaira(kobo)} from your wallet.` }, 'Joining the cooperative…'),
    { success: `${c.name} is now a member`, onSuccess: () => { haptic('success'); fireConfetti({ count: 90, duration: 1800 }); onClose() } },
  )

  const verifyFirst = needNin && choice === 'verify'
  const ready = kobo >= minTotal && present && (!needNin || choice !== null)

  return (
    <Sheet open={open} onClose={onClose} title={`Join ${c.name}`}>
      <p className="text-xs leading-relaxed text-green-600 dark:text-night-200">
        You pay from your own wallet. The membership and the money belong to the customer, and payouts go straight to them.
      </p>
      <div className="mt-4"><Field label="Joining amount" hint={<>Minimum {formatNaira(minTotal)}{fee ? ` (includes a ${formatNaira(fee)} membership fee)` : ''}.</>}>
        <MoneyInput value={amount} onChange={setAmount} autoFocus />
      </Field></div>
      <div className="mt-3"><PaidFrom amountKobo={kobo || undefined} /></div>

      {needNin && (
        <div className="mt-4">
          <p className="mb-2 text-xs font-bold text-green-800 dark:text-night-100">This customer's NIN is not verified yet</p>
          <div className="grid grid-cols-2 gap-2">
            {([['verify', 'Verify NIN now', 'Opens their account and unlocks everything'], ['skip', 'Skip for now', 'They can only pay money in']] as const).map(([k, t, s]) => (
              <button key={k} onClick={() => setChoice(k)} aria-pressed={choice === k}
                className={cn('rounded-2xl border-2 p-3 text-left transition-colors', choice === k ? 'border-green-600 bg-green-50 dark:bg-green-900/20' : 'border-green-200 dark:border-night-500')}>
                <p className="text-sm font-extrabold text-green-900 dark:text-white">{t}</p>
                <p className="mt-0.5 text-[11px] leading-snug text-green-600 dark:text-night-200">{s}</p>
              </button>
            ))}
          </div>
          {choice === 'skip' && (
            <p className="mt-2 flex gap-2 rounded-xl bg-amber-50 p-3 text-[11px] font-semibold leading-snug text-amber-900 dark:bg-amber-500/10 dark:text-amber-200">
              <AlertTriangle className="h-4 w-4 shrink-0" /> Until the NIN is verified they cannot withdraw, borrow, guarantee anyone or be guaranteed. They can only pay in.
            </p>
          )}
        </div>
      )}

      <div className="mt-4"><Consent checked={present} onChange={setPresent}>The customer is with me, agreed to join, and handed me this cash.</Consent></div>
      <div className="mt-4">
        {verifyFirst
          ? <FlowButton onClick={() => { onClose(); onVerifyNin() }} disabled={!present}><Fingerprint className="h-4 w-4" />Verify NIN first</FlowButton>
          : <FlowButton onClick={() => join.mutate()} loading={join.isPending} disabled={!ready}>Join with {kobo ? formatNaira(kobo) : '…'}</FlowButton>}
      </div>
    </Sheet>
  )
}

/* ───────────────────────── pay in ───────────────────────── */
export function PayInSheet({ open, onClose, c }: SheetProps) {
  const [amount, setAmount] = useState('')
  useEffect(() => { if (open) setAmount('') }, [open])
  const kobo = toKobo(amount)
  const pay = useOfficerAction(
    () => actingMoney(c.id, 'post', '/coop/contributions', { amount_kobo: kobo },
      { title: 'Confirm with your PIN', message: `Enter your 4-digit PIN to add ${formatNaira(kobo)} to ${c.name}'s cooperative contribution.` }, 'Adding to the cooperative…'),
    { success: `${formatNaira(kobo)} added for ${c.name}`, onSuccess: () => { haptic('success'); onClose() } },
  )
  return (
    <Sheet open={open} onClose={onClose} title="Add money">
      <p className="text-xs leading-relaxed text-green-600 dark:text-night-200">Put the cash the customer gave you into your wallet first, then add it to their contribution here.</p>
      <div className="mt-4"><Field label="Amount"><MoneyInput value={amount} onChange={setAmount} autoFocus /></Field></div>
      <div className="mt-3"><PaidFrom amountKobo={kobo || undefined} /></div>
      <div className="mt-4"><FlowButton onClick={() => pay.mutate()} loading={pay.isPending} disabled={kobo < 100}>Add {kobo ? formatNaira(kobo) : '…'}</FlowButton></div>
    </Sheet>
  )
}

/* ───────────────────────── withdraw ───────────────────────── */
export function WithdrawSheet({ open, onClose, c, onNeedPayout }: SheetProps & { onNeedPayout: () => void }) {
  const [amount, setAmount] = useState('')
  const [present, setPresent] = useState(false)
  const [pv, setPv] = useState<WithdrawPreview | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  useEffect(() => { if (open) { setAmount(''); setPresent(false); setPv(null); setErr('') } }, [open])
  const kobo = toKobo(amount)

  const preview = async () => {
    setBusy(true); setErr('')
    try {
      const { data } = await api.post<WithdrawPreview>('/coop/withdrawals', { amount_kobo: kobo, confirm: false }, { headers: { 'X-Acting-As': c.id, 'X-Customer-Present': '1' } })
      setPv(data)
    } catch (e) { setErr(getErrorMessage(e)) } finally { setBusy(false) }
  }
  const send = useOfficerAction(
    () => actingMoney(c.id, 'post', '/coop/withdrawals', { amount_kobo: kobo, confirm: true },
      { title: 'Confirm with your PIN', message: `Enter your 4-digit PIN to withdraw ${formatNaira(kobo)} for ${c.name}. It is paid to their own bank account.` }, 'Sending the request…'),
    { success: 'Withdrawal requested', onSuccess: () => { haptic('success'); onClose() } },
  )

  return (
    <Sheet open={open} onClose={onClose} title="Withdraw for customer">
      <AnimatedSize>
        <AnimatePresence initial={false} mode="popLayout">
          {!pv ? (
            <motion.div key="amount" {...paneMotion}>
              <p className="text-xs leading-relaxed text-green-600 dark:text-night-200">The money is paid to the customer's own bank account, never to you.</p>
              <div className="mt-4"><Field label="Amount to take out" hint={`Contribution: ${formatNaira(c.balance_kobo)}`}><MoneyInput value={amount} onChange={setAmount} autoFocus /></Field></div>
              <Err text={err} />
              <div className="mt-4"><FlowButton onClick={preview} loading={busy} disabled={kobo < 100}>See what they receive</FlowButton></div>
            </motion.div>
          ) : (
            <motion.div key="review" {...paneMotion}>
              <div className="rounded-2xl bg-green-50 p-4 dark:bg-night-600">
                <Row k="Taking out" v={formatNaira(pv.amount_kobo)} />
                {pv.charge_kobo > 0 && <Row k="Early withdrawal charge" v={`- ${formatNaira(pv.charge_kobo)}`} warn />}
                {!!pv.sms_charge_kobo && <Row k="Text alert fees" v={`- ${formatNaira(pv.sms_charge_kobo)}`} warn />}
                <div className="my-2 h-px bg-green-200 dark:bg-night-400" />
                <Row k="Customer receives" v={formatNaira(pv.you_receive_kobo)} big />
              </div>
              {pv.account ? (
                <p className="mt-3 flex items-center gap-2 text-xs font-semibold text-green-800 dark:text-night-100"><Landmark className="h-4 w-4" />{pv.account.bank_name} · {pv.account.account_number} · {pv.account.account_name}</p>
              ) : pv.needs_bank ? (
                <div className="mt-3 rounded-2xl bg-amber-50 p-3 text-xs font-semibold text-amber-900 dark:bg-amber-500/10 dark:text-amber-200">
                  There is no payout account yet. <button onClick={() => { onClose(); onNeedPayout() }} className="underline">Set the payout account</button> first.
                </div>
              ) : null}
              <div className="mt-3"><Consent checked={present} onChange={setPresent}>The customer is with me and asked for this withdrawal.</Consent></div>
              <div className="mt-4 space-y-1">
                <FlowButton onClick={() => send.mutate()} loading={send.isPending} disabled={!present || !!pv.needs_bank}>Withdraw {formatNaira(pv.amount_kobo)}</FlowButton>
                <FlowButton variant="text" onClick={() => setPv(null)} disabled={send.isPending}>Change amount</FlowButton>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </AnimatedSize>
    </Sheet>
  )
}

function Row({ k, v, warn, big }: { k: string; v: string; warn?: boolean; big?: boolean }) {
  return (
    <div className="flex items-baseline justify-between py-0.5">
      <span className={cn('text-xs', big ? 'font-extrabold text-green-900 dark:text-white' : 'text-green-700 dark:text-night-200')}>{k}</span>
      <span className={cn(big ? 'text-xl font-extrabold text-green-900 dark:text-white' : 'text-sm font-bold', warn ? 'text-amber-700 dark:text-amber-300' : !big && 'text-green-900 dark:text-white')}>{v}</span>
    </div>
  )
}

/* ───────────────────────── NIN ───────────────────────── */
type NinStage = 'enter' | 'checking' | 'review' | 'done'

export function NinSheet({ open, onClose, c, onDone }: SheetProps & { onDone?: () => void }) {
  const [stage, setStage] = useState<NinStage>('enter')
  const [nin, setNin] = useState('')
  const [pv, setPv] = useState<NinPreview | null>(null)
  const [present, setPresent] = useState(false)
  const [accept, setAccept] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [result, setResult] = useState<{ verified_name: string; name_changed: boolean } | null>(null)
  useEffect(() => { if (open) { setStage('enter'); setNin(''); setPv(null); setPresent(false); setAccept(false); setErr(''); setResult(null) } }, [open])
  const refresh = useOfficerAction(async () => null)

  const check = async () => {
    if (nin.length !== 11 || busy) return
    setBusy(true); setErr(''); setStage('checking')
    const minimum = new Promise((r) => setTimeout(r, 1200))
    try {
      const [{ data }] = await Promise.all([api.post<NinPreview>(`/coop/officer/customers/${c.id}/nin/preview`, { nin }), minimum])
      setPv(data); setStage('review')
    } catch (e) { await minimum; setErr(getErrorMessage(e)); setStage('enter'); haptic('error') } finally { setBusy(false) }
  }

  const confirm = async () => {
    if (!pv || busy) return
    setBusy(true); setErr('')
    try {
      const r = await withPin((pin) => api.post(`/coop/officer/customers/${c.id}/nin/confirm`, { nin, proof: pv.proof, customer_present: true, accept_name: !pv.name_matches && accept, pin }).then((x) => x.data),
        { title: 'Confirm with your PIN', message: `Enter your 4-digit PIN to verify ${c.name}'s NIN.`, skipKyc: true })
      setResult(r); setStage('done'); haptic('success'); fireConfetti({ count: 110, duration: 2000 })
      refresh.mutate(undefined as never)
      onDone?.()
    } catch (e) { if (!isPinCancelled(e)) { setErr(getErrorMessage(e)); haptic('error') } } finally { setBusy(false) }
  }

  const mismatch = !!pv && !pv.name_matches
  return (
    <Sheet open={open} onClose={onClose} title="Verify NIN">
      <AnimatedSize>
        <AnimatePresence initial={false} mode="popLayout">
          {stage === 'enter' && (
            <motion.div key="enter" {...paneMotion}>
              <p className="text-xs leading-relaxed text-green-600 dark:text-night-200">Enter the customer's 11-digit NIN. When it checks out, their account is opened straight away, even before they have a phone.</p>
              <div className="mt-5"><CodeBoxes value={nin} onChange={(v) => { setNin(v); setErr('') }} length={11} autoFocus invalid={!!err} /></div>
              <Err text={err} />
              <div className="mt-5"><FlowButton onClick={check} disabled={nin.length !== 11}>Check NIN</FlowButton></div>
            </motion.div>
          )}
          {stage === 'checking' && (
            <motion.div key="checking" {...paneMotion} className="flex flex-col items-center py-8" role="status">
              <div className="relative flex h-24 w-24 items-center justify-center rounded-full bg-green-900 dark:bg-night-500">
                <motion.span className="absolute inset-0 rounded-full border-4 border-green-300/60" animate={{ scale: [1, 1.45], opacity: [0.7, 0] }} transition={{ duration: 1.3, repeat: Infinity, ease: 'easeOut' }} />
                <Fingerprint className="h-11 w-11 text-green-200" />
              </div>
              <p className="mt-5 flex items-center gap-2 text-sm font-bold text-green-900 dark:text-white"><ScanLine className="h-4 w-4" /> Checking official records…</p>
            </motion.div>
          )}
          {stage === 'review' && pv && (
            <motion.div key="review" {...paneMotion}>
              <div className={cn('rounded-2xl p-4', mismatch ? 'bg-amber-50 dark:bg-amber-500/10' : 'bg-green-50 dark:bg-night-600')}>
                <p className="text-[11px] font-bold uppercase tracking-wide text-green-600 dark:text-night-300">Name on NIN {pv.id_masked}</p>
                <p className="mt-1 text-xl font-extrabold text-green-950 dark:text-white">{pv.verified_name}</p>
                {mismatch
                  ? <p className="mt-2 flex items-start gap-1.5 text-xs font-semibold text-amber-800 dark:text-amber-200"><ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />You registered them as <b>{pv.registered_name}</b>. The names are different.</p>
                  : <p className="mt-2 flex items-center gap-1.5 text-xs font-semibold text-green-700 dark:text-green-300"><ShieldCheck className="h-4 w-4" />Matches the name you registered</p>}
              </div>
              {mismatch && (
                <div className="mt-3">
                  <p className="mb-2 text-[11px] leading-relaxed text-green-700 dark:text-night-200">
                    If you continue, <b>{pv.verified_name}</b> becomes the customer's name everywhere in the cooperative and on their account when they sign in. You will still see <b>{pv.registered_name}</b> in your customer list.
                  </p>
                  <Consent checked={accept} onChange={setAccept}>This is the same person, and I agree their NIN name will be used for their account.</Consent>
                </div>
              )}
              <div className="mt-3"><Consent checked={present} onChange={setPresent}>The customer is with me and agreed to this NIN being verified.</Consent></div>
              <Err text={err} />
              <div className="mt-4 space-y-1">
                <FlowButton onClick={confirm} loading={busy} disabled={!present || (mismatch && !accept)}>Verify with my PIN</FlowButton>
                <FlowButton variant="text" onClick={() => { setStage('enter'); setPv(null); setNin(''); setErr('') }} disabled={busy}>Use a different NIN</FlowButton>
              </div>
            </motion.div>
          )}
          {stage === 'done' && (
            <motion.div key="done" {...paneMotion} className="py-4 text-center">
              <div className="mx-auto mb-4 flex h-24 w-24 items-center justify-center"><CheckDraw size={96} /></div>
              <h3 className="text-xl font-extrabold text-green-950 dark:text-white">{c.name} is verified</h3>
              <p className="mx-auto mt-2 max-w-xs text-sm leading-relaxed text-green-700 dark:text-night-200">
                Their account is open{result?.name_changed ? <> in the name <b>{result.verified_name}</b></> : ''}. They are now free to request loans and guarantee other members.
              </p>
              <div className="mt-5"><FlowButton onClick={onClose}>Done</FlowButton></div>
            </motion.div>
          )}
        </AnimatePresence>
      </AnimatedSize>
    </Sheet>
  )
}

/* ───────────────────────── text alerts ───────────────────────── */
export function AlertsSheet({ open, onClose, c }: SheetProps) {
  const { data: sms, isLoading } = useActingSms(c.id, open)
  const [agreed, setAgreed] = useState(false)
  useEffect(() => { if (open) setAgreed(false) }, [open])
  const set = useOfficerAction((enabled: boolean) => actingCall(c.id, 'put', '/coop/sms', { enabled, accept_charge: enabled && agreed }),
    { success: undefined, onSuccess: (_r) => haptic('success') })

  return (
    <Sheet open={open} onClose={onClose} title="Cooperative text alerts">
      {isLoading || !sms ? <div className="h-32 animate-pulse rounded-2xl bg-green-100 dark:bg-night-600" /> : (
        <>
          <div className="flex items-center gap-3 rounded-2xl bg-green-50 p-4 dark:bg-night-600">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-white text-green-700 dark:bg-night-500 dark:text-night-100"><BellRing className="h-5 w-5" /></span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-extrabold text-green-900 dark:text-white">{sms.enabled ? 'Alerts are on' : 'Alerts are off'}</p>
              <p className="text-[11px] text-green-600 dark:text-night-200">A text for every cooperative payment and payout.</p>
            </div>
            {sms.enabled && <Switch on label="Cooperative alerts" onChange={() => set.mutate(false)} disabled={set.isPending} />}
          </div>
          <div className="mt-3 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-xs leading-relaxed text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
            <p className="font-extrabold">How the fee works</p>
            <p className="mt-1">{sms.text}</p>
            {sms.enabled && sms.pays_from === 'payout' && sms.accrued_kobo > 0 && <p className="mt-2 font-bold">Added up so far: {formatNaira(sms.accrued_kobo)}</p>}
          </div>
          {!sms.has_phone && <p className="mt-3 text-xs font-semibold text-red-600">This customer has no phone number on file to send texts to.</p>}
          {!sms.enabled && sms.has_phone && (
            <>
              <div className="mt-3"><Consent checked={agreed} onChange={setAgreed}>I explained the fee and the customer agrees to it.</Consent></div>
              <div className="mt-4"><FlowButton onClick={() => set.mutate(true)} loading={set.isPending} disabled={!agreed}>Turn on alerts</FlowButton></div>
            </>
          )}
        </>
      )}
    </Sheet>
  )
}

/* ───────────────────────── details the officer adds later ───────────────────────── */
export function DetailsSheet({ open, onClose, c }: SheetProps) {
  const [bank, setBank] = useState<Bank | null>(null)
  const [pick, setPick] = useState(false)
  const [acct, setAcct] = useState('')
  const [kin, setKin] = useState('')
  const [kinPhone, setKinPhone] = useState('')
  const [stateRes, setStateRes] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const refresh = useOfficerAction(async () => null)
  useEffect(() => {
    if (!open) return
    setBank(c.bank ? { name: c.bank.bank_name, code: c.bank.bank_code } : null); setAcct(c.bank?.account_number ?? '')
    setKin(c.next_of_kin_name ?? ''); setKinPhone(c.next_of_kin_phone ?? ''); setStateRes(c.state_of_residence ?? ''); setErr('')
  }, [open, c])

  const locked = !c.can_edit
  const save = async () => {
    const body: Record<string, string> = {}
    if (bank && acct && (acct !== c.bank?.account_number || bank.code !== c.bank?.bank_code)) { body.bank_code = bank.code; body.bank_name = bank.name; body.account_number = acct }
    if (kin.trim() !== (c.next_of_kin_name ?? '')) body.next_of_kin_name = kin.trim()
    if (kinPhone.trim() !== (c.next_of_kin_phone ?? '')) body.next_of_kin_phone = kinPhone.trim()
    if (stateRes.trim() !== (c.state_of_residence ?? '')) body.state_of_residence = stateRes.trim()
    if (!Object.keys(body).length) { onClose(); return }
    setBusy(true); setErr('')
    try {
      await withPin((pin) => api.patch(`/coop/officer/customers/${c.id}/details`, { ...body, pin }),
        { title: 'Confirm with your PIN', message: `Enter your 4-digit PIN to save ${c.name}'s details.`, skipKyc: true })
      refresh.mutate(undefined as never)
      haptic('success'); onClose()
    } catch (e) { if (!isPinCancelled(e)) { setErr(getErrorMessage(e)); haptic('error') } } finally { setBusy(false) }
  }

  return (
    <Sheet open={open} onClose={onClose} title="Customer details">
      {locked ? (
        <p className="rounded-2xl bg-green-50 p-4 text-sm font-semibold text-green-800 dark:bg-night-600 dark:text-night-100">This customer now signs in on their own, so their details are theirs to change.</p>
      ) : (
        <>
          <p className="text-xs leading-relaxed text-green-600 dark:text-night-200">
            Add what was missed at registration. The customer sees all of it when they first sign in and can change it. You can edit until they have signed in on their own {c.logins_left > 0 ? `${c.logins_left} more time${c.logins_left === 1 ? '' : 's'}` : 'a few more times'}.
          </p>
          <div className="mt-4 space-y-3">
            <Field label="Bank account">
              <button onClick={() => setPick(true)} className={cn(inputCls, 'flex items-center gap-2 text-left')}><Landmark className="h-4 w-4 text-green-600" />{bank ? bank.name : 'Choose bank'}</button>
            </Field>
            <Field label="Account number" hint="We look up the account name for you."><input value={acct} onChange={(e) => setAcct(e.target.value.replace(/\D/g, '').slice(0, 10))} inputMode="numeric" placeholder="10 digits" className={inputCls} /></Field>
            <Field label="Next of kin"><input value={kin} onChange={(e) => setKin(e.target.value)} placeholder="Full name" className={inputCls} /></Field>
            <Field label="Next of kin phone"><input value={kinPhone} onChange={(e) => setKinPhone(e.target.value.replace(/[^\d+]/g, '').slice(0, 14))} inputMode="tel" placeholder="080..." className={inputCls} /></Field>
            <Field label="State"><input value={stateRes} onChange={(e) => setStateRes(e.target.value)} placeholder="e.g. Enugu" className={inputCls} /></Field>
          </div>
          <Err text={err} />
          <div className="mt-4"><FlowButton onClick={save} loading={busy}><Pencil className="h-4 w-4" />Save details</FlowButton></div>
        </>
      )}
      <BankPickerModal open={pick} onClose={() => setPick(false)} onSelect={(b) => { setBank(b); setPick(false) }} selectedCode={bank?.code} />
    </Sheet>
  )
}

/* ───────────────────────── payout account for the cooperative ───────────────────────── */
export function PayoutSheet({ open, onClose, c }: SheetProps) {
  const [present, setPresent] = useState(false)
  const [other, setOther] = useState(false)
  const [bank, setBank] = useState<Bank | null>(null)
  const [pick, setPick] = useState(false)
  const [acct, setAcct] = useState('')
  useEffect(() => { if (open) { setPresent(false); setOther(false); setBank(null); setAcct('') } }, [open])
  const cur = useQuery({ queryKey: ['coop-officer', c.id, 'bank'], enabled: open, queryFn: async () => (await api.get('/coop/bank', { headers: { 'X-Acting-As': c.id } })).data as { bank: { bank_name: string; account_number: string; account_name: string; name_match: boolean } | null } })
  const useProfile = useOfficerAction(() => actingCall(c.id, 'post', '/coop/bank/from-profile'), { success: 'Payout account set', onSuccess: onClose })
  const saveOther = useOfficerAction(() => actingCall(c.id, 'put', '/coop/bank', { bank_code: bank!.code, bank_name: bank!.name, account_number: acct }), { success: 'Payout account saved', onSuccess: onClose })
  const current = cur.data?.bank

  return (
    <Sheet open={open} onClose={onClose} title="Payout account">
      <p className="text-xs leading-relaxed text-green-600 dark:text-night-200">Where the cooperative pays this customer. It is always their own account.</p>
      {current && (
        <p className="mt-3 flex items-center gap-2 rounded-2xl bg-green-50 p-3 text-xs font-semibold text-green-800 dark:bg-night-600 dark:text-night-100"><Landmark className="h-4 w-4" />Now: {current.bank_name} · {current.account_number} · {current.account_name}</p>
      )}
      <div className="mt-3"><Consent checked={present} onChange={setPresent}>The customer is with me and chose this payout account.</Consent></div>
      <div className="mt-4 space-y-2">
        {c.bank && !other && (
          <FlowButton onClick={() => useProfile.mutate()} loading={useProfile.isPending} disabled={!present}>Use the registered account ••••{c.bank.account_number.slice(-4)}</FlowButton>
        )}
        {!other
          ? <FlowButton variant="ghost" onClick={() => setOther(true)} disabled={!present}>Use a different account</FlowButton>
          : (
            <div className="space-y-3">
              <button onClick={() => setPick(true)} className={cn(inputCls, 'flex items-center gap-2 text-left')}><Landmark className="h-4 w-4 text-green-600" />{bank ? bank.name : 'Choose bank'}</button>
              <input value={acct} onChange={(e) => setAcct(e.target.value.replace(/\D/g, '').slice(0, 10))} inputMode="numeric" placeholder="Account number" className={inputCls} />
              <FlowButton onClick={() => saveOther.mutate()} loading={saveOther.isPending} disabled={!present || !bank || acct.length !== 10}>Save payout account</FlowButton>
            </div>
          )}
      </div>
      <BankPickerModal open={pick} onClose={() => setPick(false)} onSelect={(b) => { setBank(b); setPick(false) }} selectedCode={bank?.code} />
    </Sheet>
  )
}
