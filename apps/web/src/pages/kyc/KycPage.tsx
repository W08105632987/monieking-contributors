import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowLeft, Fingerprint, Mail, Pencil, ScanLine, ShieldCheck, Check } from 'lucide-react'
import { api, getErrorMessage } from '@/lib/api'
import { withPin, isPinCancelled } from '@/lib/pin'
import { fireConfetti } from '@/lib/confetti'
import { haptic } from '@/lib/haptics'
import { EASE_OUT } from '@/lib/motion'
import { useAuthStore } from '@/store/auth.store'
import { AnimatedSize, CheckDraw, CodeBoxes, FlowButton, StepBar } from '@/components/flow'
import { cn } from '@/lib/utils'

type Key = 'name' | 'email' | 'nin' | 'done'
interface Preview { verified_name: string; registered_name: string; name_matches: boolean; id_masked: string; proof: string; message: string | null }

const LABEL: Record<Exclude<Key, 'done'>, string> = { name: 'Your name', email: 'Email', nin: 'NIN' }

/** Every step fades and rises a little. Opacity + transform only, so it stays smooth on a mid-range phone. */
const pane = {
  initial: { opacity: 0, y: 14 },
  animate: { opacity: 1, y: 0, transition: { duration: 0.3, ease: EASE_OUT } },
  exit: { opacity: 0, transition: { duration: 0.14 } },
}

const inputCls = 'w-full rounded-2xl border-2 border-green-200 bg-white px-4 py-3.5 text-base font-bold text-green-950 outline-none transition-colors focus:border-green-600 dark:border-night-500 dark:bg-night-800 dark:text-white'

/**
 * Identity check for customers and officers: your name → email (optional) → NIN → done.
 * The whole page is one vertically centred column, and the card glides between heights, so no step ever jumps or sits off-centre.
 * The email step disappears by itself whenever the email service cannot send (its free allowance is used up).
 */
export default function KycPage() {
  const nav = useNavigate()
  const qc = useQueryClient()
  const user = useAuthStore((s) => s.user)
  const setUser = useAuthStore((s) => s.setUser)
  const home = user?.role === 'officer' ? '/officer/dashboard' : user?.role === 'service_worker' ? '/worker/dashboard' : '/customer/dashboard'
  const alreadyDone = !!(user?.nin_linked || user?.bvn_linked)

  const [key, setKey] = useState<Key>(alreadyDone ? 'done' : 'name')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [shake, setShake] = useState(0)

  // name
  const [editingName, setEditingName] = useState(false)
  const [nameDraft, setNameDraft] = useState('')
  // email
  const emailStatus = useQuery({ queryKey: ['email-status'], queryFn: async () => (await api.get<{ available: boolean }>('/auth/email/status')).data, staleTime: 60_000, retry: false, enabled: !alreadyDone })
  const [emailGone, setEmailGone] = useState(false)
  const [emailState, setEmailState] = useState<'idle' | 'sent'>('idle')
  const [email, setEmail] = useState(user?.email ?? '')
  const [code, setCode] = useState('')
  const [emailInfo, setEmailInfo] = useState('')
  // nin
  const [nin, setNin] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [scanning, setScanning] = useState(false)

  const emailOn = !emailGone && emailStatus.data?.available === true && !user?.email_verified
  const flow = useMemo<Exclude<Key, 'done'>[]>(() => (emailOn ? ['name', 'email', 'nin'] : ['name', 'nin']), [emailOn])
  const idx = key === 'done' ? flow.length : Math.max(flow.indexOf(key), 0)

  // The email step vanished (service out of allowance): carry on to the NIN without any fuss.
  useEffect(() => { if (key === 'email' && !emailOn) { setErr(''); setKey('nin') } }, [key, emailOn])

  const go = (k: Key) => { setErr(''); setKey(k) }
  const next = () => go(flow[idx + 1] ?? 'done')
  const fail = (e: unknown) => { setErr(getErrorMessage(e)); setShake((n) => n + 1); haptic('error') }

  /* ───── name ───── */
  const saveName = async () => {
    const nextName = nameDraft.trim().replace(/\s+/g, ' ')
    if (busy || nextName.length < 3) return
    setBusy(true); setErr('')
    try {
      await withPin((pin) => api.post('/wallets/me/kyc/correct-name', { new_name: nextName, pin }),
        { title: 'Confirm with your PIN', message: `Enter your 4-digit payment PIN to change your name to ${nextName}.`, skipKyc: true })
      if (user) setUser({ ...user, full_name: nextName })
      qc.invalidateQueries({ queryKey: ['wallet'] })
      setEditingName(false); setPreview(null); setNin('')
    } catch (e) { if (!isPinCancelled(e)) fail(e) } finally { setBusy(false) }
  }
  const startEditName = () => { setNameDraft(user?.full_name ?? ''); setErr(''); setEditingName(true); setKey('name') }

  /* ───── email (optional) ───── */
  const sendCode = async () => {
    const e = email.trim().toLowerCase()
    if (busy || !/^\S+@\S+\.\S+$/.test(e)) { if (!busy) { setErr('Enter a valid email address.'); setShake((n) => n + 1) } return }
    setBusy(true); setErr(''); setEmailInfo('')
    try {
      const { data } = await api.post<{ sent: boolean; unavailable?: boolean; message?: string }>('/auth/email/send-code', { email: e })
      if (data.unavailable) { setEmailGone(true); return }
      if (data.sent) { setEmailState('sent'); setCode('') }
      setEmailInfo(data.message ?? '')
    } catch (er) { fail(er) } finally { setBusy(false) }
  }
  const verifyCode = async () => {
    if (busy || code.length !== 6) return
    setBusy(true); setErr('')
    try {
      await api.post('/auth/email/verify', { code })
      haptic('success')
      if (user) setUser({ ...user, email: email.trim().toLowerCase(), email_verified: true })
      qc.invalidateQueries({ queryKey: ['wallet'] })
      setTimeout(() => go('nin'), 450)
    } catch (er) { fail(er) } finally { setBusy(false) }
  }

  /* ───── NIN ───── */
  const checkNin = async () => {
    if (busy || nin.length !== 11) return
    setBusy(true); setScanning(true); setErr(''); setPreview(null)
    const minimum = new Promise((r) => setTimeout(r, 1300))   // let the check breathe, even on a fast answer
    try {
      const [{ data }] = await Promise.all([api.post<Preview>('/wallets/me/kyc/nin/preview', { number: nin }), minimum])
      setPreview(data)
    } catch (e) { await minimum; fail(e) } finally { setBusy(false); setScanning(false) }
  }
  const confirm = async () => {
    if (busy || !preview?.name_matches) return
    setBusy(true); setErr('')
    try {
      await withPin((pin) => api.post('/wallets/me/kyc/nin/confirm', { number: nin, proof: preview.proof, auth_method: 'password', pin }),
        { title: 'Confirm with your PIN', message: `Enter your 4-digit payment PIN to confirm ${preview.verified_name}.`, skipKyc: true })
      if (user) setUser({ ...user, nin_linked: true, nin_last4: nin.slice(-4), kyc_complete: true })
      qc.invalidateQueries({ queryKey: ['wallet'] })
      qc.invalidateQueries({ queryKey: ['notifications'] })
      haptic('success')
      go('done')
      fireConfetti({ count: 140, duration: 2400 })
    } catch (e) { if (!isPinCancelled(e)) fail(e) } finally { setBusy(false) }
  }

  const errLine = err && (
    <motion.p key={shake} role="alert" animate={{ x: [0, -6, 6, -4, 4, 0] }} transition={{ duration: 0.35 }} className="mt-3 text-center text-xs font-semibold text-red-600">{err}</motion.p>
  )

  return (
    <div
      className="relative flex min-h-dvh flex-col overflow-hidden bg-hero-gradient px-5 dark:bg-night-gradient"
      style={{ paddingTop: 'max(1rem, env(safe-area-inset-top))', paddingBottom: 'max(1.5rem, env(safe-area-inset-bottom))' }}
    >
      {/* soft light, painted as a gradient (a blurred, animated layer would cost frames for nothing) */}
      <div aria-hidden className="pointer-events-none absolute inset-0"
        style={{ background: 'radial-gradient(60% 40% at 90% 0%, rgba(251,191,36,0.16), transparent 70%), radial-gradient(60% 40% at 0% 100%, rgba(74,222,128,0.14), transparent 70%)' }} />

      <button onClick={() => (key === 'done' ? nav(home, { replace: true }) : nav(-1))} aria-label="Back"
        className="relative z-[1] flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-white/10 active:scale-95 transition-transform">
        <ArrowLeft className="h-5 w-5 text-white" />
      </button>

      {/* One centred column for every step, including the last */}
      <div className="relative z-[1] mx-auto flex w-full max-w-md flex-1 flex-col justify-center py-6">
        <h1 className="text-3xl font-extrabold leading-tight text-white">{key === 'done' ? 'KYC complete' : 'Verify your identity'}</h1>
        <p className="mb-5 mt-1 text-sm text-green-200">
          {key === 'done' ? 'Thank you. You now have full access.' : `${flow.length} quick steps. About a minute, and you only do it once.`}
        </p>

        {key !== 'done' && <StepBar className="mb-5" labels={flow.map((k) => LABEL[k])} current={idx} />}

        <AnimatedSize className="rounded-3xl bg-white/95 shadow-2xl dark:bg-night-700/95">
          <AnimatePresence initial={false} mode="popLayout">
            {/* ───── name ───── */}
            {key === 'name' && (
              <motion.div key="name" {...pane} className="p-5">
                <h2 className="text-lg font-extrabold text-green-950 dark:text-white">Is this your name?</h2>
                <p className="mt-1 text-xs leading-relaxed text-green-600 dark:text-night-300">Taken from your registration. It must be spelt exactly as on your NIN. Wrong, or a nickname? Edit it now, before you verify.</p>
                {editingName ? (
                  <div className="mt-4">
                    <input value={nameDraft} onChange={(e) => setNameDraft(e.target.value)} autoFocus maxLength={200} placeholder="Full name as on your NIN" className={inputCls} />
                    {errLine}
                    <div className="mt-4 space-y-1">
                      <FlowButton onClick={saveName} loading={busy} disabled={nameDraft.trim().length < 3}>Save name (confirm with PIN)</FlowButton>
                      <FlowButton variant="text" onClick={() => { setEditingName(false); setErr('') }} disabled={busy}>Cancel</FlowButton>
                    </div>
                  </div>
                ) : (
                  <>
                    <div className="mt-4 flex items-center gap-3 rounded-2xl border border-green-200 bg-green-50 px-4 py-4 dark:border-night-500 dark:bg-night-600">
                      <span className="min-w-0 flex-1 truncate text-base font-extrabold text-green-950 dark:text-white">{user?.full_name}</span>
                      <button onClick={startEditName} className="flex shrink-0 items-center gap-1 rounded-full bg-white px-3 py-1.5 text-xs font-bold text-green-800 shadow-sm active:scale-95 transition-transform dark:bg-night-500 dark:text-white"><Pencil className="h-3.5 w-3.5" /> Edit</button>
                    </div>
                    <div className="mt-5"><FlowButton onClick={next}>Yes, continue</FlowButton></div>
                  </>
                )}
              </motion.div>
            )}

            {/* ───── email (optional) ───── */}
            {key === 'email' && (
              <motion.div key="email" {...pane} className="p-5">
                <div className="flex items-center justify-between">
                  <h2 className="text-lg font-extrabold text-green-950 dark:text-white">Add your email</h2>
                  <span className="rounded-full bg-green-100 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide text-green-700 dark:bg-night-500 dark:text-night-100">Optional</span>
                </div>
                <p className="mt-1 text-xs leading-relaxed text-green-600 dark:text-night-300">
                  {emailState === 'sent' ? <>We sent a 6-digit code to <b>{email.trim().toLowerCase()}</b>.</> : 'Useful for recovering your account and for receipts. You can skip this and still finish.'}
                </p>
                {emailState === 'idle' ? (
                  <div className="mt-4">
                    <div className="relative">
                      <Mail className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-green-500" />
                      <input value={email} onChange={(e) => { setEmail(e.target.value); setErr('') }} type="email" inputMode="email" autoComplete="email" autoFocus placeholder="you@example.com" className={cn(inputCls, 'pl-12')} />
                    </div>
                    {errLine}
                    <div className="mt-4"><FlowButton onClick={sendCode} loading={busy} disabled={!email.trim()}>Send me a code</FlowButton></div>
                  </div>
                ) : (
                  <div className="mt-5">
                    <CodeBoxes value={code} onChange={(v) => { setCode(v); setErr('') }} autoFocus invalid={!!err} />
                    {emailInfo && <p className="mt-3 text-center text-xs font-semibold text-green-700 dark:text-night-200">{emailInfo}</p>}
                    {errLine}
                    <div className="mt-4 space-y-1">
                      <FlowButton onClick={verifyCode} loading={busy} disabled={code.length !== 6}>Confirm code</FlowButton>
                      <FlowButton variant="text" onClick={() => { setEmailState('idle'); setErr('') }} disabled={busy}>Use a different email</FlowButton>
                    </div>
                  </div>
                )}
                <div className="mt-1"><FlowButton variant="text" onClick={next} disabled={busy}>Skip for now</FlowButton></div>
              </motion.div>
            )}

            {/* ───── NIN ───── */}
            {key === 'nin' && (
              <motion.div key="nin" {...pane} className="p-5">
                <h2 className="text-lg font-extrabold text-green-950 dark:text-white">Verify your NIN</h2>
                <p className="mt-1 text-xs leading-relaxed text-green-600 dark:text-night-300">Enter your 11-digit National Identification Number. We check it against the official record and show you the name on it before you confirm.</p>

                {!preview && !scanning && (
                  <div className="mt-5">
                    <CodeBoxes value={nin} onChange={(v) => { setNin(v); setErr('') }} length={11} autoFocus invalid={!!err} />
                    {errLine}
                    <div className="mt-5"><FlowButton onClick={checkNin} disabled={nin.length !== 11}>Verify my NIN</FlowButton></div>
                  </div>
                )}

                {scanning && (
                  <div className="flex flex-col items-center py-8" role="status">
                    <div className="relative flex h-24 w-24 items-center justify-center rounded-full bg-green-900 dark:bg-night-500">
                      <motion.span className="absolute inset-0 rounded-full border-4 border-green-300/60" animate={{ scale: [1, 1.45], opacity: [0.7, 0] }} transition={{ duration: 1.3, repeat: Infinity, ease: 'easeOut' }} />
                      <Fingerprint className="h-11 w-11 text-green-200" />
                    </div>
                    <p className="mt-5 flex items-center gap-2 text-sm font-bold text-green-900 dark:text-white"><ScanLine className="h-4 w-4" /> Checking official records…</p>
                  </div>
                )}

                {preview && !scanning && (
                  <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0, transition: { duration: 0.3, ease: EASE_OUT } }} className="mt-4">
                    <div className={cn('rounded-2xl p-4', preview.name_matches ? 'bg-green-50 dark:bg-night-600' : 'bg-red-50 dark:bg-red-900/20')}>
                      <p className="text-[11px] font-bold uppercase tracking-wide text-green-600 dark:text-night-300">Name on NIN {preview.id_masked}</p>
                      <p className="mt-1 text-xl font-extrabold text-green-950 dark:text-white">{preview.verified_name}</p>
                      {preview.name_matches
                        ? <p className="mt-2 flex items-center gap-1.5 text-xs font-semibold text-green-700 dark:text-green-300"><ShieldCheck className="h-4 w-4" /> Matches your MonieKing name</p>
                        : <p className="mt-2 text-xs font-semibold text-red-600">{preview.message}</p>}
                    </div>
                    {err && <p role="alert" className="mt-3 text-xs font-semibold text-red-600">{err}</p>}
                    <div className="mt-4 space-y-1">
                      {preview.name_matches
                        ? <FlowButton onClick={confirm} loading={busy}><Check className="h-4 w-4" strokeWidth={3} />Yes, that's me. Confirm with PIN</FlowButton>
                        : <FlowButton variant="ghost" onClick={startEditName} disabled={busy}><Pencil className="h-4 w-4" />My name is spelt wrong. Edit it</FlowButton>}
                      <FlowButton variant="text" onClick={() => { setPreview(null); setErr(''); setNin('') }} disabled={busy}>
                        {preview.name_matches ? 'Not me / use a different NIN' : 'Try a different NIN'}
                      </FlowButton>
                    </div>
                  </motion.div>
                )}
              </motion.div>
            )}

            {/* ───── done ───── */}
            {key === 'done' && (
              <motion.div key="done" {...pane} className="p-7 text-center">
                <div className="mx-auto mb-5 flex h-28 w-28 items-center justify-center"><CheckDraw /></div>
                <h2 className="text-2xl font-extrabold text-green-950 dark:text-white">You're verified 🎉</h2>
                <p className="mt-2 text-sm leading-relaxed text-green-700 dark:text-night-200">
                  Thank you{user?.full_name ? `, ${user.full_name.split(' ')[0]}` : ''}! You now have full access: contributions, airtime, bills and every other service.
                </p>
                <div className="mt-6"><FlowButton onClick={() => nav(home, { replace: true })}>Go to my dashboard</FlowButton></div>
              </motion.div>
            )}
          </AnimatePresence>
        </AnimatedSize>
      </div>
    </div>
  )
}
