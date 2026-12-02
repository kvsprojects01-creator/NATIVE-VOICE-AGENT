import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Check, Flame, Search, Target, Trash2 } from 'lucide-react'
import { Badge, Button, Card, Drawer, Empty, Field, Input, PageHeader, QueryState, Select, Stat, StatusBadge, Table, Tabs, Td, Textarea, useRun } from '../components/ui'
import { useAddNoteMutation, useDeleteNoteMutation, useEmployeesQuery, useLeadSummaryQuery, useLeadsQuery, useMarkCalledMutation, useNotesQuery, useUpdateLeadMutation } from '../lib/api'
import { ago, dateTime, num, titleCase } from '../lib/format'
import type { Lead } from '../lib/types'
import { CallDrawer } from './Conversations'

const STATUSES = ['new', 'contacted', 'qualified', 'won', 'lost']
const PRIORITIES = ['hot', 'normal', 'low']

export default function Leads() {
  const [params, setParams] = useSearchParams()
  const emps = useEmployeesQuery()
  const summary = useLeadSummaryQuery()
  const [q, setQ] = useState(params.get('q') ?? '')
  const view = params.get('view') === 'priority' ? 'priority' : 'all'
  const filters = {
    view: view === 'priority' ? 'priority' : undefined, q: params.get('q') || undefined, status: params.get('status') || undefined,
    employee_id: params.get('employee') || undefined, campaign_id: params.get('campaign') || undefined, source: params.get('source') || undefined,
  }
  const leads = useLeadsQuery(filters)
  const openId = params.get('lead')
  const setParam = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }) }
  const open = leads.data?.find((l) => l.id === openId)
  const s = summary.data

  return (
    <>
      <PageHeader title="Leads" sub="Everyone your employees spoke to, with what they told you." />
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="All leads" value={num(s?.total ?? 0)} />
        <Stat label="Hot" value={num(s?.hot ?? 0)} tone="warn" />
        <Stat label="Qualified" value={num(s?.qualified ?? s?.by_status?.qualified ?? 0)} tone="ok" />
        <Stat label="Callbacks due" value={num(s?.callbacks ?? 0)} tone="brand" />
      </div>
      <Tabs tabs={[{ key: 'all', label: 'All leads' }, { key: 'priority', label: 'Priority' }]} value={view} onChange={(k) => setParam('view', k === 'priority' ? 'priority' : '')} />
      <Card pad={false}>
        <div className="flex flex-wrap items-center gap-2 border-b border-border p-3">
          <form className="relative min-w-52 flex-1" onSubmit={(e) => { e.preventDefault(); setParam('q', q.trim()) }}>
            <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-faint" aria-hidden />
            <Input aria-label="Search leads" className="pl-8" placeholder="Search name or number" value={q} onChange={(e) => setQ(e.target.value)} />
          </form>
          <Select aria-label="Status" className="w-36" value={filters.status ?? ''} onChange={(e) => setParam('status', e.target.value)} options={[{ value: '', label: 'Any status' }, ...STATUSES.map((x) => ({ value: x, label: titleCase(x) }))]} />
          <Select aria-label="Source" className="w-36" value={filters.source ?? ''} onChange={(e) => setParam('source', e.target.value)} options={[{ value: '', label: 'Any source' }, ...['bulk', 'instant', 'inbound', 'manual'].map((x) => ({ value: x, label: titleCase(x) }))]} />
          <Select aria-label="Employee" className="w-44" value={filters.employee_id ?? ''} onChange={(e) => setParam('employee', e.target.value)} options={[{ value: '', label: 'All employees' }, ...(emps.data ?? []).map((e) => ({ value: e.id, label: e.name }))]} />
        </div>
        <QueryState q={leads} empty={(d) => d.length === 0 && <Empty icon={<Target className="size-5" />} title={view === 'priority' ? 'No priority leads' : 'No leads yet'}>Leads appear after your employees finish calls.</Empty>}>
          {(rows) => (
            <Table head={['Lead', 'Status', 'Outcome', 'Captured', 'Employee', 'When']}>
              {rows.map((l) => (
                <tr key={l.id} className="cursor-pointer hover:bg-accent/40" onClick={() => setParam('lead', l.id)}>
                  <Td>
                    <button className="flex items-center gap-1.5 text-left font-medium text-ink" onClick={(e) => { e.stopPropagation(); setParam('lead', l.id) }}>
                      {l.priority === 'hot' && <Flame className="size-3.5 text-coral" aria-label="Hot" />}{l.name || l.phone}
                    </button>
                    {l.name && <div className="font-mono text-[12px] text-muted-foreground">{l.phone}</div>}
                  </Td>
                  <Td><StatusBadge value={l.status} /></Td>
                  <Td><StatusBadge value={l.outcome} /></Td>
                  <Td className="max-w-64 truncate text-muted-foreground">{Object.entries(l.captured ?? {}).filter(([, v]) => v != null && v !== '').map(([k, v]) => `${titleCase(k)}: ${String(v)}`).join(' · ') || '—'}</Td>
                  <Td>{l.employee_name ?? '—'}</Td>
                  <Td className="whitespace-nowrap text-muted-foreground">{ago(l.created_at)}</Td>
                </tr>
              ))}
            </Table>
          )}
        </QueryState>
      </Card>
      {openId && open && <LeadDrawer lead={open} onClose={() => setParam('lead', '')} />}
    </>
  )
}

function LeadDrawer({ lead, onClose }: { lead: Lead; onClose: () => void }) {
  const [update, u] = useUpdateLeadMutation()
  const [markCalled, m] = useMarkCalledMutation()
  const notes = useNotesQuery(lead.id)
  const [addNote, a] = useAddNoteMutation()
  const [deleteNote] = useDeleteNoteMutation()
  const run = useRun()
  const [text, setText] = useState('')
  const [callOpen, setCallOpen] = useState(false)
  const fields = { ...(lead.fields ?? {}), ...(lead.captured ?? {}) }

  return (
    <Drawer onClose={onClose} title={<span className="flex items-center gap-2">{lead.name || lead.phone}{lead.priority === 'hot' && <Badge tone="bad">Hot</Badge>}</span>}>
      <div className="text-[13px] text-muted-foreground"><a className="font-mono text-ink hover:underline" href={`tel:${lead.phone}`}>{lead.phone}</a> · {titleCase(lead.source)} · {lead.employee_name ?? 'no employee'} · {dateTime(lead.created_at)}</div>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Status">{(id) => <Select id={id} disabled={u.isLoading} value={lead.status ?? 'new'} onChange={(e) => run(update({ id: lead.id, status: e.target.value }), 'Status updated')} options={STATUSES.map((x) => ({ value: x, label: titleCase(x) }))} />}</Field>
        <Field label="Priority">{(id) => <Select id={id} disabled={u.isLoading} value={lead.priority ?? 'normal'} onChange={(e) => run(update({ id: lead.id, priority: e.target.value }), 'Priority updated')} options={PRIORITIES.map((x) => ({ value: x, label: titleCase(x) }))} />}</Field>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" loading={m.isLoading} onClick={() => run(markCalled(lead.id), 'Marked as called')}><Check className="size-4" />I called them</Button>
        {(lead.is_called || lead.marked_called_at) && <span className="self-center text-[12.5px] text-ok">Marked called</span>}
        {lead.last_call_id && <Button variant="outline" onClick={() => setCallOpen(true)}>Open last call</Button>}
      </div>
      {lead.callback_at && <p className="rounded-lg bg-warn-soft px-3 py-2 text-[13px] text-warn">Asked for a call back {dateTime(lead.callback_at)}</p>}
      {lead.summary && <section><h3 className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-muted-foreground">Summary</h3><p className="text-[13px] text-ink-2">{lead.summary}</p></section>}
      {Object.keys(fields).length > 0 && (
        <section>
          <h3 className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-muted-foreground">Details</h3>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[13px]">
            {Object.entries(fields).map(([k, v]) => <div key={k} className="contents"><dt className="text-muted-foreground">{titleCase(k)}</dt><dd className="text-ink">{v == null || v === '' ? '—' : String(v)}</dd></div>)}
          </dl>
        </section>
      )}
      <section>
        <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-muted-foreground">Notes</h3>
        <form className="mb-3 space-y-2" onSubmit={async (e) => { e.preventDefault(); if (!text.trim()) return; if (await run(addNote({ lead_id: lead.id, text: text.trim() }))) setText('') }}>
          <Textarea aria-label="New note" rows={2} value={text} onChange={(e) => setText(e.target.value)} placeholder="Add a note for your team" />
          <Button size="sm" type="submit" disabled={!text.trim()} loading={a.isLoading}>Add note</Button>
        </form>
        <QueryState q={notes} empty={(d) => d.length === 0 && <p className="text-[13px] text-faint">No notes yet.</p>}>
          {(rows) => (
            <ul className="space-y-2">
              {rows.map((n) => (
                <li key={n.id} className="flex items-start justify-between gap-2 rounded-lg bg-muted px-3 py-2 text-[13px]">
                  <div><p className="whitespace-pre-wrap text-ink">{n.text}</p><p className="text-[11.5px] text-faint">{dateTime(n.created_at)}</p></div>
                  <button className="rounded p-1 text-muted-foreground hover:bg-accent" aria-label="Delete note" onClick={() => run(deleteNote(n.id))}><Trash2 className="size-3.5" /></button>
                </li>
              ))}
            </ul>
          )}
        </QueryState>
      </section>
      {callOpen && lead.last_call_id && <CallDrawer id={lead.last_call_id} onClose={() => setCallOpen(false)} />}
    </Drawer>
  )
}
