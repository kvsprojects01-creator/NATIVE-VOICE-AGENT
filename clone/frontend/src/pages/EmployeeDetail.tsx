import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, Globe, Megaphone, Phone, RotateCcw, Send, Trash2, Upload } from 'lucide-react'
import {
  Badge, Button, Card, Copy, Empty, ErrorBox, Field, Input, Modal, PageHeader, QueryState, Select, Spinner, StatusBadge, Table, Tabs, Td, Textarea, useRun, useToast,
} from '../components/ui'
import {
  useAddDeliveryMutation, useAddKnowledgeMutation, useCallQuery, useAssignNumberMutation, useDeleteDeliveryMutation, useDeleteEmployeeMutation, useDeleteKnowledgeMutation,
  useDeliveriesQuery, useEmployeeActionMutation, useEmployeeQuery, useEmployeeStatsQuery, useEnableLeadWebhookMutation, useKnowledgeQuery, useLeadWebhookQuery,
  useNumbersQuery, useOutboundTestCallMutation, useRestoreVersionMutation, useRotateLeadSecretMutation, useSandboxChatMutation, useTestDeliveryMutation,
  useTestLeadWebhookMutation, useUpdateEmployeeMutation, useVersionsQuery, useVoicesQuery, useWebTestCallMutation,
} from '../lib/api'
import { CHANNELS, LANGUAGES, TIERS } from '../lib/domain'
import { dateTime, duration, inr, num } from '../lib/format'
import { employeeChannel, type ChatTurn, type Employee, type TestCallResult, type Tier } from '../lib/types'
import { Transcript } from './Conversations'

type TabKey = 'script' | 'settings' | 'training' | 'test' | 'instant' | 'deliveries' | 'versions'
const TAB_LIST: { key: TabKey; label: string }[] = [
  { key: 'script', label: 'Script' }, { key: 'settings', label: 'Settings' }, { key: 'training', label: 'Training' }, { key: 'test', label: 'Test' },
  { key: 'instant', label: 'Lead webhook' }, { key: 'deliveries', label: 'Deliveries' }, { key: 'versions', label: 'Versions' },
]

export default function EmployeeDetail() {
  const { id = '', tab } = useParams()
  const nav = useNavigate()
  const q = useEmployeeQuery(id)
  const stats = useEmployeeStatsQuery(id)
  const [act, actS] = useEmployeeActionMutation()
  const [del] = useDeleteEmployeeMutation()
  const run = useRun()
  const [confirmDelete, setConfirmDelete] = useState(false)
  const current = (TAB_LIST.some((t) => t.key === tab) ? tab : 'script') as TabKey

  if (q.isLoading) return <Spinner />
  if (q.error || !q.data) return <ErrorBox error={q.error ?? { message: 'Employee not found' }} onRetry={q.refetch} />
  const e = q.data
  const ch = employeeChannel(e)
  const active = e.status === 'active'

  return (
    <>
      <Link to="/employees" className="mb-2 inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-ink"><ArrowLeft className="size-3.5" />Employees</Link>
      <PageHeader
        title={e.name}
        sub={<span className="flex flex-wrap items-center gap-1.5">{e.role && <span>{e.role} ·</span>}<span>{CHANNELS[ch].label}</span><span>· {e.language}</span><StatusBadge value={e.status} />{e.is_published ? <Badge tone="ok">Published</Badge> : e.status !== 'draft' && <Badge tone="warn">Draft</Badge>}{e.has_unpublished_changes && e.is_published && <Badge tone="warn">Unpublished changes</Badge>}</span>}
        actions={<>
          {ch === 'bulk' && <Link to={`/campaigns/new?employee=${encodeURIComponent(e.id)}`}><Button variant="outline"><Megaphone className="size-4" />Start campaign</Button></Link>}
          {e.has_unpublished_changes && e.is_published && <Button variant="outline" loading={actS.isLoading} onClick={() => run(act({ id, action: 'revert' }), 'Changes discarded')}><RotateCcw className="size-4" />Discard changes</Button>}
          {(e.has_unpublished_changes || !e.is_published) && <Button loading={actS.isLoading} onClick={() => run(act({ id, action: 'publish' }), 'Published — live calls now use this version')}>Publish</Button>}
          <Button variant="outline" loading={actS.isLoading} onClick={() => run(act({ id, action: active ? 'deactivate' : 'activate' }), active ? 'Paused' : 'Activated')}>{active ? 'Pause' : 'Activate'}</Button>
          <Button variant="ghost" aria-label="Delete employee" onClick={() => setConfirmDelete(true)}><Trash2 className="size-4" /></Button>
        </>}
      />

      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
        {[
          ['Calls today', num(stats.data?.calls_today ?? 0)], ['Talk time today', `${num(stats.data?.minutes_today ?? 0)} min`], ['Qualified leads', num(stats.data?.qualified_count ?? 0)], ['Spent today', inr(stats.data?.spend_today_inr ?? 0, 2)],
        ].map(([l, v]) => <div key={l} className="rounded-lg border border-border bg-card px-3 py-2"><div className="text-[12px] text-muted-foreground">{l}</div><div className="font-semibold tabular-nums text-ink">{v}</div></div>)}
      </div>

      <Tabs tabs={TAB_LIST} value={current} onChange={(k) => nav(`/employees/${encodeURIComponent(id)}/${k}`)} />
      {current === 'script' && <ScriptTab e={e} />}
      {current === 'settings' && <SettingsTab e={e} />}
      {current === 'training' && <TrainingTab id={id} />}
      {current === 'test' && <TestTab e={e} />}
      {current === 'instant' && <WebhookTab id={id} isInstant={ch === 'instant'} />}
      {current === 'deliveries' && <DeliveriesTab id={id} />}
      {current === 'versions' && <VersionsTab id={id} />}

      {confirmDelete && (
        <Modal title={`Delete ${e.name}?`} onClose={() => setConfirmDelete(false)} footer={<>
          <Button variant="outline" onClick={() => setConfirmDelete(false)}>Keep</Button>
          <Button variant="danger" onClick={async () => { if (await run(del(id), 'Employee deleted')) nav('/employees') }}>Delete</Button>
        </>}>
          <p className="text-[13px] text-ink-2">Their call history stays in Conversations. Running campaigns using this employee will stop.</p>
        </Modal>
      )}
    </>
  )
}

// ---------------- Script ----------------
function ScriptTab({ e }: { e: Employee }) {
  const [save, s] = useUpdateEmployeeMutation()
  const run = useRun()
  const [f, setF] = useState({ welcome_message: e.welcome_message ?? '', script: e.script ?? '', agent_information: e.agent_information ?? '' })
  const [sections, setSections] = useState(e.sections ?? [])
  const [vars, setVars] = useState(e.variables ?? [])
  useEffect(() => { setSections(e.sections ?? []); setVars(e.variables ?? []) }, [e.sections, e.variables])

  const submit = (ev: FormEvent) => { ev.preventDefault(); run(save({ id: e.id, ...f, sections, variables: vars.filter((v) => v.key.trim()) }), 'Saved as draft — publish to go live') }
  return (
    <form onSubmit={submit} className="grid grid-cols-1 gap-5 lg:grid-cols-3">
      <div className="space-y-5 lg:col-span-2">
        <Card title="What they say">
          <div className="space-y-4">
            <Field label="Opening line">{(id) => <Textarea id={id} rows={2} value={f.welcome_message} onChange={(x) => setF({ ...f, welcome_message: x.target.value })} />}</Field>
            <Field label="Call script" hint="Use {{name}} style placeholders for contact details from your list.">{(id) => <Textarea id={id} rows={12} value={f.script} onChange={(x) => setF({ ...f, script: x.target.value })} />}</Field>
            {sections.map((sec, i) => (
              <Field key={i} label={sec.heading || sec.label || sec.key || `Step ${i + 1}`}>
                {(id) => <Textarea id={id} rows={3} value={sec.prompt ?? ''} onChange={(x) => setSections(sections.map((y, j) => (j === i ? { ...y, prompt: x.target.value } : y)))} />}
              </Field>
            ))}
          </div>
        </Card>
        <Card title="Business facts and rules">
          <div className="space-y-4">
            <Field label="About your business" hint="Prices, timings, addresses, policies — anything callers may ask.">{(id) => <Textarea id={id} rows={5} value={f.agent_information} onChange={(x) => setF({ ...f, agent_information: x.target.value })} />}</Field>
          </div>
        </Card>
      </div>
      <div className="space-y-5">
        <Card title="Details to capture" actions={<Button type="button" size="sm" variant="outline" onClick={() => setVars([...vars, { key: '', label: '', required: false }])}>Add</Button>}>
          {vars.length === 0 ? <p className="text-[13px] text-muted-foreground">Nothing captured yet. Add things like budget, city or preferred time.</p> : (
            <ul className="space-y-2">
              {vars.map((v, i) => (
                <li key={i} className="flex items-center gap-2">
                  <Input aria-label="Field key" placeholder="key" value={v.key} pattern="[a-z0-9_]+" title="lowercase letters, digits, _" onChange={(x) => setVars(vars.map((y, j) => (j === i ? { ...y, key: x.target.value.toLowerCase().replace(/[^a-z0-9_]/g, '_') } : y)))} />
                  <Input aria-label="Field label" placeholder="Label" value={v.label ?? ''} onChange={(x) => setVars(vars.map((y, j) => (j === i ? { ...y, label: x.target.value } : y)))} />
                  <label className="flex items-center gap-1 text-[12px] text-muted-foreground"><input type="checkbox" checked={!!v.required} onChange={(x) => setVars(vars.map((y, j) => (j === i ? { ...y, required: x.target.checked } : y)))} />Req.</label>
                  <button type="button" className="rounded p-1 text-muted-foreground hover:bg-accent" aria-label="Remove field" onClick={() => setVars(vars.filter((_, j) => j !== i))}><Trash2 className="size-3.5" /></button>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Button type="submit" className="w-full" loading={s.isLoading}>Save changes</Button>
      </div>
    </form>
  )
}

// ---------------- Settings ----------------
function SettingsTab({ e }: { e: Employee }) {
  const voices = useVoicesQuery()
  const numbers = useNumbersQuery()
  const [save, s] = useUpdateEmployeeMutation()
  const [assign, a] = useAssignNumberMutation()
  const run = useRun()
  const [f, setF] = useState({ name: e.name, role: e.role ?? '', language: e.language ?? 'Hindi', voice_id: e.voice_id ?? '', tier: (e.tier ?? 'standard') as Tier })
  const langVoices = (voices.data ?? []).filter((v) => !v.languages?.length || v.languages.some((l) => l.toLowerCase() === f.language.toLowerCase()))

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <Card title="Basics">
        <form className="space-y-4" onSubmit={(ev) => { ev.preventDefault(); if (f.name.trim()) run(save({ id: e.id, ...f, name: f.name.trim() }), 'Settings saved') }}>
          <Field label="Name">{(id) => <Input id={id} required value={f.name} onChange={(x) => setF({ ...f, name: x.target.value })} />}</Field>
          <Field label="Role">{(id) => <Input id={id} value={f.role} onChange={(x) => setF({ ...f, role: x.target.value })} />}</Field>
          <Field label="Language">{(id) => <Select id={id} value={f.language} onChange={(x) => setF({ ...f, language: x.target.value })} options={LANGUAGES.map((l) => ({ value: l, label: l }))} />}</Field>
          <Field label="Voice">{(id) => <Select id={id} value={f.voice_id} onChange={(x) => setF({ ...f, voice_id: x.target.value })} options={[{ value: '', label: 'Choose a voice' }, ...langVoices.map((v) => ({ value: v.id, label: `${v.name}${v.gender ? ` (${v.gender})` : ''}` }))]} />}</Field>
          <Field label="Voice quality">{(id) => <Select id={id} value={f.tier} onChange={(x) => setF({ ...f, tier: x.target.value as Tier })} options={(Object.keys(TIERS) as Tier[]).map((t) => ({ value: t, label: `${TIERS[t].label} — ₹${TIERS[t].perMin}/min` }))} />}</Field>
          <Button type="submit" loading={s.isLoading}>Save</Button>
        </form>
      </Card>
      <Card title="Phone number">
        <p className="mb-3 text-[13px] text-muted-foreground">Calls go out from — and incoming calls ring — this number.</p>
        <QueryState q={numbers}>
          {(nums) => nums.length === 0 ? (
            <Empty title="No numbers yet" action={<Link to="/numbers/buy"><Button size="sm">Get a number</Button></Link>}>Without one, calls use a shared line.</Empty>
          ) : (
            <Field label="Assigned number">
              {(id) => <Select id={id} disabled={a.isLoading} value={e.number_id ?? ''} onChange={(x) => run(assign({ id: e.id, number_id: x.target.value || null }), 'Number updated')} options={[{ value: '', label: 'Shared line' }, ...nums.map((n) => ({ value: n.id, label: `${n.number}${n.assigned_employee_id && n.assigned_employee_id !== e.id ? ` (used by ${n.assigned_employee_name ?? 'another employee'})` : ''}` }))]} />}
            </Field>
          )}
        </QueryState>
      </Card>
    </div>
  )
}

// ---------------- Training ----------------
function TrainingTab({ id }: { id: string }) {
  const q = useKnowledgeQuery(id)
  const [add, a] = useAddKnowledgeMutation()
  const [remove] = useDeleteKnowledgeMutation()
  const run = useRun()
  const [text, setText] = useState('')
  const [category, setCategory] = useState('general')
  const fileRef = useRef<HTMLInputElement>(null)

  const submit = async (ev: FormEvent) => {
    ev.preventDefault()
    if (!text.trim()) return
    if (await run(add({ id, text: text.trim(), category }), 'Added to knowledge')) setText('')
  }
  const loadFile = async (file?: File) => {
    if (!file) return
    if (file.size > 200_000) return run({ unwrap: () => Promise.reject(new Error('Files up to 200 KB of text only')) })
    setText(await file.text())
  }

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
      <Card title="Teach something new" className="lg:col-span-1">
        <form onSubmit={submit} className="space-y-3">
          <Field label="Topic">{(fid) => <Select id={fid} value={category} onChange={(x) => setCategory(x.target.value)} options={['general', 'pricing', 'faq', 'policy', 'product', 'objection'].map((c) => ({ value: c, label: c[0].toUpperCase() + c.slice(1) }))} />}</Field>
          <Field label="What should they know?">{(fid) => <Textarea id={fid} rows={7} value={text} onChange={(x) => setText(x.target.value)} placeholder="Our weekend batch runs Sat–Sun, 10am–1pm. Fees are ₹12,000 for 3 months." />}</Field>
          <input ref={fileRef} type="file" accept=".txt,.md,.csv" className="sr-only" onChange={(x) => loadFile(x.target.files?.[0])} aria-label="Load text file" />
          <div className="flex gap-2">
            <Button type="button" variant="outline" onClick={() => fileRef.current?.click()}><Upload className="size-4" />From file</Button>
            <Button type="submit" loading={a.isLoading} disabled={!text.trim()}>Add</Button>
          </div>
        </form>
      </Card>
      <Card title="What they know" className="lg:col-span-2" pad={false}>
        <QueryState q={q} empty={(d) => d.length === 0 && <Empty title="Nothing taught yet">Add facts, FAQs and objection answers. They use these on every call.</Empty>}>
          {(items) => (
            <ul className="divide-y divide-border">
              {items.map((k) => (
                <li key={k.id} className="flex items-start justify-between gap-3 px-4 py-3">
                  <div className="min-w-0">
                    <Badge tone="brand">{k.category ?? 'general'}</Badge>
                    <p className="mt-1 whitespace-pre-wrap text-[13px] text-ink-2">{k.text}</p>
                  </div>
                  <button className="rounded p-1 text-muted-foreground hover:bg-accent" aria-label="Remove" onClick={() => run(remove({ id, kid: k.id }), 'Removed')}><Trash2 className="size-4" /></button>
                </li>
              ))}
            </ul>
          )}
        </QueryState>
      </Card>
    </div>
  )
}

// ---------------- Test ----------------
function TestTab({ e }: { e: Employee }) {
  const [chat, c] = useSandboxChatMutation()
  const [web, w] = useWebTestCallMutation()
  const [out, o] = useOutboundTestCallMutation()
  const run = useRun()
  const [history, setHistory] = useState<ChatTurn[]>(e.welcome_message ? [{ role: 'assistant', content: e.welcome_message }] : [])
  const [msg, setMsg] = useState('')
  const [phone, setPhone] = useState('')
  const [result, setResult] = useState<TestCallResult | null>(null)
  // The test-call endpoints return as soon as the call is queued; follow the call until it ends.
  const callId = String(result?.call_id ?? result?.id ?? '')
  const [poll, setPoll] = useState(0)
  const live = useCallQuery(callId, { skip: !callId, pollingInterval: poll })
  const status = live.data?.status ?? result?.status
  useEffect(() => { setPoll(callId && status !== 'completed' && status !== 'failed' ? 1500 : 0) }, [callId, status])
  const endRef = useRef<HTMLDivElement>(null)
  useEffect(() => { endRef.current?.scrollIntoView({ block: 'nearest' }) }, [history])

  const send = async (ev: FormEvent) => {
    ev.preventDefault()
    const text = msg.trim()
    if (!text) return
    const next: ChatTurn[] = [...history, { role: 'user', content: text }]
    setHistory(next)
    setMsg('')
    const r = await run(chat({ id: e.id, messages: next }))
    if (r) setHistory([...next, { role: 'assistant', content: r.reply }])
  }
  const phoneOk = /^\+?[0-9]{10,13}$/.test(phone.replace(/[\s-]/g, ''))

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <Card title="Chat with them" actions={<Button size="sm" variant="ghost" onClick={() => setHistory(e.welcome_message ? [{ role: 'assistant', content: e.welcome_message }] : [])}>Reset</Button>}>
        <div className="flex h-96 flex-col">
          <div className="flex-1 space-y-2 overflow-y-auto pr-1" aria-live="polite">
            {history.length === 0 && <p className="text-[13px] text-muted-foreground">Type as if you were the customer. Free — no credits used.</p>}
            {history.map((t, i) => <Bubble key={i} me={t.role === 'user'} text={t.content} />)}
            {c.isLoading && <Bubble me={false} text="…" />}
            <div ref={endRef} />
          </div>
          <form onSubmit={send} className="mt-3 flex gap-2">
            <Input aria-label="Your message" value={msg} onChange={(x) => setMsg(x.target.value)} placeholder="Hello, who is this?" />
            <Button type="submit" aria-label="Send" disabled={!msg.trim() || c.isLoading}><Send className="size-4" /></Button>
          </form>
        </div>
      </Card>
      <div className="space-y-5">
        <Card title="Test call">
          <div className="space-y-4">
            <div>
              <p className="mb-2 text-[13px] text-muted-foreground">Hear a full simulated call in the browser.</p>
              <Button variant="outline" loading={w.isLoading} onClick={async () => { const r = await run(web(e.id), 'Test call started'); if (r) setResult(r) }}><Globe className="size-4" />Start web test call</Button>
            </div>
            <form className="space-y-2" onSubmit={async (ev) => { ev.preventDefault(); if (!phoneOk) return; const r = await run(out({ id: e.id, to_number: phone.replace(/[\s-]/g, '') }), 'Calling your phone'); if (r) setResult(r) }}>
              <Field label="Or call my phone" hint="Uses credits at the normal per-minute rate.">{(id) => <Input id={id} type="tel" inputMode="tel" value={phone} onChange={(x) => setPhone(x.target.value)} placeholder="+91 98xxxxxxxx" />}</Field>
              <Button type="submit" disabled={!phoneOk} loading={o.isLoading}><Phone className="size-4" />Call me</Button>
            </form>
          </div>
        </Card>
        {result && (
          <Card title="Test call result" actions={result.call_id || result.id ? <Link className="text-[13px] text-brand hover:underline" to={`/conversations?call=${encodeURIComponent(String(result.call_id ?? result.id))}`}>Open in Conversations</Link> : undefined}>
            <div className="mb-2 flex gap-2"><StatusBadge value={status} />{!!live.data?.duration_s && <Badge>{duration(live.data.duration_s)}</Badge>}{live.data?.outcome && <StatusBadge value={live.data.outcome} />}</div>
            {result.message && <p className="text-[13px] text-ink-2">{result.message}</p>}
            {(live.data?.transcript ?? result.transcript) && <Transcript turns={live.data?.transcript ?? result.transcript ?? []} />}
          </Card>
        )}
      </div>
    </div>
  )
}

const Bubble = ({ me, text }: { me: boolean; text: string }) => (
  <div className={me ? 'flex justify-end' : 'flex'}>
    <div className={me ? 'max-w-[80%] rounded-2xl rounded-br-sm bg-brand px-3 py-2 text-[13px] text-white dark:text-[#0c0a12]' : 'max-w-[80%] rounded-2xl rounded-bl-sm bg-muted px-3 py-2 text-[13px] text-ink'}>{text}</div>
  </div>
)

// ---------------- Lead webhook ----------------
function WebhookTab({ id, isInstant }: { id: string; isInstant: boolean }) {
  const q = useLeadWebhookQuery(id)
  const toast = useToast()
  const [enable, en] = useEnableLeadWebhookMutation()
  const [rotate, ro] = useRotateLeadSecretMutation()
  const [test, te] = useTestLeadWebhookMutation()
  const run = useRun()
  const [secret, setSecret] = useState<string | null>(null)

  return (
    <Card title="Send leads straight to this employee">
      {!isInstant && <p className="mb-3 rounded-lg bg-warn-soft px-3 py-2 text-[13px] text-warn">This employee isn't an instant-leads caller. Leads sent here are queued and called within calling hours.</p>}
      <QueryState q={q}>
        {(w) => {
          const url = w.intake_url ?? (w.slug ? `${location.origin}/lead-intake/${w.slug}` : '')
          const shownSecret = secret ?? w.secret
          if (!w.enabled && !url) return <Empty title="Lead webhook is off" action={<Button loading={en.isLoading} onClick={async () => { const r = await run(enable(id), 'Webhook on'); if (r?.secret) setSecret(r.secret) }}>Turn on</Button>}>Get a URL your forms, ads or CRM can post new leads to.</Empty>
          return (
            <div className="space-y-4">
              <Field label="Intake URL">{(fid) => <div className="flex gap-2"><Input id={fid} readOnly value={url} className="font-mono text-[12.5px]" /><Copy text={url} /></div>}</Field>
              <Field label="Secret (send as X-Lead-Secret header)" hint={shownSecret ? 'Copy it now — it is shown once.' : `Hidden${w.secret_hint ? ` · ends in ${w.secret_hint}` : ''}. Rotate to get a new one.`}>
                {(fid) => <div className="flex gap-2"><Input id={fid} readOnly value={shownSecret ?? '••••••••••••••••'} className="font-mono text-[12.5px]" />{shownSecret && <Copy text={shownSecret} />}</div>}
              </Field>
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" loading={ro.isLoading} onClick={async () => { const r = await run(rotate(id), 'New secret created'); if (r?.secret) setSecret(r.secret) }}>Rotate secret</Button>
                <Button variant="outline" loading={te.isLoading} onClick={async () => { const r = await run(test({ id, name: 'Test lead', phone: '+919800000000' })); if (r) toast(r.ok ? 'Test lead queued — watch Instant leads' : r.error ?? 'Test lead rejected', r.ok ? 'ok' : 'bad') }}>Send a test lead</Button>
              </div>
              <pre className="overflow-x-auto rounded-lg bg-muted p-3 font-mono text-[12px] text-ink-2">{`curl -X POST '${url}' \\
  -H 'Content-Type: application/json' \\
  -H 'X-Lead-Secret: <your secret>' \\
  -d '{"name":"Ravi Kumar","phone":"+919800000000","course":"Weekend batch"}'`}</pre>
              <p className="text-[12.5px] text-muted-foreground">Returns 202 Accepted. Any extra fields are passed to the call as details.{w.last_received_at ? ` Last lead received ${dateTime(w.last_received_at)}.` : ''}</p>
            </div>
          )
        }}
      </QueryState>
    </Card>
  )
}

// ---------------- Deliveries ----------------
function DeliveriesTab({ id }: { id: string }) {
  const q = useDeliveriesQuery(id)
  const [add, a] = useAddDeliveryMutation()
  const [remove] = useDeleteDeliveryMutation()
  const [test] = useTestDeliveryMutation()
  const run = useRun()
  const [f, setF] = useState({ name: '', url: '', include_transcript: true })
  const urlOk = /^https?:\/\/\S+$/.test(f.url)

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
      <Card title="Add a delivery">
        <form className="space-y-3" onSubmit={async (ev) => { ev.preventDefault(); if (!urlOk) return; if (await run(add({ id, name: f.name || 'Webhook', url: f.url, include_transcript: f.include_transcript, events: ['call.completed'] }), 'Delivery added')) setF({ name: '', url: '', include_transcript: true }) }}>
          <p className="text-[13px] text-muted-foreground">After every call we POST the outcome and captured details to your URL.</p>
          <Field label="Name">{(fid) => <Input id={fid} value={f.name} onChange={(x) => setF({ ...f, name: x.target.value })} placeholder="CRM" />}</Field>
          <Field label="URL" error={f.url && !urlOk ? 'Must start with http:// or https://' : undefined}>{(fid) => <Input id={fid} type="url" required value={f.url} onChange={(x) => setF({ ...f, url: x.target.value })} placeholder="https://example.com/hooks/calls" />}</Field>
          <label className="flex items-center gap-2 text-[13px] text-ink-2"><input type="checkbox" checked={f.include_transcript} onChange={(x) => setF({ ...f, include_transcript: x.target.checked })} />Include transcript</label>
          <Button type="submit" disabled={!urlOk} loading={a.isLoading}>Add</Button>
        </form>
      </Card>
      <Card title="Deliveries" className="lg:col-span-2" pad={false}>
        <QueryState q={q} empty={(d) => d.length === 0 && <Empty title="No deliveries">Send call results to your CRM, sheet or app.</Empty>}>
          {(rows) => (
            <Table head={['Name', 'URL', 'Last result', '']}>
              {rows.map((d) => (
                <tr key={d.id}>
                  <Td className="font-medium text-ink">{d.name}</Td>
                  <Td className="max-w-56 truncate font-mono text-[12px]">{d.url}</Td>
                  <Td>{d.last_status_code ? <Badge tone={d.last_status_code < 300 ? 'ok' : 'bad'}>{d.last_status_code}</Badge> : <span className="text-faint">never sent</span>}</Td>
                  <Td className="text-right whitespace-nowrap">
                    <Button size="sm" variant="ghost" onClick={() => run(test({ id, did: d.id }), 'Test sent')}>Test</Button>
                    <Button size="sm" variant="ghost" aria-label={`Delete ${d.name}`} onClick={() => run(remove({ id, did: d.id }), 'Removed')}><Trash2 className="size-3.5" /></Button>
                  </Td>
                </tr>
              ))}
            </Table>
          )}
        </QueryState>
      </Card>
    </div>
  )
}

// ---------------- Versions ----------------
function VersionsTab({ id }: { id: string }) {
  const q = useVersionsQuery(id)
  const [restore, r] = useRestoreVersionMutation()
  const run = useRun()
  return (
    <Card title="Published versions" pad={false}>
      <QueryState q={q} empty={(d) => d.length === 0 && <Empty title="Nothing published yet">Each time you publish, we keep a copy you can go back to.</Empty>}>
        {(rows) => (
          <Table head={['Version', 'Published', 'Note', '']}>
            {rows.map((v) => (
              <tr key={String(v.id ?? v.version)}>
                <Td className="font-medium text-ink">v{v.version} {v.is_current && <Badge tone="ok">Live</Badge>}</Td>
                <Td>{dateTime(v.published_at ?? v.created_at)}</Td>
                <Td className="text-muted-foreground">{v.note || '—'}</Td>
                <Td className="text-right">{v.id && !v.is_current && <Button size="sm" variant="outline" loading={r.isLoading} onClick={() => run(restore({ id, versionId: String(v.id) }), `Restored v${v.version} as a draft`)}>Restore</Button>}</Td>
              </tr>
            ))}
          </Table>
        )}
      </QueryState>
    </Card>
  )
}
