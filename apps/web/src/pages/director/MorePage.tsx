import { useNavigate } from 'react-router-dom'
import {
  ArrowLeft, BookOpen, Settings, Megaphone, Image, BarChart3, LineChart, Activity,
  FileClock, Send, Power, Users, User, AlertTriangle, Fingerprint, UserCheck, Package, Wrench, HeartHandshake, MessageSquare, Smartphone, PartyPopper, Eraser, MapPinned, Coins, Calculator, BadgeDollarSign, BellRing, ShieldCheck,
} from 'lucide-react'

const actions = [
  { label: 'Director Journal', icon: BookOpen, href: '/director/journal', color: 'bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300' },
  { label: 'Accounting Center', icon: Calculator, href: '/director/accounting', color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'Monnify center', icon: Coins, href: '/director/monnify', color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'System alerts', icon: BellRing, href: '/director/alerts', color: 'bg-red-50 dark:bg-red-950/40 text-red-600 dark:text-red-300' },
  { label: 'Officer payouts', icon: BadgeDollarSign, href: '/director/officer-payouts', color: 'bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300' },
  { label: 'Wallet funding fee', icon: Coins, href: '/director/funding-fees', color: 'bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300' },
  { label: 'Maintenance switch', icon: Power, href: '/director/maintenance', color: 'bg-red-50 dark:bg-red-950/40 text-red-600 dark:text-red-300' },
  { label: 'SMS centre', icon: MessageSquare, href: '/director/sms', color: 'bg-blue-50 dark:bg-blue-950/40 text-blue-600 dark:text-blue-300' },
  { label: 'Groups desk', icon: Users, href: '/director/groups', color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'Cooperative', icon: HeartHandshake, href: '/director/coop', color: 'bg-amber-50 dark:bg-amber-950/40 text-amber-600 dark:text-amber-300' },
  { label: 'Service Workers Command', icon: UserCheck, href: '/director/service-workers', color: 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-600 dark:text-emerald-300' },
  { label: 'Food Collection Oversight', icon: Package, href: '/director/food/oversight', color: 'bg-orange-50 dark:bg-orange-950/40 text-orange-600 dark:text-orange-300' },
  { label: 'Business Settings', icon: Settings,   href: '/director/settings',   color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'Identity Services & Pricing', icon: Fingerprint, href: '/director/identity-services', color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'NIN & BVN Verification', icon: Fingerprint, href: '/director/verification', color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'Bills center', icon: ShieldCheck, href: '/director/bills-center', color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'Airtime, Data & Bills settings', icon: Smartphone, href: '/director/bills-control', color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'Zonal customers', icon: MapPinned, href: '/director/zonal-customers', color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'Cleanup centre', icon: Eraser, href: '/director/cleanup', color: 'bg-red-50 dark:bg-red-950/40 text-red-500 dark:text-red-300' },
  { label: 'Seasonal themes', icon: PartyPopper, href: '/director/seasonal', color: 'bg-red-50 dark:bg-red-950/40 text-red-500 dark:text-red-300' },
  { label: 'Techhub Services', icon: Send, href: '/director/provider-services', color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'Service Builder', icon: Wrench, href: '/director/service-builder', color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
  { label: 'Instant Message',   icon: Megaphone,  href: '/director/instant-message', color: 'bg-red-50 dark:bg-red-950/40 text-red-500 dark:text-red-300' },
  { label: 'Promo Banners',     icon: Image,      href: '/director/promo-banners',   color: 'bg-amber-50 dark:bg-amber-950/40 text-amber-600 dark:text-amber-300' },
  { label: 'Analytics',         icon: BarChart3,  href: '/director/analytics',  color: 'bg-blue-50 dark:bg-blue-950/40 text-blue-600 dark:text-blue-300' },
  { label: 'Live Metrics',      icon: LineChart,  href: '/director/live-metrics', color: 'bg-blue-50 dark:bg-blue-950/40 text-blue-600 dark:text-blue-300' },
  { label: 'System Health',     icon: Activity,   href: '/director/system-health', color: 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-600 dark:text-emerald-300' },
  { label: 'Disputes',          icon: AlertTriangle, href: '/director/disputes', color: 'bg-red-50 dark:bg-red-950/40 text-red-500 dark:text-red-300' },
  { label: 'Audit Log',         icon: FileClock,  href: '/director/audit-log',  color: 'bg-purple-50 dark:bg-purple-950/40 text-purple-600 dark:text-purple-300' },
  { label: 'Broadcast',         icon: Send,       href: '/director/broadcast',  color: 'bg-teal-50 dark:bg-teal-950/40 text-teal-600 dark:text-teal-300' },
  { label: 'All Customers',     icon: Users,      href: '/director/customers',  color: 'bg-green-50 dark:bg-night-600 text-green-600 dark:text-night-200' },
  { label: 'Profile',           icon: User,       href: '/director/profile',    color: 'bg-green-100 dark:bg-night-600 text-green-700 dark:text-night-100' },
]

export default function MorePage() {
  const navigate = useNavigate()

  return (
    <div className="min-h-dvh flex flex-col bg-green-50 dark:bg-night-800">
      <header className="flex items-center gap-3 px-4 py-3 bg-green-50 dark:bg-night-800">
        <button onClick={() => navigate(-1)} className="w-9 h-9 rounded-full bg-white dark:bg-night-700 border border-green-100 dark:border-night-500 flex items-center justify-center">
          <ArrowLeft className="w-4 h-4 text-green-700 dark:text-night-100" />
        </button>
        <h1 className="text-green-900 dark:text-white font-extrabold text-lg">More</h1>
      </header>

      <div className="flex-1 overflow-y-auto px-4 pb-safe-nav">
        <div className="grid grid-cols-2 gap-3">
          {actions.map(a => (
            <button
              key={a.href}
              onClick={() => navigate(a.href)}
              className="bg-white dark:bg-night-700 rounded-2xl border border-green-100 dark:border-night-500 shadow-card p-4 flex flex-col items-start gap-3 active:scale-95 transition-all"
            >
              <div className={`w-10 h-10 rounded-xl flex items-center justify-center ${a.color}`}>
                <a.icon className="w-5 h-5" />
              </div>
              <p className="text-green-900 dark:text-white font-bold text-sm text-left">{a.label}</p>
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
