import { motion } from 'framer-motion'
import { MessageCircle, ShieldAlert } from 'lucide-react'
import { useWalletStore } from '@/store/wallet.store'
import { useAuthStore } from '@/store/auth.store'
import { useSupportContact } from '@/components/support/ContactSupport'
import { EASE_OUT } from '@/lib/motion'

/**
 * Shown on a customer's screens only while their account is frozen. If the system froze it for suspicious events the message says so,
 * and the button opens WhatsApp with support (the number comes from Business Settings, the same one the Profile page uses) with a message
 * already written, so the customer does not have to explain from scratch.
 */
export function FrozenNotice() {
  const wallet = useWalletStore((s) => s.wallet)
  const user = useAuthStore((s) => s.user)
  const { data: contact } = useSupportContact()
  if (!wallet?.is_frozen) return null
  const suspicious = wallet.frozen_reason === 'suspicious_funding'
  const text = encodeURIComponent(`Hello MonieKing support. My account is frozen${suspicious ? ' due to suspicious events' : ''}. My name is ${user?.full_name ?? ''} and my phone number is ${user?.phone_number ?? ''}. Please help me.`)
  const base = contact?.whatsapp_url ?? 'https://wa.me/2348038995252'
  const href = base.includes('?') ? `${base}&text=${text}` : `${base}?text=${text}`
  return (
    <motion.div role="alert" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0, transition: { duration: 0.35, ease: EASE_OUT } }}
      className="mb-4 overflow-hidden rounded-3xl bg-gradient-to-br from-red-700 to-red-900 p-5 text-white shadow-card">
      <div className="flex gap-3">
        <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-white/15"><ShieldAlert className="h-6 w-6" /></span>
        <div className="min-w-0">
          <p className="text-base font-extrabold leading-tight">Your account is frozen</p>
          <p className="mt-1 text-sm leading-snug text-red-50">
            {suspicious ? 'Your account is frozen due to suspicious events. Please contact support.' : 'Your account is frozen. Please contact support to have it opened again.'}
          </p>
        </div>
      </div>
      <a href={href} target="_blank" rel="noopener noreferrer"
        className="mt-4 flex w-full items-center justify-center gap-2 rounded-2xl bg-white py-3.5 text-sm font-extrabold text-red-800 active:scale-[0.98] transition-transform">
        <MessageCircle className="h-4 w-4" />Contact support on WhatsApp
      </a>
    </motion.div>
  )
}
