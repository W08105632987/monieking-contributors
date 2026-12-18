import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BellRing, Fingerprint, ShieldAlert } from 'lucide-react'
import toast from '@/lib/notify'
import { api, getErrorMessage } from '@/lib/api'
import { haptic } from '@/lib/haptics'
import { formatNaira } from '@/lib/utils'
import { FlowButton } from '@/components/flow'
import { Card, Sheet } from './ui'
import { Consent, Switch } from './officer/parts'
import type { SmsInfo } from './officer/officerApi'
import type { MemberSummary } from './api'

/** Shown to a member an officer joined who has not verified their NIN: what it blocks, and the way to fix it. */
export function NinNotice({ m }: { m: MemberSummary }) {
  const nav = useNavigate()
  if (!m.restricted) return null
  return (
    <div className="mb-3 rounded-2xl border border-amber-300 bg-amber-50 p-4 dark:border-amber-500/30 dark:bg-amber-500/10">
      <div className="flex gap-3">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-amber-200 text-amber-900 dark:bg-amber-500/20 dark:text-amber-200"><ShieldAlert className="h-5 w-5" /></span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-extrabold text-amber-950 dark:text-amber-100">Verify your NIN to unlock everything</p>
          <p className="mt-0.5 text-xs leading-relaxed text-amber-900 dark:text-amber-200">Until then you can only pay money in. Loans, guaranteeing, being guaranteed and withdrawals open once your NIN is verified.</p>
        </div>
      </div>
      <div className="mt-3"><FlowButton onClick={() => nav('/customer/kyc')}><Fingerprint className="h-4 w-4" />Verify my NIN</FlowButton></div>
    </div>
  )
}

/** The member's own switch for cooperative text alerts, with the fee spelled out before it goes on. */
export function AlertsCard() {
  const qc = useQueryClient()
  const { data: sms } = useQuery<SmsInfo>({ queryKey: ['coop', 'sms'], queryFn: async () => (await api.get('/coop/sms')).data })
  const [ask, setAsk] = useState(false)
  const [agreed, setAgreed] = useState(false)
  const set = useMutation({
    mutationFn: async (enabled: boolean) => (await api.put('/coop/sms', { enabled, accept_charge: enabled })).data,
    onSuccess: (_d, enabled) => { qc.invalidateQueries({ queryKey: ['coop'] }); haptic('success'); toast.success(enabled ? 'Text alerts are on' : 'Text alerts are off'); setAsk(false); setAgreed(false) },
    onError: (e) => toast.error(getErrorMessage(e)),
  })
  if (!sms) return null
  return (
    <>
      <Card>
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-green-100 text-green-700 dark:bg-night-600 dark:text-night-100"><BellRing className="h-5 w-5" /></span>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-extrabold text-green-900 dark:text-white">Text alerts</p>
            <p className="text-xs text-green-600 dark:text-night-300">{sms.enabled ? 'On. A text for each cooperative payment.' : 'Get a text for each cooperative payment.'}</p>
          </div>
          <Switch on={sms.enabled} label="Cooperative text alerts" disabled={set.isPending || !sms.has_phone}
            onChange={(v) => (v ? setAsk(true) : set.mutate(false))} />
        </div>
        {sms.enabled && sms.pays_from === 'payout' && sms.accrued_kobo > 0 && <p className="mt-2 text-xs font-semibold text-amber-700 dark:text-amber-300">Fees so far: {formatNaira(sms.accrued_kobo)}. Taken off your next payout.</p>}
      </Card>
      <Sheet open={ask} onClose={() => setAsk(false)} title="Turn on text alerts?">
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-relaxed text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
          <p className="font-extrabold">This costs money</p>
          <p className="mt-1 text-xs">{sms.text}</p>
        </div>
        <div className="mt-3"><Consent checked={agreed} onChange={setAgreed}>I understand each text is charged, and I want the alerts.</Consent></div>
        <div className="mt-4 space-y-1">
          <FlowButton onClick={() => set.mutate(true)} loading={set.isPending} disabled={!agreed}>Turn on alerts</FlowButton>
          <FlowButton variant="text" onClick={() => setAsk(false)}>Not now</FlowButton>
        </div>
      </Sheet>
    </>
  )
}
