import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import toast from '@/lib/notify'
import { api, getErrorMessage } from '@/lib/api'
import { withPin, isPinCancelled } from '@/lib/pin'
import { newKey } from '../auth'
import type { CoopStatus, LoanCard, LoanDetail, MemberSummary, PoolEntry, WithdrawalRow } from '../api'

/**
 * Everything an officer does for a customer she manages. The cooperative's own endpoints are reused as they are:
 * the header `X-Acting-As: <customer id>` makes the request about the customer, while the payment PIN and the wallet the money
 * comes out of stay the officer's. These screens keep their own cache (key 'coop-officer') so a customer's data can never
 * show up on another customer's page, or on the officer's own cooperative page.
 */
export interface OfficerRules { registration_min_kobo: number; membership_fee_kobo: number; membership_fee_timing: string; nin_required: boolean }

export interface OfficerCustomerRow {
  id: string; name: string; phone: string | null; nin_verified: boolean; locked: boolean
  is_member: boolean; member_status: string | null; restricted: boolean; balance_kobo: number; self_login_count: number
  own_account?: boolean
}

export interface OfficerOther { id: string; name: string; phone: string | null; reason: 'own_account' | 'other_officer'; reason_text: string; can_add: boolean; is_member: boolean; nin_verified: boolean }

export interface OfficerCustomerDetail extends OfficerCustomerRow {
  verified_name: string | null; email: string | null; state_of_residence: string | null
  next_of_kin_name: string | null; next_of_kin_phone: string | null
  bank: { bank_name: string; bank_code: string; account_number: string; account_name: string } | null
  coop_bank: { bank_name: string | null; account_number: string; account_name: string; name_match: boolean } | null
  can_edit: boolean; logins_left: number; rules: OfficerRules
  own_account?: boolean; loans_allowed?: boolean
}

export type ActingMember = MemberSummary

export interface SmsInfo { enabled: boolean; accrued_kobo: number; has_phone: boolean; fee_kobo: number; pays_from: 'wallet' | 'payout'; text: string }

export interface NinPreview { verified_name: string; registered_name: string; name_matches: boolean; id_masked: string; proof: string }

export interface WithdrawPreview { preview: boolean; amount_kobo: number; charge_kobo: number; sms_charge_kobo?: number; you_receive_kobo: number; needs_bank?: boolean; account: { bank_name: string | null; account_number: string; account_name: string } | null; loses_dividend?: boolean }

const ROOT = 'coop-officer'
const as = (id: string, extra?: Record<string, string>) => ({ headers: { 'X-Acting-As': id, ...extra } })
/** Writes carry the officer's "the customer is with me" confirmation. Each sheet makes her tick it before it sends anything. */
const asPresent = (id: string, extra?: Record<string, string>) => as(id, { 'X-Customer-Present': '1', ...extra })

/* ───────── reads ───────── */
export const useOfficerCustomers = (q: string) => useQuery<{ total: number; not_listed_total: number; zone_total: number; items: OfficerCustomerRow[] }>({
  queryKey: [ROOT, 'list', q],
  queryFn: async () => (await api.get('/coop/officer/customers', { params: { q: q || undefined, limit: 60 } })).data,
  placeholderData: (prev) => prev,
  staleTime: 10_000,
})

export const useOfficerOthers = (q: string, enabled: boolean) => useQuery<{ total: number; items: OfficerOther[] }>({
  queryKey: [ROOT, 'others', q], enabled,
  queryFn: async () => (await api.get('/coop/officer/others', { params: { q: q || undefined, limit: 60 } })).data,
  placeholderData: (prev) => prev,
})

export const useOfficerCustomer = (id?: string) => useQuery<OfficerCustomerDetail>({
  queryKey: [ROOT, id, 'detail'], enabled: !!id,
  queryFn: async () => (await api.get(`/coop/officer/customers/${id}`)).data,
})

export const useActingStatus = (id?: string) => useQuery<CoopStatus & { member?: ActingMember }>({
  queryKey: [ROOT, id, 'status'], enabled: !!id,
  queryFn: async () => (await api.get('/coop/status', as(id!))).data,
})

export const useActingMe = (id?: string, enabled = true) => useQuery<ActingMember>({
  queryKey: [ROOT, id, 'me'], enabled: !!id && enabled,
  queryFn: async () => (await api.get('/coop/me', as(id!))).data,
})

export const useActingSms = (id?: string, enabled = true) => useQuery<SmsInfo>({
  queryKey: [ROOT, id, 'sms'], enabled: !!id && enabled,
  queryFn: async () => (await api.get('/coop/sms', as(id!))).data,
})

export const useActingLoans = (id?: string, enabled = true) => useQuery<LoanCard[]>({
  queryKey: [ROOT, id, 'loans'], enabled: !!id && enabled,
  queryFn: async () => (await api.get('/coop/loans', as(id!))).data,
})

export const useActingLoan = (id?: string, loanId?: string) => useQuery<LoanDetail>({
  queryKey: [ROOT, id, 'loan', loanId], enabled: !!id && !!loanId,
  queryFn: async () => (await api.get(`/coop/loans/${loanId}`, as(id!))).data,
})

export const useActingPool = (id?: string, enabled = true) => useQuery<PoolEntry[]>({
  queryKey: [ROOT, id, 'pool'], enabled: !!id && enabled,
  queryFn: async () => (await api.get('/coop/pool', as(id!))).data,
})

export const useActingWithdrawals = (id?: string, enabled = true) => useQuery<{ total: number; items: WithdrawalRow[] }>({
  queryKey: [ROOT, id, 'withdrawals'], enabled: !!id && enabled,
  queryFn: async () => (await api.get('/coop/withdrawals', { ...as(id!), params: { limit: 10 } })).data,
})

/* ───────── writes ───────── */
export type PinPrompt = { title: string; message: string }

/** A money action: the officer's PIN is asked, and the same Idempotency-Key is kept across wrong-PIN retries, so a retry can never move money twice. */
export async function actingMoney<T = any>(customerId: string, method: 'post' | 'put', url: string, body: Record<string, unknown>, prompt: PinPrompt, processing?: string): Promise<T> {
  const key = newKey()
  return withPin(
    async (pin) => (await api.request<T>({ method, url, data: { ...body, auth: { auth_method: 'password', pin } }, ...asPresent(customerId, { 'Idempotency-Key': key }) })).data,
    { title: prompt.title, message: prompt.message, processing },
  )
}

/** A plain call on the customer's behalf (no money moves, no PIN). */
export const actingCall = async <T = any>(customerId: string, method: 'post' | 'put' | 'delete', url: string, body?: unknown): Promise<T> =>
  (await api.request<T>({ method, url, data: body, ...asPresent(customerId) })).data

/** Refreshes this customer's screens, the list, and the officer's wallet. Shows the server's plain-language error if it fails. */
export function useOfficerAction<TVars = void, TRes = any>(fn: (v: TVars) => Promise<TRes>, opts?: { success?: string; onSuccess?: (r: TRes) => void }) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: [ROOT] })
      qc.invalidateQueries({ queryKey: ['wallet'] })
      if (opts?.success) toast.success(opts.success)
      opts?.onSuccess?.(r)
    },
    onError: (e) => { if (!isPinCancelled(e) && (e as Error)?.message !== 'Cancelled') toast.error(getErrorMessage(e)) },
  })
}

export const toKobo = (naira: string) => (naira ? Math.round(Number(naira) * 100) : 0)
