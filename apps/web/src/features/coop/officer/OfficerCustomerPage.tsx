import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { isAxiosError } from 'axios'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowDownToLine, BellRing, BadgeCheck, Fingerprint, Landmark, Plus, ShieldAlert, Sparkles, PenLine, UserPlus, Lock } from 'lucide-react'
import { cn, formatNaira } from '@/lib/utils'
import { EASE_OUT } from '@/lib/motion'
import { FlowButton } from '@/components/flow'
import { Card, CoopPage, Empty, LoadError, Pill, SectionTitle, Skel } from '../ui'
import { initials } from './parts'
import { useActingMe, useOfficerCustomer } from './officerApi'
import { AlertsSheet, DetailsSheet, JoinSheet, NinSheet, PayInSheet, PayoutSheet, WithdrawSheet } from './sheets'
import { InviteSheet, InvitesBlock, LoanSheet, LoansBlock, NewLoanSheet } from './loans'
import { AddCustomerSheet } from './AddCustomerSheet'

type Sheet = 'join' | 'pay' | 'withdraw' | 'nin' | 'alerts' | 'details' | 'payout' | 'newloan' | null

const rise = (i: number) => ({ initial: { opacity: 0, y: 12 }, animate: { opacity: 1, y: 0, transition: { duration: 0.3, ease: EASE_OUT, delay: i * 0.04 } } })

/** One customer, as their officer: join them, pay in, withdraw, loans, alerts, details. The customer is the member; the officer's wallet and PIN do the paying. */
export default function OfficerCustomerPage() {
  const { customerId } = useParams()
  const { data: c, isLoading, isError, error, refetch } = useOfficerCustomer(customerId)
  const member = !!c?.is_member
  const { data: me } = useActingMe(customerId, member)
  const [sheet, setSheet] = useState<Sheet>(null)
  const [afterNin, setAfterNin] = useState<'join' | null>(null)
  const [loanId, setLoanId] = useState<string | null>(null)
  const [inviteId, setInviteId] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const close = () => setSheet(null)

  // Not in her list (they signed up on their own): offer to add them instead of a dead end.
  if (isError && isAxiosError(error) && error.response?.status === 404 && customerId) {
    return (
      <CoopPage title="Customer" back="/officer/coop">
        <Empty icon={<UserPlus className="h-7 w-7" />} title="Not in your cooperative list"
          text="This customer signed up on their own, so they are not in your list yet. If they are with you, add them to run their cooperative with them." />
        <div className="mt-4"><FlowButton onClick={() => setAdding(true)}><UserPlus className="h-4 w-4" />Add to my list</FlowButton></div>
        <AddCustomerSheet open={adding} onClose={() => { setAdding(false); refetch() }} customer={{ id: customerId, name: 'This customer', phone: null }} />
      </CoopPage>
    )
  }
  if (isError) return <CoopPage title="Customer" back="/officer/coop"><LoadError error={error} onRetry={() => refetch()} /></CoopPage>
  if (isLoading || !c) return <CoopPage title="Customer" back="/officer/coop"><div className="space-y-3"><Skel h="h-44" /><Skel h="h-28" /><Skel h="h-28" /></div></CoopPage>

  const verified = c.nin_verified
  const own = !!c.own_account
  const restricted = c.restricted
  const history = (me?.history ?? []).slice(0, 8)

  return (
    <CoopPage title={c.name} subtitle={c.phone ?? undefined} back="/officer/coop">
      {/* hero */}
      <motion.div {...rise(0)} className="overflow-hidden rounded-3xl bg-gradient-to-br from-green-800 to-green-950 p-5 text-white shadow-card">
        <div className="flex items-center gap-3">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-white/15 text-base font-extrabold">{initials(c.name)}</span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-base font-extrabold">{c.name}</p>
            <p className="truncate text-xs text-green-200">{own ? 'Has their own app account' : verified && c.verified_name && c.verified_name !== c.name ? `NIN name: ${c.verified_name}` : 'Managed by you'}</p>
          </div>
          {verified ? <BadgeCheck className="h-6 w-6 text-amber-300" aria-label="NIN verified" /> : null}
        </div>
        <div className="mt-5">
          <p className="text-[11px] font-bold uppercase tracking-wide text-green-300">{member ? 'Cooperative contribution' : 'Not a member yet'}</p>
          <p className="mt-0.5 text-4xl font-extrabold tracking-tight">{member ? formatNaira(c.balance_kobo) : '—'}</p>
        </div>
        {member && me && (
          <div className="mt-4 grid grid-cols-2 gap-3 border-t border-white/15 pt-3">
            <div><p className="text-[11px] text-green-300">Free to use</p><p className="text-sm font-extrabold">{formatNaira(me.free_kobo)}</p></div>
            <div><p className="text-[11px] text-green-300">Held for loans</p><p className="text-sm font-extrabold">{formatNaira(me.locked_kobo)}</p></div>
          </div>
        )}
      </motion.div>

      {/* what needs attention */}
      <div className="mt-3 space-y-3">
        {c.locked && (
          <motion.div {...rise(1)} className="flex gap-3 rounded-2xl border border-green-200 bg-white p-4 text-xs leading-relaxed text-green-800 dark:border-night-500 dark:bg-night-700 dark:text-night-100">
            <Lock className="mt-0.5 h-4 w-4 shrink-0" />
            <p>This customer now signs in on their own, so they run their own cooperative. You can still pay money in for them.</p>
          </motion.div>
        )}
        {!verified && (
          <motion.div {...rise(1)} className="rounded-2xl border border-amber-300 bg-amber-50 p-4 dark:border-amber-500/30 dark:bg-amber-500/10">
            <div className="flex gap-3">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-amber-200 text-amber-900 dark:bg-amber-500/20 dark:text-amber-200"><ShieldAlert className="h-5 w-5" /></span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-extrabold text-amber-950 dark:text-amber-100">NIN not verified yet</p>
                <p className="mt-0.5 text-xs leading-relaxed text-amber-900 dark:text-amber-200">Until it is verified they cannot withdraw, request a loan, guarantee anyone or be guaranteed. They can only pay money in.</p>
              </div>
            </div>
            {own
              ? <p className="mt-2 text-xs font-semibold text-amber-900 dark:text-amber-200">They verify their NIN in their own app.</p>
              : !c.locked && <div className="mt-3"><FlowButton onClick={() => setSheet('nin')}><Fingerprint className="h-4 w-4" />Verify NIN now</FlowButton></div>}
          </motion.div>
        )}
        {verified && member && me?.restricted === false && c.is_member && (
          <motion.div {...rise(1)} className="flex items-center gap-2 rounded-2xl bg-green-100 px-4 py-3 text-xs font-bold text-green-800 dark:bg-green-900/20 dark:text-green-300">
            <Sparkles className="h-4 w-4 shrink-0" />Verified. They are free to request loans and guarantee others.
          </motion.div>
        )}
      </div>

      {/* actions */}
      {!member ? (
        <motion.div {...rise(2)} className="mt-4">
          <Card>
            <p className="text-sm font-extrabold text-green-900 dark:text-white">Join the cooperative</p>
            <p className="mt-1 text-xs leading-relaxed text-green-600 dark:text-night-200">Join {c.name} with their cash. You pay from your wallet. They continue from where you stop when they sign in themselves.</p>
            <div className="mt-3"><FlowButton onClick={() => setSheet('join')}><UserPlus className="h-4 w-4" />Join {c.name.split(' ')[0]}</FlowButton></div>
          </Card>
        </motion.div>
      ) : (
        <motion.div {...rise(2)} className="mt-4 grid grid-cols-2 gap-3">
          <Tile icon={Plus} label="Add money" sub="From your wallet" tone="green" onClick={() => setSheet('pay')} />
          <Tile icon={ArrowDownToLine} label="Withdraw" sub={restricted ? 'Needs NIN' : c.locked ? 'Customer only' : 'To their bank'} onClick={() => setSheet('withdraw')} disabled={restricted || c.locked} />
          <Tile icon={BellRing} label="Text alerts" sub={me?.coop_sms_enabled ? 'On' : 'Off'} onClick={() => setSheet('alerts')} disabled={c.locked} />
          <Tile icon={Landmark} label="Payout account" sub={c.coop_bank ? `••••${c.coop_bank.account_number.slice(-4)}` : 'Not set'} onClick={() => setSheet('payout')} disabled={c.locked} />
        </motion.div>
      )}

      {/* details */}
      {!own && <motion.div {...rise(3)} className="mt-3">
        <Card onClick={() => setSheet('details')}>
          <div className="flex items-center gap-3">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-green-100 text-green-700 dark:bg-night-600 dark:text-night-100"><PenLine className="h-5 w-5" /></span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-extrabold text-green-900 dark:text-white">Customer details</p>
              <p className="truncate text-xs text-green-600 dark:text-night-200">
                {[c.bank ? 'Bank added' : 'No bank account', c.next_of_kin_name ? 'Next of kin added' : 'No next of kin'].join(' · ')}
              </p>
            </div>
            {(!c.bank || !c.next_of_kin_name) && !c.locked && <Pill tone="amber">Add</Pill>}
          </div>
        </Card>
      </motion.div>}

      {own && member && (
        <p className="mt-3 rounded-2xl bg-white p-3.5 text-xs leading-relaxed text-green-700 shadow-card dark:bg-night-700 dark:text-night-100">Loans, guarantees and personal details are done by the customer in their own app. You can join them, pay in and withdraw for them.</p>
      )}

      {member && verified && !c.locked && !own && <LoansBlock c={c} onOpen={setLoanId} onNew={() => setSheet('newloan')} />}
      {member && verified && !c.locked && !own && <InvitesBlock c={c} onOpen={setInviteId} />}

      {member && (
        <>
          <SectionTitle>Recent activity</SectionTitle>
          {history.length === 0 ? (
            <Empty icon={<Sparkles className="h-7 w-7" />} title="Nothing yet" text="Payments and payouts show here." />
          ) : (
            <div className="overflow-hidden rounded-2xl border border-green-100 bg-white dark:border-night-500 dark:bg-night-700">
              <AnimatePresence initial={false}>
                {history.map((h, i) => (
                  <div key={h.id} className={cn('flex items-center gap-3 px-4 py-3', i > 0 && 'border-t border-green-50 dark:border-night-600')}>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-bold text-green-900 dark:text-white">{h.note || h.type.replace(/_/g, ' ')}</p>
                      <p className="text-[11px] text-green-500 dark:text-night-300">{new Date(h.at).toLocaleDateString('en-NG', { day: 'numeric', month: 'short' })}</p>
                    </div>
                    <p className={cn('text-sm font-extrabold', h.delta_kobo >= 0 ? 'text-green-700 dark:text-green-300' : 'text-red-600')}>{h.delta_kobo >= 0 ? '+' : '−'}{formatNaira(Math.abs(h.delta_kobo))}</p>
                  </div>
                ))}
              </AnimatePresence>
            </div>
          )}
        </>
      )}
      <div className="h-6" />

      <JoinSheet open={sheet === 'join'} onClose={close} c={c} onVerifyNin={() => { setAfterNin('join'); setSheet('nin') }} />
      <PayInSheet open={sheet === 'pay'} onClose={close} c={c} />
      <WithdrawSheet open={sheet === 'withdraw'} onClose={close} c={c} onNeedPayout={() => setSheet('payout')} />
      <NinSheet open={sheet === 'nin'} onClose={() => { close(); if (afterNin === 'join') { setAfterNin(null); setTimeout(() => setSheet('join'), 250) } }} c={c} />
      <AlertsSheet open={sheet === 'alerts'} onClose={close} c={c} />
      <DetailsSheet open={sheet === 'details'} onClose={close} c={c} />
      <PayoutSheet open={sheet === 'payout'} onClose={close} c={c} />
      <NewLoanSheet open={sheet === 'newloan'} onClose={close} c={c} />
      <LoanSheet open={!!loanId} onClose={() => setLoanId(null)} c={c} loanId={loanId} />
      <InviteSheet open={!!inviteId} onClose={() => setInviteId(null)} c={c} gid={inviteId} />
    </CoopPage>
  )
}

function Tile({ icon: Icon, label, sub, onClick, disabled, tone }: { icon: React.ElementType; label: string; sub: string; onClick: () => void; disabled?: boolean; tone?: 'green' }) {
  return (
    <motion.button whileTap={disabled ? undefined : { scale: 0.97 }} transition={{ duration: 0.12 }} onClick={onClick} disabled={disabled}
      className={cn('rounded-2xl border p-4 text-left shadow-card transition-opacity disabled:opacity-45',
        tone === 'green' ? 'border-green-700 bg-green-800 text-white' : 'border-green-100 bg-white dark:border-night-500 dark:bg-night-700')}>
      <span className={cn('flex h-10 w-10 items-center justify-center rounded-xl', tone === 'green' ? 'bg-white/15' : 'bg-green-100 text-green-700 dark:bg-night-600 dark:text-night-100')}><Icon className="h-5 w-5" /></span>
      <p className={cn('mt-3 text-sm font-extrabold', tone === 'green' ? 'text-white' : 'text-green-900 dark:text-white')}>{label}</p>
      <p className={cn('text-[11px]', tone === 'green' ? 'text-green-200' : 'text-green-600 dark:text-night-200')}>{sub}</p>
    </motion.button>
  )
}
