import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Check, X } from 'lucide-react'
import { api } from '@/lib/api'
import { haptic } from '@/lib/haptics'
import { FlowButton } from '@/components/flow'
import { Sheet } from '../ui'
import { Consent } from './parts'
import { initials } from './parts'
import { useOfficerAction } from './officerApi'

const CAN = ['Join them to the cooperative', 'Pay money in for them', 'Withdraw to their own bank account']
const CANT = ['Take loans or guarantee for them (they do it in their own app)', 'Change their details or verify their NIN']

/** Adds a customer who signed up on their own to the officer's cooperative list. They stay in full control of their own account. */
export function AddCustomerSheet({ open, onClose, customer }: { open: boolean; onClose: () => void; customer: { id: string; name: string; phone: string | null } | null }) {
  const nav = useNavigate()
  const [present, setPresent] = useState(false)
  useEffect(() => { if (open) setPresent(false) }, [open])
  const add = useOfficerAction(
    () => api.post(`/coop/officer/customers/${customer!.id}/take-on`, { customer_present: true }).then((r) => r.data),
    { success: customer ? `${customer.name} is on your list` : undefined, onSuccess: () => { haptic('success'); onClose(); if (customer) nav(`/officer/coop/${customer.id}`) } },
  )
  return (
    <Sheet open={open && !!customer} onClose={onClose} title="Add to your list">
      {customer && (
        <>
          <div className="flex items-center gap-3 rounded-2xl bg-green-50 p-3.5 dark:bg-night-600">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-white text-sm font-extrabold text-green-800 dark:bg-night-500 dark:text-white">{initials(customer.name)}</span>
            <div className="min-w-0"><p className="truncate text-sm font-extrabold text-green-900 dark:text-white">{customer.name}</p><p className="text-xs text-green-600 dark:text-night-200">{customer.phone ?? 'No phone'}</p></div>
          </div>
          <p className="mt-3 text-xs leading-relaxed text-green-700 dark:text-night-200">This customer signed up on their own and has their own login. They stay in full control of their account, and they are told you were added.</p>
          <ul className="mt-3 space-y-1.5">
            {CAN.map((t) => <li key={t} className="flex gap-2 text-xs font-semibold text-green-800 dark:text-night-100"><Check className="mt-0.5 h-4 w-4 shrink-0 text-green-600" strokeWidth={3} />{t}</li>)}
            {CANT.map((t) => <li key={t} className="flex gap-2 text-xs text-green-600 dark:text-night-300"><X className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" strokeWidth={3} />{t}</li>)}
          </ul>
          <div className="mt-4"><Consent checked={present} onChange={setPresent}>The customer is with me and agrees to this.</Consent></div>
          <div className="mt-4"><FlowButton onClick={() => add.mutate()} loading={add.isPending} disabled={!present}>Add to my list</FlowButton></div>
        </>
      )}
    </Sheet>
  )
}
