import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Download, MessagesSquare, PhoneOutgoing, Search } from 'lucide-react'
import { Badge, Button, Card, Drawer, Empty, ErrorBox, Input, PageHeader, QueryState, Select, Spinner, StatusBadge, Table, Td, useRun, useToast } from '../components/ui'
import { useCallQuery, useCallsQuery, useEmployeesQuery, useRedialMutation } from '../lib/api'
import { downloadFile } from '../lib/auth'
import { OUTCOMES } from '../lib/domain'
import { dateTime, duration, errMsg, inr, titleCase } from '../lib/format'
import { callPartyName, type CallFilters, type TranscriptTurn } from '../lib/types'

export function Transcript({ turns }: { turns: TranscriptTurn[] }) {
  if (!turns.length) return <p className="text-[13px] text-muted-foreground">No transcript for this call.</p>
  return (
    <ol className="space-y-2" aria-label="Transcript">
      {turns.map((t, i) => {
        const who = (t.role ?? t.speaker ?? '').toLowerCase()
        const agent = /agent|assistant|bot|ai|employee/.test(who)
        return (
          <li key={i} className={agent ? 'flex' : 'flex justify-end'}>
            <div className={agent ? 'max-w-[85%] rounded-2xl rounded-bl-sm bg-brand-soft px-3 py-2 text-[13px] text-ink' : 'max-w-[85%] rounded-2xl rounded-br-sm bg-muted px-3 py-2 text-[13px] text-ink'}>
              <div className="mb-0.5 text-[11px] font-medium text-muted-foreground">{agent ? 'Employee' : 'Caller'}{typeof t.t === 'number' ? ` · ${duration(t.t)}` : ''}</div>
              {t.text ?? t.content}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

const DAY_OPTS = [{ value: '1', label: 'Today' }, { value: '7', label: 'Last 7 days' }, { value: '30', label: 'Last 30 days' }, { value: '', label: 'All time' }]

export default function Conversations() {
  const [params, setParams] = useSearchParams()
  const emps = useEmployeesQuery()
  const toast = useToast()
  const [q, setQ] = useState(params.get('q') ?? '')
  const filters: CallFilters = {
    q: params.get('q') || undefined, outcome: params.get('outcome') || undefined, employee_id: params.get('employee') || undefined,
    campaign_id: params.get('campaign') || undefined, direction: params.get('direction') || undefined, days: params.get('days') ? Number(params.get('days')) : undefined,
  }
  const calls = useCallsQuery(filters)
  const openId = params.get('call')
  const setParam = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }) }
  const exportCsv = () => {
    const p = new URLSearchParams(Object.entries(filters).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)]))
    downloadFile(`/v1/calls/export.csv?${p}`, 'conversations.csv').catch((e) => toast(errMsg(e), 'bad'))
  }

  return (
    <>
      <PageHeader title="Conversations" sub="Every call your employees made or answered." actions={<Button variant="outline" onClick={exportCsv}><Download className="size-4" />Export CSV</Button>} />
      <Card pad={false}>
        <div className="flex flex-wrap items-center gap-2 border-b border-border p-3">
          <form className="relative min-w-52 flex-1" onSubmit={(e) => { e.preventDefault(); setParam('q', q.trim()) }}>
            <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-faint" aria-hidden />
            <Input aria-label="Search by name or number" className="pl-8" placeholder="Search name or number" value={q} onChange={(e) => setQ(e.target.value)} />
          </form>
          <Select aria-label="Outcome" className="w-40" value={filters.outcome ?? ''} onChange={(e) => setParam('outcome', e.target.value)} options={[{ value: '', label: 'All outcomes' }, ...OUTCOMES.map((o) => ({ value: o, label: titleCase(o) }))]} />
          <Select aria-label="Employee" className="w-44" value={filters.employee_id ?? ''} onChange={(e) => setParam('employee', e.target.value)} options={[{ value: '', label: 'All employees' }, ...(emps.data ?? []).map((e) => ({ value: e.id, label: e.name }))]} />
          <Select aria-label="Direction" className="w-36" value={filters.direction ?? ''} onChange={(e) => setParam('direction', e.target.value)} options={[{ value: '', label: 'All directions' }, { value: 'outbound', label: 'Outgoing' }, { value: 'inbound', label: 'Incoming' }]} />
          <Select aria-label="Date range" className="w-36" value={params.get('days') ?? ''} onChange={(e) => setParam('days', e.target.value)} options={DAY_OPTS} />
        </div>
        <QueryState q={calls} empty={(d) => d.length === 0 && <Empty icon={<MessagesSquare className="size-5" />} title="No conversations match">Try a wider date range or clear filters.</Empty>}>
          {(rows) => (
            <Table head={['Contact', 'Employee', 'Outcome', 'Duration', 'Cost', 'When']}>
              {rows.map((c) => (
                <tr key={c.id} className="cursor-pointer hover:bg-accent/40" onClick={() => setParam('call', c.id)}>
                  <Td>
                    <button className="text-left" onClick={(e) => { e.stopPropagation(); setParam('call', c.id) }}>
                      <div className="font-medium text-ink">{callPartyName(c) || (c.direction === 'inbound' ? c.from_number : c.to_number) || 'Web test'}</div>
                      <div className="text-[12px] text-muted-foreground">{c.direction === 'inbound' ? 'Incoming' : 'Outgoing'}{c.is_web_call ? ' · web test' : ''}</div>
                    </button>
                  </Td>
                  <Td>{c.employee_name ?? '—'}</Td>
                  <Td><StatusBadge value={c.outcome || c.status} /></Td>
                  <Td className="tabular-nums">{duration(c.duration_s)}</Td>
                  <Td className="tabular-nums">{inr(c.cost_inr ?? c.spend_inr, 2)}</Td>
                  <Td className="whitespace-nowrap text-muted-foreground">{dateTime(c.started_at ?? c.created_at)}</Td>
                </tr>
              ))}
            </Table>
          )}
        </QueryState>
      </Card>
      {openId && <CallDrawer id={openId} onClose={() => setParam('call', '')} />}
    </>
  )
}

export function CallDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useCallQuery(id)
  const [redial, r] = useRedialMutation()
  const run = useRun()
  const c = q.data
  const captured = { ...(c?.captured ?? {}) }
  return (
    <Drawer onClose={onClose} title={c ? (callPartyName(c) || (c.direction === 'inbound' ? c.from_number : c.to_number) || 'Call') : 'Call'}>
      {q.isLoading ? <Spinner /> : q.error || !c ? <ErrorBox error={q.error ?? { message: 'Call not found' }} onRetry={q.refetch} /> : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge value={c.outcome || c.status} />
            {c.sentiment && <Badge>{titleCase(c.sentiment)}</Badge>}
            <span className="text-[13px] text-muted-foreground">{c.employee_name} · {dateTime(c.started_at ?? c.created_at)} · {duration(c.duration_s)} · {inr(c.cost_inr ?? c.spend_inr, 2)}</span>
          </div>
          {c.direction !== 'inbound' && !c.is_web_call && (
            <Button variant="outline" loading={r.isLoading} onClick={() => run(redial(c.id), 'Redial queued')}><PhoneOutgoing className="size-4" />Redial</Button>
          )}
          {c.recording_url ? <audio controls className="w-full" src={c.recording_url} aria-label="Call recording" /> : <p className="text-[12.5px] text-faint">No recording for this call.</p>}
          {c.summary && <section><h3 className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-muted-foreground">Summary</h3><p className="text-[13px] text-ink-2">{c.summary}</p></section>}
          {Object.keys(captured).length > 0 && (
            <section>
              <h3 className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-muted-foreground">What they told us</h3>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[13px]">
                {Object.entries(captured).map(([k, v]) => <div key={k} className="contents"><dt className="text-muted-foreground">{titleCase(k)}</dt><dd className="text-ink">{v == null || v === '' ? '—' : String(v)}</dd></div>)}
              </dl>
            </section>
          )}
          {c.error && <p className="rounded-lg bg-coral-soft px-3 py-2 text-[13px] text-coral">{c.error}</p>}
          <section><h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-muted-foreground">Transcript</h3><Transcript turns={c.transcript ?? []} /></section>
        </>
      )}
    </Drawer>
  )
}
