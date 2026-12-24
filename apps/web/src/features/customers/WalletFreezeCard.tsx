import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { LockKeyhole, Unlock, ShieldAlert } from 'lucide-react'
import toast from '@/lib/notify'
import { api, getErrorMessage } from '@/lib/api'
import { withPin, isPinCancelled } from '@/lib/pin'
import { haptic } from '@/lib/haptics'
import { EASE_OUT } from '@/lib/motion'
import { FlowButton } from '@/components/flow'
import { AnimatedSize } from '@/components/flow'
import { paneMotion } from '@/components/flow'
import { cn } from '@/lib/utils'

interface Summary { is_frozen: boolean; frozen_reason: string | null; frozen_by_system: boolean }

/** Freeze or unfreeze a customer's wallet. A wallet the system froze says so and why; one tap (with your PIN) opens it again. */
export function WalletFreezeCard({ customerId }: { customerId: string }) {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['wallet-freeze', customerId], queryFn: async () => (await api.get<Summary>(`/users/${customerId}/wallet-summary`)).data })
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const done = () => { qc.invalidateQueries({ queryKey: ['wallet-freeze', customerId] }); qc.invalidateQueries({ queryKey: ['system-alerts'] }); haptic('success') }

  const freeze = useMutation({
    mutationFn: () => withPin((pin) => api.post(`/customer-admin/${customerId}/freeze-wallet`, { reason: reason.trim(), pin }).then((r) => r.data),
      { title: 'Confirm with your PIN', message: 'Enter your PIN to freeze this wallet.', skipKyc: true }),
    onSuccess: () => { toast.success('Wallet frozen'); setAsking(false); setReason(''); done() },
    onError: (e) => { if (!isPinCancelled(e)) toast.error(getErrorMessage(e)) },
  })
  const unfreeze = useMutation({
    mutationFn: () => withPin((pin) => api.post(`/customer-admin/${customerId}/unfreeze-wallet`, { pin }).then((r) => r.data),
      { title: 'Confirm with your PIN', message: 'Enter your PIN to open this wallet again.', skipKyc: true }),
    onSuccess: () => { toast.success('Wallet is open again'); done() },
    onError: (e) => { if (!isPinCancelled(e)) toast.error(getErrorMessage(e)) },
  })
  if (!data) return null

  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0, transition: { duration: 0.3, ease: EASE_OUT } }}
      className={cn('mb-4 overflow-hidden rounded-2xl border p-4', data.is_frozen ? 'border-red-300 bg-red-50 dark:border-red-500/40 dark:bg-red-500/10' : 'border-green-100 bg-white dark:border-night-500 dark:bg-night-700')}>
      <AnimatedSize>
        <AnimatePresence initial={false} mode="popLayout">
          {data.is_frozen ? (
            <motion.div key="frozen" {...paneMotion}>
              <div className="flex items-start gap-3">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-red-200 text-red-800 dark:bg-red-500/20 dark:text-red-200"><ShieldAlert className="h-5 w-5" /></span>
                <div className="min-w-0">
                  <p className="text-sm font-extrabold text-red-900 dark:text-red-100">Wallet is frozen</p>
                  <p className="mt-0.5 text-xs leading-snug text-red-800 dark:text-red-200">
                    {data.frozen_reason === 'suspicious_funding' ? 'Frozen automatically: money reached this wallet with no legitimate source. Check the alert, then unfreeze if it was fine.' : data.frozen_by_system ? 'Frozen by the system.' : 'Frozen by a director.'}
                  </p>
                </div>
              </div>
              <div className="mt-3"><FlowButton onClick={() => unfreeze.mutate()} loading={unfreeze.isPending}><Unlock className="h-4 w-4" />Unfreeze wallet</FlowButton></div>
            </motion.div>
          ) : asking ? (
            <motion.div key="asking" {...paneMotion}>
              <p className="text-sm font-extrabold text-green-900 dark:text-white">Freeze this wallet?</p>
              <p className="mt-0.5 text-xs text-green-600 dark:text-night-300">Nothing can be spent or sent from it until you unfreeze it. The customer is told to contact support.</p>
              <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} maxLength={200} placeholder="Why? (kept in the audit trail)" aria-label="Reason"
                className="mt-3 w-full rounded-xl border border-green-200 bg-white p-3 text-sm text-green-900 outline-none focus:border-green-500 dark:border-night-400 dark:bg-night-800 dark:text-white" />
              <div className="mt-3 space-y-1">
                <FlowButton variant="danger" onClick={() => freeze.mutate()} loading={freeze.isPending} disabled={reason.trim().length < 3}><LockKeyhole className="h-4 w-4" />Freeze with my PIN</FlowButton>
                <FlowButton variant="text" onClick={() => setAsking(false)} disabled={freeze.isPending}>Cancel</FlowButton>
              </div>
            </motion.div>
          ) : (
            <motion.div key="open" {...paneMotion}>
              <FlowButton variant="ghost" onClick={() => setAsking(true)}><LockKeyhole className="h-4 w-4" />Freeze wallet</FlowButton>
            </motion.div>
          )}
        </AnimatePresence>
      </AnimatedSize>
    </motion.div>
  )
}
