import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import toast from '@/lib/notify'
import { api, getErrorMessage } from '@/lib/api'
import { askStepUp, isStepUpError, stepUpKind } from './stepup-bus'

/* ───────── types (kobo everywhere, same as the backend) ───────── */
export interface PublicRules {
  registration_min_kobo: number; loan_rate_bps: number; loan_min_kobo: number; loan_max_kobo: number
  loan_term_months: number; loan_max_active: number; cover_pct: number; guarantee_min_kobo: number
  guarantee_max_kobo: number; guarantee_max_active: number; guarantee_min_commit_pct: number
  guarantor_min_funds_pct: number; loan_max_guarantors: number; loan_request_expiry_days: number
  invite_expiry_hours: number; overdue_daily_bps: number; overdue_cap_pct: number; early_withdrawal_bps: number; membership_fee_kobo: number
  running_cost_bps: number; dividend_contribution_pct: number; dividend_guarantee_pct: number
  dividend_min_balance_kobo: number; dividend_min_months: number; approvals_loan: number
  loan_first_limit_kobo: number; loan_cooling_days: number; year_end_month: number; year_end_day: number
  provisional: string[]
  transfer_fee_bps?: number; payout_mode?: string; loan_offer_required?: boolean; loan_offer_expiry_hours?: number
  repay_source?: string; step_up_required?: 'off' | 'member_money' | 'all_money'; pilot_cap_enabled?: boolean; pilot_cap_kobo?: number
  membership_fee_timing?: string; closure_charge_bps?: number; dividend_dispute_days?: number; coop_live_funds?: boolean
}

export interface MemberSummary {
  member_id: string; card_no: string; status: string; member_since: string; months_member: number; days_member?: number
  loans_taken: number; loans_repaid: number; reliability_pct: number | null; has_history: boolean
  guarantees_active: number; guarantees_total: number; guaranteed_active_kobo: number
  contribution_kobo: number; locked_kobo: number; free_kobo: number
  pool_listed: boolean; pool_offer_kobo: number; pool_whatsapp_ok: boolean; pool_note: string | null
  nin_bypassed: boolean; disqualified_this_year: boolean
  // Officer-joined memberships and cooperative text alerts
  joined_by_officer?: { id: string; name: string } | null
  nin_verified?: boolean; restricted?: boolean; coop_sms_enabled?: boolean; sms_accrued_kobo?: number
  has_bank?: boolean; fee_paid?: boolean; next_of_kin?: { name: string; relationship: string; phone: string; address?: string } | null
  history?: LedgerEntry[]
}

export interface LedgerEntry {
  id: number; date: string; at: string; type: string; delta_kobo: number; balance_kobo: number; before_kobo: number; note: string | null; reference: string | null
}

export interface WithdrawalRow {
  id: string; amount_kobo: number; charge_kobo: number; net_kobo: number; status: 'pending' | 'paid' | 'rejected' | 'cancelled'
  created_at: string; decided_at: string | null; reason: string | null; reference: string | null; kind?: 'withdrawal' | 'closure'
  account: { bank_name: string | null; account_number: string; account_name: string } | null
}

export interface LoanCard {
  id: string; loan_no: string; status: string; principal_kobo: number; interest_kobo: number; total_kobo: number
  term_months: number; rate_bps: number; purpose: string | null; created_at: string; expires_at: string | null
  due_date: string | null; guaranteed_kobo: number; pending_kobo: number; cover_needed_kobo: number
  total_due_kobo: number; overdue: boolean; decision_note: string | null
}

export interface ScheduleRow {
  n: number; due_date: string; amount_kobo: number; principal_kobo: number; interest_kobo: number
  paid_kobo: number; state: 'paid' | 'late' | 'upcoming'
}

export interface LoanGuarantor {
  guarantee_id: string; member_id: string; name: string; avatar_url?: string | null; amount_kobo: number; status: string
  signed_at: string | null; expires_at: string
}

export interface LoanDetail extends LoanCard {
  flags: string[]; schedule: ScheduleRow[]; next_instalment: ScheduleRow | null; overdue_days: number
  accrued_charge_kobo: number; charges_due_kobo: number; charges_paid_kobo: number; interest_due_kobo: number
  principal_due_kobo: number; principal_paid_kobo: number; interest_paid_kobo: number
  guarantors: LoanGuarantor[]; steps: { key: string; done: boolean }[]
  overdue_daily_bps: number; overdue_cap_pct: number; still_needed_kobo: number
  offer: null | { principal_kobo: number; fee_kobo: number; net_payout_kobo: number; interest_kobo: number; total_repay_kobo: number; term_months: number; rate_bps: number; expires_at: string | null; repay_source: string }
  payout?: { status: string | null; hold_reason: string | null; reference: string | null; paid_at: string | null; account: any; bank_on_file: boolean }
  allowed_sources?: ('contribution' | 'wallet')[]; waived_kobo?: number; due_now_kobo?: number; restructured?: number; written_off_kobo?: number
  interest_breakdown?: { interest_total_kobo: number; interest_paid_kobo: number; running_cost_kobo: number; to_dividend_pool_kobo: number; contribution_share_kobo: number; guarantee_share_kobo: number; overdue_charges_paid_kobo: number; running_cost_pct: number; contribution_pct: number; guarantee_pct: number }
}

export interface CoopStatus {
  enabled: boolean; access: boolean; test_mode: boolean; is_member: boolean; membership_status?: 'closing' | 'closed'; now: string; clock_offset_days: number
  rules?: PublicRules; member?: MemberSummary; active_loan?: LoanCard | null; pending_invites?: number
  pending_consents?: number; offers_waiting?: number
  pilot?: { enabled: boolean; cap_kobo: number; received_kobo: number; remaining_kobo: number | null } | null
}

export interface PoolEntry {
  member_id: string; name: string; card_no: string; months_member: number; days_member?: number; offer_kobo: number
  available_kobo: number; reliability_pct: number | null; has_history: boolean; guarantees_active: number
  guarantees_total: number; loans_taken: number; note: string | null; whatsapp_link: string | null; avatar_url?: string | null
}

export interface InviteRow {
  guarantee_id: string; status: string; amount_kobo: number; loan_no: string; loan_status: string
  principal_kobo: number; borrower: string; borrower_avatar_url?: string | null; borrower_member_id: string; invited_at: string
  expires_at: string; due_date: string | null
}

export interface InviteDetail {
  guarantee_id: string; status: string; amount_kobo: number; expires_at: string
  loan: { loan_no: string; principal_kobo: number; interest_kobo: number; term_months: number; status: string; purpose: string | null }
  borrower: { member_id: string; name: string; card_no: string; avatar_url?: string | null; reliability_pct?: number | null; has_history?: boolean; loans_taken?: number; loans_repaid?: number; months_member?: number; days_member?: number }
  contract_text: string | null; contract_version: string; ticks: { key: string; label: string }[]
  free_kobo: number; needs_free_kobo: number; eligible: boolean
}

export interface ProfileData {
  member_id: string; name: string; avatar_url?: string | null; card_no: string; status: string; member_since: string; months_member: number; days_member?: number
  loans_taken: number; loans_repaid: number; reliability_pct: number | null; has_history: boolean
  guarantees_active: number; guarantees_total: number; pool_listed: boolean; pool_offer_kobo: number
  pool_note: string | null; nin_linked: boolean; you_are: 'self' | 'director' | 'guarantor' | 'member'
  whatsapp_link?: string
  private?: { phone: string; state: string | null; contribution_kobo: number; locked_kobo: number; free_kobo: number
    history: LedgerEntry[] }
}

export interface Transparency {
  range: { start: string; end: string }
  series: { date: string; contributed_kobo: number; withdrawn_kobo: number }[]
  range_totals: { contributed_kobo: number; withdrawn_kobo: number; net_kobo: number }
  cooperative: { members: number; total_contributions_kobo: number; loans_outstanding_kobo: number; loans_active: number }
  profit: {
    year: number; interest_realised_kobo: number; running_cost_kobo: number; overdue_charges_received_kobo: number
    withdrawal_charges_kobo: number; dividend_pool_kobo: number; contribution_share_kobo: number
    guarantee_share_kobo: number; contribution_pct: number; guarantee_pct: number
    overdue_charges_accrued_uncollected_kobo: number; note: string
  }
}

export interface Dividend {
  year: number; pool_kobo: number; contribution_pool_kobo: number; guarantee_pool_kobo: number
  contribution_pct: number; guarantee_pct: number; year_end: string; days_left: number
  qualified_members: number; basis: string; pool_note: string
  me?: {
    qualifies: boolean; reason: string; contribution_share_kobo: number; guarantee_share_kobo: number
    total_kobo: number; contribution_weight_pct: number; guarantee_weight_pct: number; balance_kobo: number
    with_extra?: { extra_kobo: number; total_kobo: number; gain_kobo: number; qualifies: boolean }
  }
  members?: { member_id: string; name: string; card_no: string; balance_kobo: number; qualifies: boolean
    reason: string; contribution_share_kobo: number; guarantee_share_kobo: number; total_kobo: number }[]
  paid_out_check_kobo?: number
}

/* ───────── queries ───────── */
const KEY = ['coop']

export function useCoopStatus(opts?: { enabled?: boolean }) {
  return useQuery<CoopStatus>({
    queryKey: [...KEY, 'status'],
    queryFn: async () => (await api.get('/coop/status')).data,
    staleTime: 15_000,
    retry: 1,
    enabled: opts?.enabled ?? true,
  })
}
export const useMe = () => useQuery<MemberSummary>({ queryKey: [...KEY, 'me'], queryFn: async () => (await api.get('/coop/me')).data })
export const useLoans = () => useQuery<LoanCard[]>({ queryKey: [...KEY, 'loans'], queryFn: async () => (await api.get('/coop/loans')).data })
export const useLoan = (id?: string) => useQuery<LoanDetail>({
  queryKey: [...KEY, 'loan', id], enabled: !!id, queryFn: async () => (await api.get(`/coop/loans/${id}`)).data,
})
export const usePool = () => useQuery<PoolEntry[]>({ queryKey: [...KEY, 'pool'], queryFn: async () => (await api.get('/coop/pool')).data })
export const useInvites = () => useQuery<InviteRow[]>({ queryKey: [...KEY, 'invites'], queryFn: async () => (await api.get('/coop/invites')).data })
export const useInvite = (id?: string) => useQuery<InviteDetail>({
  queryKey: [...KEY, 'invite', id], enabled: !!id, queryFn: async () => (await api.get(`/coop/invites/${id}`)).data,
})
export const useProfile = (id?: string) => useQuery<ProfileData>({
  queryKey: [...KEY, 'profile', id], enabled: !!id, queryFn: async () => (await api.get(`/coop/members/${id}/profile`)).data,
})
export const usePoolMe = () => useQuery<{ listed: boolean; offer_kobo: number; whatsapp_ok: boolean; note: string | null; free_kobo: number; min_kobo: number; max_kobo: number }>({
  queryKey: [...KEY, 'pool-me'], queryFn: async () => (await api.get('/coop/pool/me')).data,
})
export function useTransparency(range: string, start?: string, end?: string) {
  return useQuery<Transparency>({
    queryKey: [...KEY, 'transparency', range, start, end],
    enabled: range !== 'custom' || (!!start && !!end),
    queryFn: async () => (await api.get('/coop/transparency', { params: { range, start, end } })).data,
    placeholderData: (prev) => prev,
  })
}
export const useDividend = (extraKobo: number) => useQuery<Dividend>({
  queryKey: [...KEY, 'dividend', extraKobo], queryFn: async () => (await api.get('/coop/dividend', { params: { extra_kobo: extraKobo } })).data,
  placeholderData: (prev) => prev,
})

/** One mutation helper: runs the call, refreshes every cooperative screen, shows the server's plain-language error. */
export function useCoopAction<TVars, TRes = any>(fn: (v: TVars) => Promise<TRes>, opts?: { success?: string; onSuccess?: (r: TRes) => void }) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: KEY })
      if (opts?.success) toast.success(opts.success)
      opts?.onSuccess?.(r)
    },
    onError: (e) => { if ((e as Error)?.message !== 'Cancelled') toast.error(getErrorMessage(e)) },
  })
}

/**
 * If the server asks for the withdrawal password ("step_up_required"), ask for it once and repeat the request with it.
 * This is a safety net on top of each screen asking first, so no money action can fail with a prompt-less error.
 */
async function withAuthRetry<T>(send: (extra?: { auth: object }) => Promise<T>): Promise<T> {
  try {
    return await send()
  } catch (e) {
    if (!isStepUpError(e)) throw e
    const auth = await askStepUp(stepUpKind(e))
    if (!auth) throw new Error('Cancelled')
    return send({ auth })
  }
}
const withAuth = (body: unknown, extra?: { auth: object }) => (extra ? { ...(body as object ?? {}), ...extra } : body)

export const post = async <T = any>(url: string, body?: unknown) => withAuthRetry((x) => api.post<T>(url, withAuth(body, x)).then((r) => r.data))
export const put = async <T = any>(url: string, body?: unknown) => withAuthRetry((x) => api.put<T>(url, withAuth(body, x)).then((r) => r.data))

/** Money actions carry a fresh Idempotency-Key so a double tap or a retry cannot move money twice. */
export const postIdem = async <T = any>(url: string, body: unknown, key: string) =>
  withAuthRetry((x) => api.post<T>(url, withAuth(body, x), { headers: { 'Idempotency-Key': x ? `${key}-auth` : key } }).then((r) => r.data))

export const useCoopQ = <T = any>(name: string, url: string, params?: Record<string, unknown>, enabled = true) =>
  useQuery<T>({ queryKey: [...KEY, name, params], enabled, queryFn: async () => (await api.get(url, { params })).data })
