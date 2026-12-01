import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'

export interface CenterPayment {
  id: string; status: 'pending' | 'completed' | 'failed' | string; provider: string; category: string | null; biller: string | null; product: string | null
  customer_id: string; customer_name: string | null; customer_phone: string | null; target: string; amount_kobo: number; vend_amount_kobo: number | null
  created_at: string | null; age_minutes: number | null; completed_at: string | null; last_checked_at: string | null
  needs_review: boolean; never_sent: boolean; failure_reason: string | null; monnify_reference: string | null; supplier_reference: string | null; failed_over_from: string | null
}
export interface PaymentDetail extends CenterPayment {
  token_issued: boolean; commission_kobo: number; markup_kobo: number
  customer_wallet: { reference: string; type: string; amount_kobo: number; at: string | null }[]
  monnify_wallet: { id: string; direction: string; amount_kobo: number; reference: string | null; at: string | null; source: string }[]
  timeline: { at: string; what: string }[]
}
export interface Finding {
  key: string; kind: string; severity: 'high' | 'medium' | 'info'; detail: string; amount_kobo: number | null
  request_id: string | null; event_id: string | null; reference: string | null; acknowledged?: boolean; ack_note?: string | null
}
export interface ReconSummary {
  requests: number; wallet_events: number; matched: number; judged_without_debit: number; wallet_debits_kobo: number; expected_debits_kobo: number
  coverage_from: string | null; coverage_to: string | null; counts: { high: number; medium: number; info: number }; balanced: boolean; open_high?: number
}
export interface Overview {
  as_of: string
  pending: { count: number; oldest_minutes: number | null; needs_review: number; refund_on_hold: number; never_sent: number }
  suppliers_24h: Record<string, { completed: number; failed: number; pending: number; success_rate: number | null }>
  money_24h: { sales_kobo: number; commission_kobo: number; markup_kobo: number; completed: number }
  wallets: { monnify: { reachable: boolean; available_kobo?: number | null }; gyk: { reachable: boolean; balance_kobo?: number | null } }
  active_incident: null | { id: string; supplier: string; opened_at: string; reason: string | null; trip_kind: string }
  wallet_events: { last_webhook_at: string | null; count_24h: number }
  reconciliation: null | { id: string; ran_at: string; period_start: string; period_end: string; summary: ReconSummary }
}
export interface Incident {
  id: string; supplier: string; opened_at: string; closed_at: string | null; trip_kind: string; reason: string | null; clean_probes: number
  history_lossy: boolean | null; anchors_checked: number; anchors_missing: number; resolved_at: string | null; caught: number; still_pending: number
}
export interface IncidentDetail extends Incident {
  payments: { id: string; created_at: string; status: string; phone: string; amount_kobo: number; supplier_cost_kobo: number | null; reference: string | null; vend_sent: boolean }[]
  balance_trail: { at: string; balance_kobo: number }[]
  forensics: { pending_with_vend_sent: number; pending_cost_kobo: number; balance_drop_kobo: number | null }
}
export interface BulkResult { dry_run: boolean; summary: Record<string, number>; results: { id: string; result: string; why?: string }[] }
export interface WalletEvent { id: string; source: string; direction: string; amount_kobo: number; reference: string | null; narration: string | null; balance_after_kobo: number | null; at: string; request_id: string | null; match_kind: string | null }

const base = '/director/bills-center'

export const useCenterOverview = () => useQuery({ queryKey: ['bills-center', 'overview'], refetchInterval: 30_000, queryFn: async () => (await api.get<Overview>(`${base}/overview`)).data })
export const useCenterQueue = () => useQuery({ queryKey: ['bills-center', 'queue'], refetchInterval: 30_000, queryFn: async () => (await api.get<CenterPayment[]>(`${base}/queue`)).data })
export const useCenterSearch = (q: string) => useQuery({ queryKey: ['bills-center', 'search', q], enabled: q.trim().length >= 3, queryFn: async () => (await api.get<CenterPayment[]>(`${base}/search`, { params: { q: q.trim() } })).data })
export const useCenterPayment = (id: string | null) => useQuery({ queryKey: ['bills-center', 'payment', id], enabled: !!id, queryFn: async () => (await api.get<PaymentDetail>(`${base}/payments/${id}`)).data })
export const useCenterRuns = () => useQuery({ queryKey: ['bills-center', 'runs'], queryFn: async () => (await api.get<{ id: string; ran_at: string; period_start: string; period_end: string; summary: ReconSummary }[]>(`${base}/reconcile/runs`)).data })
export const useCenterRun = (id: string | null) => useQuery({ queryKey: ['bills-center', 'run', id], enabled: !!id, queryFn: async () => (await api.get<{ summary: ReconSummary; findings: Finding[]; period_start: string; period_end: string }>(`${base}/reconcile/runs/${id}`)).data })
export const useWalletEvents = (direction: string, matched: string, page: number) => useQuery({
  queryKey: ['bills-center', 'events', direction, matched, page],
  queryFn: async () => (await api.get<{ total: number; items: WalletEvent[] }>(`${base}/wallet-events`, { params: { direction: direction || undefined, matched: matched || undefined, limit: 50, offset: page * 50 } })).data,
})

export const useIncidents = () => useQuery({ queryKey: ['bills-center', 'incidents'], refetchInterval: 30_000, queryFn: async () => (await api.get<Incident[]>(`${base}/incidents`)).data })
export const useIncident = (id: string | null) => useQuery({ queryKey: ['bills-center', 'incident', id], enabled: !!id, queryFn: async () => (await api.get<IncidentDetail>(`${base}/incidents/${id}`)).data })

export function useIncidentActions() {
  const qc = useQueryClient()
  const done = () => qc.invalidateQueries({ queryKey: ['bills-center'] })
  return {
    bulk: useMutation({
      mutationFn: async (v: { id: string; note: string; dry_run: boolean; items: { id: string; decision: 'delivered' | 'refund'; supplier_reference?: string }[] }) =>
        (await api.post<BulkResult>(`${base}/incidents/${v.id}/resolve-bulk`, { note: v.note, dry_run: v.dry_run, items: v.items })).data,
      onSuccess: (_d, v) => { if (!v.dry_run) done() },
    }),
    markResolved: useMutation({ mutationFn: async (v: { id: string; note: string }) => (await api.post(`${base}/incidents/${v.id}/mark-resolved`, { note: v.note })).data, onSuccess: done }),
    downloadCsv: async (id: string) => {
      const res = await api.get(`${base}/incidents/${id}/export.csv`, { responseType: 'blob' })
      const url = URL.createObjectURL(res.data as Blob); const a = document.createElement('a')
      a.href = url; a.download = `incident-${id}.csv`; a.click(); URL.revokeObjectURL(url)
    },
  }
}

export function useCenterActions() {
  const qc = useQueryClient()
  const done = () => qc.invalidateQueries({ queryKey: ['bills-center'] })
  return {
    recheck: useMutation({ mutationFn: async (id: string) => (await api.post<PaymentDetail>(`${base}/payments/${id}/recheck`)).data, onSuccess: done }),
    refund: useMutation({ mutationFn: async (v: { id: string; note: string }) => (await api.post<PaymentDetail>(`${base}/payments/${v.id}/refund`, { note: v.note })).data, onSuccess: done }),
    complete: useMutation({ mutationFn: async (v: { id: string; note: string; supplier_reference?: string }) => (await api.post<PaymentDetail>(`${base}/payments/${v.id}/complete`, { note: v.note, supplier_reference: v.supplier_reference || null })).data, onSuccess: done }),
    reconcile: useMutation({ mutationFn: async (v: { start: string; end: string }) => (await api.post<{ summary: ReconSummary; findings: Finding[] }>(`${base}/reconcile`, null, { params: v })).data, onSuccess: done }),
    acknowledge: useMutation({ mutationFn: async (v: { key: string; kind: string; note: string }) => (await api.post(`${base}/reconcile/acknowledge`, v)).data, onSuccess: done }),
    importStatement: useMutation({
      mutationFn: async (file: File) => { const f = new FormData(); f.append('file', file); return (await api.post<{ rows: number; new: number; already_known: number; problems: string[]; problem_count: number }>(`${base}/wallet-events/import-statement`, f)).data },
      onSuccess: done,
    }),
  }
}
