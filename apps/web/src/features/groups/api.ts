import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import toast from '@/lib/notify'
import { api, getErrorMessage } from '@/lib/api'
import { post, postIdem, put } from '../coop/api'

export { post, postIdem, put }
export const KEY = ['groups'] as const

/* ───────── types (kobo everywhere, same as the server) ───────── */
export interface GroupsConfig {
  enabled: boolean; access?: boolean; pilot_only?: boolean; test_money_only: boolean; can_create: boolean; why_not: string | null
  withdrawal_fee_bps: number; contribution_fee_mode: 'none' | 'on_top' | 'inside'; contribution_fee_bps: number; contribution_fee_flat_kobo: number
  max_members: number; max_group_balance_kobo: number; grace_days_max: number; min_contribution_kobo: number; premium_annual_price_kobo: number
  rotation_enabled: boolean; refund_destination: 'bank' | 'wallet' | 'member_choice'; auto_pay_enabled: boolean; categories: string[]
  min_officers: number; group_approvals_required: number
}
export interface MyGroup { id: string; group_no: string; name: string; status: string; tier: string; is_test: boolean; my_role: Role; my_status: string; balance_kobo: number | null }
export type Role = 'admin' | 'officer' | 'member'
export interface PlanView {
  id: string; status: string; amount_kobo: number; frequency: 'daily' | 'weekly' | 'monthly'; start_date: string; cycles_count: number; end_date: string
  target_kobo: number; grace_days: number; allow_partial: boolean; allow_overpay: boolean; expected_per_member_kobo: number
  target_progress_pct?: number; outstanding_to_target_kobo?: number; current_cycle_no?: number | null; next_due_date?: string | null; cycles_done?: number
}
export interface Dashboard {
  group: { id: string; group_no: string; name: string; description: string | null; purpose: string | null; category: string; group_type: string; status: string; tier: string
    is_test: boolean; member_limit: number; exit_charge_bps: number; amount_visibility: 'members' | 'officers' }
  my_role: Role | null; my_auto_pay: boolean | null; balance_kobo: number; reserved_kobo: number; available_kobo: number; contributions_collected_kobo: number; members_total: number
  plan: PlanView | null
  current_cycle?: { cycle_no: number; due_date: string; paid: number; yet_to_pay: number; overdue: number; outstanding_kobo?: number }
  overdue?: { count: number; amount_kobo?: number }
}
export interface MemberRow { user_id: string; name: string; role: Role; status: string; payment_status: 'paid' | 'not_paid' | 'overdue' | null; contributed_kobo?: number; outstanding_kobo?: number }
export interface Warning { code: string; severity: string; message: string }
export interface Readiness { ready: boolean; problems: string[]; warnings: Warning[]; members: number; officers: number }
export interface Beneficiary { id: string; kind: string; bank_name: string; account_name: string; account_masked: string; name_match: boolean; status: string; usable_after: string | null; review_note: string | null }
export interface Withdrawal {
  id: string; ref_no: string; group_id: string; kind: 'withdrawal' | 'refund' | 'exit' | 'closure' | 'rotation'; status: string; amount_kobo: number; fee_bps: number; fee_kobo: number
  net_kobo: number; purpose: string; destination: 'bank' | 'wallet'; beneficiary: Beneficiary | null; calc: Record<string, any>; requested_by: string; member_user_id: string | null
  group_approvals_required: number; directors_required: number; exception_status: string; claimed_by: string | null; paid_at: string | null; bank_reference: string | null
  has_proof: boolean; round: number; confirmed_at: string | null; closed_reason: string | null; is_test: boolean; created_at: string; transfer_initiator_id?: string | null; transfer_approver_id?: string | null
}
export interface WithdrawalDetail extends Withdrawal {
  approvals: { stage: string; round: number; approver: string; decision: string; reason: string | null; at: string }[]
  events: { action: string; actor_id: string | null; data: Record<string, any>; at: string }[]
  proof_ref?: string
}
export interface PreviewOut { gross_kobo: number; fee_bps: number; fee_kobo: number; net_kobo: number; available_kobo: number; enough_funds: boolean; directors_required: number
  group_approvals_required: number; needs_limit_exception: boolean; daily_limit_kobo: number; withdrawn_today_kobo: number }
export interface Quote { fee_kobo: number; wallet_debit_kobo: number; group_credit_kobo: number; amount_kobo: number; total_due_kobo: number; next_due_kobo: number; charge_disclosure: string }
export interface Receipt { status: string; reference: string; group: string; amount_kobo: number; fee_kobo: number; wallet_debit_kobo: number; applied: { cycle_no: number; due_date: string; amount_kobo: number; now: string }[]; carried_forward_kobo: number; group_balance_kobo: number; is_test: boolean }
export interface ExitQuote { share_kobo: number; group_exit_charge_kobo: number; gross_kobo: number; platform_fee_bps: number; platform_fee_kobo: number; net_payable_kobo: number
  outstanding_obligations_kobo: number; exit_policy_text: string | null; explanation: string }
export interface PlanChange { id: string; status: string; proposal: Record<string, any>; reason: string; effective_cycle_no: number; proposed_by_me: boolean; approvals: number; i_voted: boolean }

/* ───────── hooks ───────── */
export const useGQ = <T = any>(name: string, url: string, params?: Record<string, unknown>, enabled = true) =>
  useQuery<T>({ queryKey: [...KEY, name, url, params], enabled, queryFn: async () => (await api.get(url, { params })).data })

/** One mutation helper: runs the call, refreshes every Groups screen, shows the server's plain-language message. */
export function useGAction<TVars, TRes = any>(fn: (v: TVars) => Promise<TRes>, opts?: { success?: string; onSuccess?: (r: TRes) => void }) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => { qc.invalidateQueries({ queryKey: KEY }); if (opts?.success) toast.success(opts.success); opts?.onSuccess?.(r) },
    onError: (e) => { if ((e as Error)?.message !== 'Cancelled') toast.error(getErrorMessage(e)) },
  })
}

export const useGroupsConfig = () => useGQ<GroupsConfig>('config', '/groups/config')

/* ───────── words ───────── */
export const STATUS: Record<string, { tone: 'amber' | 'green' | 'red' | 'grey' | 'blue'; label: string }> = {
  pending_group_approval: { tone: 'amber', label: 'Waiting for the group' },
  awaiting_monieking_approval: { tone: 'blue', label: 'With MonieKing' },
  approved: { tone: 'blue', label: 'Approved' },
  claimed: { tone: 'blue', label: 'Being processed' },
  processing: { tone: 'blue', label: 'Being paid' },
  paid_awaiting_confirmation: { tone: 'amber', label: 'Paid: please confirm' },
  confirmed: { tone: 'green', label: 'Completed' },
  disputed: { tone: 'red', label: 'Disputed' },
  rejected: { tone: 'red', label: 'Not approved' },
  cancelled: { tone: 'grey', label: 'Cancelled' },
}
export const KIND: Record<string, string> = { withdrawal: 'Withdrawal', refund: 'Refund', exit: 'Exit payment', closure: 'Closing payment', rotation: 'Rotation payout' }
export const bpsText = (bps: number) => `${+(bps / 100).toFixed(2)}%`
export const FREQ: Record<string, string> = { daily: 'Daily', weekly: 'Weekly', monthly: 'Monthly' }
