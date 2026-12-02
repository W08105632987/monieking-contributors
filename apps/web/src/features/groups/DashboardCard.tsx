import { useNavigate } from 'react-router-dom'
import { motion } from 'framer-motion'
import { ChevronRight, UsersRound } from 'lucide-react'
import { useGroupsConfig } from './api'

/** Sits on the customer dashboard. Only shows while MonieKing Groups is switched on. */
export function GroupsDashboardCard() {
  const nav = useNavigate()
  const { data: cfg } = useGroupsConfig()
  if (!cfg?.enabled) return null
  return (
    <motion.button initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.12 }} onClick={() => nav('/groups')}
      className="mb-4 flex w-full items-center gap-3 rounded-3xl border border-green-100 bg-white p-4 text-left shadow-card active:scale-[0.99] dark:border-night-500 dark:bg-night-700">
      <div className="flex h-12 w-12 flex-shrink-0 items-center justify-center rounded-2xl bg-green-700"><UsersRound className="h-6 w-6 text-white" /></div>
      <div className="min-w-0 flex-1"><p className="font-extrabold text-green-900 dark:text-white">MonieKing Groups</p><p className="text-xs text-green-600 dark:text-night-200">Save together with your family or association, with every naira on record.</p></div>
      <ChevronRight className="h-5 w-5 text-green-500" />
    </motion.button>
  )
}
