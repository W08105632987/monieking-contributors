import { useState } from 'react'
import { motion } from 'framer-motion'
import { pageFade } from '@/lib/motion'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ShieldCheck } from 'lucide-react'
import { formatNaira } from '@/lib/utils'
import { FREQ, bpsText, post, useGAction, useGQ } from '../api'
import { GroupCelebration } from '../Celebration'
import { BigButton, Card, GroupsPage, SectionTitle, Skel } from '../ui'

interface Preview { group: { id: string; name: string; purpose: string | null; status: string }; digest: string; terms: any }

/** Everything a person must read before joining: the plan, the exit and refund terms, and every charge. Joining is accepting them. */
export default function JoinGroupPage() {
  const nav = useNavigate()
  const [sp] = useSearchParams()
  const token = sp.get('token') ?? ''
  const { data, error } = useGQ<Preview>('join', '/groups/join/preview', { token }, !!token)
  const [joined, setJoined] = useState<string | null>(null)   // the group id once we are in: shows the welcome, then opens the group
  const join = useGAction(() => post('/groups/join', { token, digest: data!.digest }), { onSuccess: (r: any) => setJoined(r.group_id) })
  const t = data?.terms
  const plan = t?.plan
  return (
    <GroupsPage title="Join a group" subtitle="Read the terms first" back="/groups">
      {joined && <GroupCelebration eyebrow="You're in" title="Welcome to the group!" name={data?.group.name} body="Your place is saved. Here is where you can see what is due and who has paid." cta="Open my group" onDone={() => nav(`/groups/${joined}`, { replace: true })} />}
      {!token ? <Card>This invitation link is incomplete. Ask the group's admin to send it again.</Card> : error ? <Card><p className="font-bold text-red-700">This invitation is invalid or has expired.</p><p className="mt-1 text-xs text-green-700">Ask the group's admin for a new one.</p></Card> : !data ? <Skel h="h-48" /> : (
        <motion.div className="space-y-3 pb-6" {...pageFade}>
          <Card>
            <p className="text-lg font-extrabold text-green-900 dark:text-white">{data.group.name}</p>
            {data.group.purpose && <p className="text-sm text-green-700 dark:text-night-200">{data.group.purpose}</p>}
          </Card>
          <SectionTitle>The contribution plan</SectionTitle>
          <Card>
            {plan ? (
              <ul className="space-y-1 text-sm text-green-900 dark:text-white">
                <li>You pay <b>{formatNaira(plan.amount_kobo)}</b>, {FREQ[plan.frequency].toLowerCase()}, for {plan.cycles_count} payments.</li>
                <li>First payment due <b>{plan.start_date}</b>. Last on {plan.end_date}.</li>
                <li>The group is aiming for <b>{formatNaira(plan.target_kobo)}</b>.</li>
                <li>Grace period: {plan.grace_days} day(s). Part payments {plan.allow_partial ? 'are allowed' : 'are not allowed'}. Extra money {plan.allow_overpay ? 'carries to your next payment' : 'is not accepted'}.</li>
                <li>Missing a payment shows as overdue and sends reminders. There are no automatic penalties.</li>
              </ul>
            ) : <p className="text-sm text-green-700">The plan has not been set yet.</p>}
          </Card>
          <SectionTitle>If you leave, or the group closes</SectionTitle>
          <Card>
            <p className="whitespace-pre-wrap text-sm text-green-900 dark:text-white">{t.exit_policy_text || 'The group has not written its exit terms yet.'}</p>
            <p className="mt-2 text-xs text-green-700 dark:text-night-200">Leaving charge kept by the group: <b>{bpsText(t.exit_charge_bps)}</b>. Your share is worked out from what you paid in, and shown to you and the officers before anything is approved. Nobody loses their money just for leaving.</p>
          </Card>
          <SectionTitle>Charges</SectionTitle>
          <Card>
            <ul className="space-y-1 text-sm text-green-900 dark:text-white">
              <li>Every payment out of the group has a <b>{bpsText(t.withdrawal_fee_bps)}</b> charge, paid by whoever receives the money. You see it before anything is confirmed.</li>
              <li>{t.contribution_fee_mode === 'none' ? 'There is no charge when you pay in.' : `Paying in has a charge (${t.contribution_fee_mode === 'on_top' ? 'added to what you pay' : 'taken from what you pay'}). It is shown before you confirm.`}</li>
              <li>Money leaves the group only when {t.group_approvals_required} officers other than the requester approve, and then MonieKing approves and pays it. Your group balance is always visible.</li>
            </ul>
          </Card>
          <div className="flex items-start gap-2 rounded-xl bg-green-100 p-3 text-xs text-green-800 dark:bg-night-700 dark:text-night-100"><ShieldCheck className="mt-0.5 h-4 w-4 flex-shrink-0" /><p>Joining a group does not make you a member of the MonieKing Cooperative. By joining you accept these terms.</p></div>
          <BigButton loading={join.isPending} onClick={() => join.mutate(undefined)}>I have read the terms. Join the group</BigButton>
        </motion.div>
      )}
    </GroupsPage>
  )
}
