import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { AnimatePresence } from 'framer-motion'
import {
  ArrowLeft, Building2, CreditCard, Phone, Users, Plus, Fingerprint, Landmark, Bell,
} from 'lucide-react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import toast from '@/lib/notify'
import { api, getErrorMessage } from '@/lib/api'
import { formatNaira, formatDate, initials, cn } from '@/lib/utils'
import { CompletionBadge } from '@/components/cards/CompletionBadge'
import type { User, ContributionCard } from '@/types'
import { PostContributionSheet, CreateCardSheet } from './CustomersPage'
import { FitAmount } from '@/components/ui/FitAmount'

export default function CustomerDetailPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { customerId } = useParams<{ customerId: string }>()
  const [showContribute, setShowContribute] = useState(false)
  const [showCardSheet, setShowCardSheet]   = useState(false)

  const { data: customer, isLoading: customerLoading } = useQuery({
    queryKey: ['customer', customerId],
    queryFn: async () => {
      const { data } = await api.get<User>(`/users/${customerId}`)
      return data
    },
    enabled: !!customerId,
    retry: false,
  })

  const { data: smsFee } = useQuery({
    queryKey: ['sms-fee'],
    queryFn: async () => {
      const { data } = await api.get<{ sms_fee_per_sms_kobo: number; sms_fee_per_sms_naira: number }>('/settings/sms-fee')
      return data
    },
  })

  const toggleSmsMutation = useMutation({
    mutationFn: async (enabled: boolean) => {
      return await api.patch(`/users/${customer!.id}/sms-alerts`, { enabled })
    },
    onSuccess: (_, enabled) => {
      toast.success(enabled ? 'SMS alerts activated with customer consent' : 'SMS alerts deactivated')
      queryClient.invalidateQueries({ queryKey: ['customer', customerId] })
    },
    onError: (err) => {
      toast.error(getErrorMessage(err))
    },
  })

  const { data: allCards = [], isLoading: cardsLoading } = useQuery({
    // Active AND completed cards in one request. The key extends ['customer-cards', id] so every existing
    // invalidation of that key refreshes this list too, while the officer's optimistic cache edits to the
    // exact ['customer-cards', id] key are left alone.
    queryKey: ['customer-cards', customer?.id, 'with-completed'],
    queryFn: async () => {
      const { data } = await api.get<ContributionCard[]>(`/cards?owner_id=${customer!.id}&include_completed=true`)
      return data
    },
    enabled: !!customer?.id,
  })
  const cards = allCards.filter(c => c.status === 'active')
  const completedCards = allCards
    .filter(c => c.status === 'completed')
    .sort((a, b) => new Date(b.completed_at ?? b.created_at).getTime() - new Date(a.completed_at ?? a.created_at).getTime())
  const hasCards = cards.length > 0

  if (customerLoading) {
    return (
      <div className="min-h-dvh bg-green-50 dark:bg-night-800 p-4">
        <div className="h-10 bg-green-100 dark:bg-night-600 rounded-xl animate-pulse mb-4 w-24" />
        <div className="h-24 bg-white dark:bg-night-700 rounded-2xl animate-pulse mb-4" />
        <div className="h-40 bg-white dark:bg-night-700 rounded-2xl animate-pulse" />
      </div>
    )
  }

  if (!customer) {
    return (
      <div className="min-h-dvh bg-green-50 dark:bg-night-800 flex flex-col items-center justify-center px-6 text-center">
        <Users className="w-10 h-10 text-green-200 dark:text-night-400 mb-3" />
        <p className="text-green-900 dark:text-white font-bold text-lg">Customer not found</p>
        <p className="text-green-400 dark:text-night-300 text-sm mt-1 mb-5">This customer may not be in your zone.</p>
        <button
          onClick={() => navigate('/officer/customers')}
          className="bg-green-900 text-white font-bold text-sm rounded-full px-6 py-2.5 active:scale-95 transition-all"
        >
          Back to customers
        </button>
      </div>
    )
  }

  return (
    <div className="min-h-dvh flex flex-col bg-green-50 dark:bg-night-800">
      {/* Top bar */}
      <header className="flex items-center gap-3 px-4 py-3">
        <button
          onClick={() => navigate('/officer/customers')}
          className="w-9 h-9 rounded-full bg-white dark:bg-night-700 shadow-card flex items-center justify-center"
        >
          <ArrowLeft className="w-4 h-4 text-green-700 dark:text-night-100" />
        </button>
        <h1 className="text-green-900 dark:text-white font-extrabold text-lg">Customer details</h1>
      </header>

      {/* Customer header card */}
      <div className="flex-1 overflow-y-auto px-4 pb-safe-nav">
        <div className="bg-white dark:bg-night-700 rounded-2xl border border-green-100 dark:border-night-500 shadow-card p-4 mb-4">
          <div className="flex items-center gap-3 mb-3">
            <div className="w-12 h-12 rounded-full bg-green-900 flex items-center justify-center font-bold text-amber-400 text-base flex-shrink-0">
              {initials(customer.full_name)}
            </div>
            <div className="min-w-0">
              <p className="text-green-900 dark:text-white font-bold text-base truncate">{customer.full_name}</p>
              <p className="text-green-400 dark:text-night-300 text-xs flex items-center gap-1 mt-0.5">
                <Phone className="w-3 h-3" /> {customer.phone_number} · Customer #{customer.customer_number}
              </p>
            </div>
          </div>
          <div className="space-y-1.5">
            {customer.bank_name && (
              <div className="flex items-center gap-2">
                <Building2 className="w-3.5 h-3.5 text-green-400 dark:text-night-300 flex-shrink-0" />
                <span className="text-green-600 dark:text-night-200 text-xs">{customer.bank_name}</span>
              </div>
            )}
            {customer.account_number && (
              <div className="flex items-center gap-2">
                <CreditCard className="w-3.5 h-3.5 text-green-400 dark:text-night-300 flex-shrink-0" />
                <span className="text-green-600 dark:text-night-200 text-xs">{customer.account_number} · {customer.account_name}</span>
              </div>
            )}
          </div>
        </div>

        {/* SMS Transaction Alerts Toggle Card */}
        <div className="bg-white dark:bg-night-700 rounded-2xl border border-green-100 dark:border-night-500 shadow-card p-4 mb-4">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-amber-50 dark:bg-amber-950/40 flex items-center justify-center text-amber-600 dark:text-amber-400 shrink-0">
                <Bell className="w-5 h-5" />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <p className="text-sm font-bold text-green-900 dark:text-white truncate">
                    SMS Transaction Alerts
                  </p>
                  {customer.sms_alerts_enabled ? (
                    <span className="text-[10px] uppercase font-extrabold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-400 shrink-0">
                      Active
                    </span>
                  ) : (
                    <span className="text-[10px] uppercase font-extrabold px-2 py-0.5 rounded-full bg-zinc-100 text-zinc-600 dark:bg-night-600 dark:text-zinc-400 shrink-0">
                      Disabled
                    </span>
                  )}
                </div>
                <p className="text-xs text-green-600 dark:text-night-200 mt-0.5">
                  {smsFee ? `${formatNaira(smsFee.sms_fee_per_sms_kobo)} per SMS` : 'Pay per SMS'} · Only if the customer asks for it
                </p>
              </div>
            </div>
            <button
              type="button"
              disabled={toggleSmsMutation.isPending}
              onClick={() => toggleSmsMutation.mutate(!customer.sms_alerts_enabled)}
              className={cn(
                "relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out focus:outline-none",
                customer.sms_alerts_enabled ? "bg-amber-500" : "bg-zinc-300 dark:bg-night-500",
                toggleSmsMutation.isPending && "opacity-50 cursor-not-allowed"
              )}
            >
              <span
                className={cn(
                  "pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow-lg ring-0 transition duration-200 ease-in-out",
                  customer.sms_alerts_enabled ? "translate-x-5" : "translate-x-0"
                )}
              />
            </button>
          </div>
        </div>

        {(customer.sms_alerts_enabled || (customer.sms_accrued_kobo ?? 0) > 0) && (
          <div className="mb-4 rounded-2xl border border-amber-200 dark:border-amber-900/40 bg-amber-50 dark:bg-amber-950/20 p-4">
            <p className="text-amber-700 dark:text-amber-300 text-xs font-bold uppercase tracking-wide">SMS charges so far</p>
            <FitAmount className="text-green-900 dark:text-white text-2xl font-extrabold mt-0.5">{formatNaira(customer.sms_accrued_kobo ?? 0)}</FitAmount>
            <p className="text-xs text-green-700 dark:text-night-200 mt-1 leading-relaxed">
              Nothing is taken from a wallet. Each SMS adds to this amount, and it comes off the customer's card together with the normal charge when they withdraw. Tell the customer this before you turn SMS on — it is their choice.
            </p>
          </div>
        )}

        {/* Action buttons */}
        <div className="flex gap-2 mb-6">
          <button
            onClick={() => setShowCardSheet(true)}
            className="flex-1 min-w-0 flex items-center justify-center gap-1.5 border-2 border-green-200 dark:border-night-500 text-green-700 dark:text-night-100 text-xs font-bold rounded-full py-2.5 active:scale-95 transition-all"
          >
            <CreditCard className="w-3.5 h-3.5 shrink-0" /> {hasCards ? 'Add card' : 'Create card'}
          </button>
          <button
            onClick={() => setShowContribute(true)}
            className="flex-1 min-w-0 flex items-center justify-center gap-1.5 bg-green-900 text-white text-xs font-bold rounded-full py-2.5 active:scale-95 transition-all"
          >
            <Plus className="w-3.5 h-3.5 shrink-0" /> Post contribution
          </button>
        </div>

        {/* Identity services shortcut */}
        <button
          onClick={() => navigate(`/officer/customers/${customerId}/services`)}
          className="w-full flex items-center justify-between bg-white dark:bg-night-700 rounded-2xl border border-green-100 dark:border-night-500 shadow-card p-3.5 mb-6"
        >
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-green-100 dark:bg-night-600 flex items-center justify-center">
              <Fingerprint className="w-4.5 h-4.5 text-green-700 dark:text-night-100" />
            </div>
            <span className="text-green-900 dark:text-white text-sm font-semibold">NIN, BVN & other service history</span>
          </div>
        </button>

        {/* Cooperative shortcut */}
        <button
          onClick={() => navigate(`/officer/coop/${customerId}`)}
          className="w-full flex items-center justify-between bg-white dark:bg-night-700 rounded-2xl border border-green-100 dark:border-night-500 shadow-card p-3.5 mb-6 active:scale-[0.99] transition-transform"
        >
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-green-100 dark:bg-night-600 flex items-center justify-center">
              <Landmark className="w-4.5 h-4.5 text-green-700 dark:text-night-100" />
            </div>
            <span className="text-green-900 dark:text-white text-sm font-semibold">Cooperative: join &amp; manage</span>
          </div>
        </button>

        {/* Cards list */}
        <p className="text-green-700 dark:text-night-100 text-xs font-bold uppercase tracking-wide mb-2">Cards</p>
        {cardsLoading ? (
          <div className="space-y-2">
            {[1, 2].map(i => <div key={i} className="h-16 bg-white dark:bg-night-700 rounded-2xl animate-pulse" />)}
          </div>
        ) : cards.length === 0 ? (
          <div className="bg-white dark:bg-night-700 rounded-2xl border border-green-100 dark:border-night-500 shadow-card text-center py-8 px-4">
            <p className="text-green-500 dark:text-night-200 text-sm">No active cards yet</p>
          </div>
        ) : (
          <div className="space-y-2">
            {cards.map(card => (
              <button
                key={card.id}
                onClick={() => navigate(`/officer/customers/${customerId}/cards/${card.card_number}`)}
                className="w-full bg-white dark:bg-night-700 rounded-2xl border border-green-100 dark:border-night-500 shadow-card p-4 flex items-center justify-between text-left active:scale-[0.99] transition-all"
              >
                <div>
                  <p className="text-green-900 dark:text-white text-sm font-semibold">
                    {card.card_type === 'food' ? '🍱 Food' : '📋 Regular'} · {formatNaira(card.rate_kobo)}/day
                  </p>
                  <p className="text-green-400 dark:text-night-300 text-xs mt-0.5">
                    {card.total_days_contributed} days · {formatNaira(card.total_contributed_kobo)} contributed
                  </p>
                </div>
              </button>
            ))}
          </div>
        )}

        {/* Completed cards — same customer, finished cards, with whether they have been paid out */}
        {!cardsLoading && completedCards.length > 0 && (
          <>
            <p className="text-green-700 dark:text-night-100 text-xs font-bold uppercase tracking-wide mt-5 mb-2">Completed cards ({completedCards.length})</p>
            <div className="space-y-2">
              {completedCards.map(card => (
                <button
                  key={card.id}
                  onClick={() => navigate(`/officer/customers/${customerId}/cards/${card.card_number}`)}
                  className="w-full bg-white dark:bg-night-700 rounded-2xl border border-green-100 dark:border-night-500 shadow-card p-4 flex items-center justify-between gap-3 text-left active:scale-[0.99] transition-all"
                >
                  <div className="min-w-0">
                    <p className="text-green-900 dark:text-white text-sm font-semibold">
                      {card.card_type === 'food' ? '🍱 Food' : '📋 Regular'} #{card.card_number} · {formatNaira(card.rate_kobo)}/day
                    </p>
                    <p className="text-green-400 dark:text-night-300 text-xs mt-0.5">
                      {formatNaira(card.total_contributed_kobo)} contributed{card.completed_at ? ` · completed ${formatDate(card.completed_at)}` : ''}
                    </p>
                  </div>
                  <CompletionBadge status={card.completion_status} collected={card.card_type === 'food' && !!card.food_collected_at} />
                </button>
              ))}
            </div>
          </>
        )}
      </div>

      <AnimatePresence>
        {showContribute && (
          <PostContributionSheet
            customer={customer}
            onClose={() => setShowContribute(false)}
          />
        )}
        {showCardSheet && (
          <CreateCardSheet
            customer={customer}
            hasCards={hasCards}
            onClose={() => setShowCardSheet(false)}
          />
        )}
      </AnimatePresence>
    </div>
  )
}