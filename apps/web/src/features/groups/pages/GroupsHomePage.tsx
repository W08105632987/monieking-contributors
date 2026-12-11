import { useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { pageFade } from '@/lib/motion'
import { useNavigate } from 'react-router-dom'
import { HelpCircle, Link2, Plus, UsersRound } from 'lucide-react'
import { formatNaira } from '@/lib/utils'
import { post, useGAction, useGQ, useGroupsConfig, STATUS, type MyGroup } from '../api'
import { GroupCelebration } from '../Celebration'
import { GroupsOnboarding, groupsIntroSeen } from '../Onboarding'
import { BigButton, Card, Empty, Field, GroupsPage, Pill, Sheet, Skel, inputCls } from '../ui'

const CATEGORY_LABEL: Record<string, string> = { family: 'Family', cooperative: 'Cooperative', association: 'Association', business: 'Business', community: 'Community',
  church_mosque: 'Church / mosque', school: 'School', project: 'Project', other: 'Other' }

/** My groups, plus creating one or joining with an invitation link. */
export default function GroupsHomePage() {
  const nav = useNavigate()
  const { data: cfg } = useGroupsConfig()
  const { data } = useGQ<{ groups: MyGroup[] }>('mine', '/groups/mine')
  const [create, setCreate] = useState(false)
  const [made, setMade] = useState<string | null>(null)   // id of the group just created: shows the celebration, then opens it
  const [guide, setGuide] = useState(() => !groupsIntroSeen())   // first visit shows the walk-through; the ? button brings it back
  const [join, setJoin] = useState(false)
  const [link, setLink] = useState('')
  const [f, setF] = useState({ name: '', purpose: '', category: 'family', member_limit: '', amount_visibility: 'officers', exit_policy_text: '', exit_charge_pct: '0' })
  const make = useGAction(() => post('/groups', { name: f.name.trim(), purpose: f.purpose.trim() || null, category: f.category, member_limit: f.member_limit ? Number(f.member_limit) : null,
    amount_visibility: f.amount_visibility, exit_policy_text: f.exit_policy_text.trim() || null, exit_charge_bps: Math.round(Number(f.exit_charge_pct || 0) * 100) }),
  { onSuccess: (r: any) => { setCreate(false); window.setTimeout(() => setMade(r.id), 300) } })   // after the form has slid away, so two things never animate at once

  // Fetch the screens people open next while they read this one, so tapping never waits on a download.
  useEffect(() => {
    const t = window.setTimeout(() => { void import('./JoinGroupPage'); void import('./GroupPage') }, 400)
    return () => window.clearTimeout(t)
  }, [])

  const token = (() => { try { const u = new URL(link.trim()); return u.searchParams.get('token') || '' } catch { return link.trim() } })()
  return (
    <GroupsPage title="MonieKing Groups" subtitle="Save together, with clear records" back="/customer/dashboard"
      right={<div className="flex items-center gap-2"><button onClick={() => setGuide(true)} aria-label="How Groups works" className="flex h-9 w-9 items-center justify-center rounded-full bg-green-100 text-green-700 dark:bg-night-600 dark:text-night-100"><HelpCircle className="h-5 w-5" /></button>{cfg?.can_create && <button onClick={() => setCreate(true)} className="flex h-9 items-center gap-1 rounded-full bg-green-700 px-3 text-xs font-extrabold text-white"><Plus className="h-4 w-4" />New</button>}</div>}>
      {made && <GroupCelebration eyebrow="Done" title="Your group is ready!" body="Next, set up its plan and invite the people who will join you." cta="Set it up" onDone={() => nav(`/groups/${made}`)} />}
      {guide && <GroupsOnboarding testMoney={cfg?.test_money_only ?? true} onClose={() => setGuide(false)} />}
      {!data ? <div className="space-y-3"><Skel h="h-20" /><Skel h="h-20" /></div> : !data.groups.length ? (
        <Empty icon={<UsersRound className="h-7 w-7" />} title="No groups yet"
          text={cfg?.can_create ? 'Start a group for your family, association or project, or join one with an invitation link.' : (cfg?.why_not ?? 'Join a group with an invitation link.')}
          action={<div className="space-y-2">{cfg?.can_create && <BigButton onClick={() => setCreate(true)}>Create a group</BigButton>}<BigButton tone="ghost" onClick={() => setJoin(true)}>I have an invitation</BigButton></div>} />
      ) : (
        <motion.div className="space-y-3" {...pageFade}>
          {data.groups.map((g) => {
            const t = g.status === 'active' ? { tone: 'green' as const, label: 'Active' } : g.status === 'draft' ? { tone: 'amber' as const, label: 'Being set up' } : (STATUS[g.status] ?? { tone: 'grey' as const, label: g.status })
            return (
              <Card key={g.id} onClick={() => nav(`/groups/${g.id}`)}>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0"><p className="truncate font-extrabold text-green-900 dark:text-white">{g.name}</p><p className="text-xs text-green-600 dark:text-night-200">{g.group_no} · you are {g.my_role === 'admin' ? 'the admin' : g.my_role === 'officer' ? 'an officer' : 'a member'}</p></div>
                  <div className="flex flex-col items-end gap-1"><Pill tone={t.tone}>{t.label}</Pill>{g.is_test && <Pill tone="amber">Test</Pill>}</div>
                </div>
                {g.balance_kobo !== null && <p className="mt-2 text-lg font-extrabold text-green-900 dark:text-white">{formatNaira(g.balance_kobo)}</p>}
              </Card>
            )
          })}
          <BigButton tone="ghost" onClick={() => setJoin(true)}><Link2 className="h-4 w-4" />Join with an invitation</BigButton>
        </motion.div>
      )}

      <Sheet open={join} onClose={() => setJoin(false)} title="Join a group">
        <div className="space-y-3">
          <Field label="Paste the invitation link" hint="You will read the group's full terms before you join."><input value={link} onChange={(e) => setLink(e.target.value)} className={inputCls} placeholder="https://…/groups/join?token=…" /></Field>
          <BigButton disabled={!token} onClick={() => { setJoin(false); window.setTimeout(() => nav(`/groups/join?token=${encodeURIComponent(token)}`), 180) }}>Read the terms</BigButton>
        </div>
      </Sheet>

      <Sheet open={create} onClose={() => setCreate(false)} title="Create a group">
        <div className="space-y-3">
          <Field label="Group name"><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} className={inputCls} maxLength={120} /></Field>
          <Field label="What is the money for?"><input value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })} className={inputCls} maxLength={300} placeholder="e.g. Building our family house" /></Field>
          <Field label="Type of group"><select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} className={inputCls}>{(cfg?.categories ?? Object.keys(CATEGORY_LABEL)).map((c) => <option key={c} value={c}>{CATEGORY_LABEL[c] ?? c}</option>)}</select></Field>
          <Field label="Most people in the group" hint={`Up to ${cfg?.max_members ?? 50}. You need at least an admin and ${cfg?.min_officers ?? 2} officers.`}><input inputMode="numeric" value={f.member_limit} onChange={(e) => setF({ ...f, member_limit: e.target.value.replace(/\D/g, '') })} className={inputCls} placeholder={String(cfg?.max_members ?? 50)} /></Field>
          <Field label="Who sees each member's amounts?" hint="Everyone can always see who has paid and who has not.">
            <select value={f.amount_visibility} onChange={(e) => setF({ ...f, amount_visibility: e.target.value })} className={inputCls}><option value="officers">Only officers (members see their own)</option><option value="members">Every member</option></select></Field>
          <Field label="If someone leaves or the group closes" hint="Members must accept this before they join. Nobody loses their money just for leaving."><textarea value={f.exit_policy_text} onChange={(e) => setF({ ...f, exit_policy_text: e.target.value })} rows={4} className={inputCls} placeholder="e.g. A member who leaves gets back their share of what the group still holds, after the leaving charge below." /></Field>
          <Field label="Leaving charge kept by the group (%)" hint="0 to 20. Shown to every member before they join."><input inputMode="decimal" value={f.exit_charge_pct} onChange={(e) => setF({ ...f, exit_charge_pct: e.target.value.replace(/[^\d.]/g, '') })} className={inputCls} /></Field>
          <BigButton loading={make.isPending} disabled={f.name.trim().length < 3} onClick={() => make.mutate(undefined)}>Create group</BigButton>
        </div>
      </Sheet>
    </GroupsPage>
  )
}
