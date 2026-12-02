import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, Ban, Download, Pause, Phone, Play, RotateCcw, Rocket, Square } from 'lucide-react'
import { Button, Card, cx, Empty, ErrorBox, Modal, PageHeader, QueryState, Spinner, Stat, StatusBadge, Table, Td, useRun, useToast } from '../components/ui'
import { useBulkContactActionMutation, useCampaignActionMutation, useCampaignContactsQuery, useCampaignQuery, useContactActionMutation } from '../lib/api'
import { downloadFile } from '../lib/auth'
import { BUCKETS } from '../lib/domain'
import { dateTime, errMsg, inr, num, pct, titleCase } from '../lib/format'
import type { Contact } from '../lib/types'
import { CallDrawer } from './Conversations'
import { Progress } from './Campaigns'

const bucketOf = (c: Contact) => {
  const o = (c.last_outcome ?? c.outcome ?? '').toLowerCase()
  return c.bucket ?? BUCKETS.find((b) => (b.match as readonly string[]).includes(o))?.key ?? (['pending', 'queued', 'retry', 'calling'].includes(c.status ?? '') ? 'waiting' : 'other')
}

export default function CampaignDetail() {
  const { id = '' } = useParams()
  const q = useCampaignQuery(id, { pollingInterval: 10000 })
  const contactsQ = useCampaignContactsQuery({ id }, { pollingInterval: 10000 })
  const [action, a] = useCampaignActionMutation()
  const [contactAction] = useContactActionMutation()
  const [bulk, b] = useBulkContactActionMutation()
  const run = useRun()
  const toast = useToast()
  const [bucket, setBucket] = useState<string>('all')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [confirm, setConfirm] = useState<'cancel' | null>(null)
  const [callId, setCallId] = useState<string | null>(null)

  const contacts = contactsQ.data ?? []
  const counts = useMemo(() => {
    const m: Record<string, number> = {}
    contacts.forEach((c) => { const k = bucketOf(c); m[k] = (m[k] ?? 0) + 1 })
    return m
  }, [contacts])
  const visible = bucket === 'all' ? contacts : contacts.filter((c) => bucketOf(c) === bucket)

  if (q.isLoading) return <Spinner />
  if (q.error || !q.data) return <ErrorBox error={q.error ?? { message: 'Campaign not found' }} onRetry={q.refetch} />
  const c = q.data
  const status = (c.status ?? '').toLowerCase()
  const total = c.contacts_total ?? contacts.length
  const done = contacts.filter((x) => ['completed', 'exhausted', 'failed', 'cancelled'].includes((x.status ?? '').toLowerCase())).length
  const progress = c.progress_pct ?? (total ? (done / total) * 100 : 0)
  const allVisibleSelected = visible.length > 0 && visible.every((x) => selected.has(x.id))
  const doBulk = async (act: 'call-now' | 'retry' | 'cancel') => {
    if (await run(bulk({ id, action: act, contact_ids: [...selected] }), `${titleCase(act)}: ${selected.size} contacts`)) setSelected(new Set())
  }

  return (
    <>
      <Link to="/campaigns" className="mb-2 inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-ink"><ArrowLeft className="size-3.5" />All campaigns</Link>
      <PageHeader
        title={c.name}
        sub={<span className="flex flex-wrap items-center gap-1.5"><StatusBadge value={c.display_status ?? c.status} /><span>{c.employee_name ?? 'Employee'} · calls {c.calling_window ?? 'any time'}{c.calling_days?.length ? ` · ${c.calling_days.join(', ')}` : ''}</span>{c.paused_reason && <span className="text-warn">· {titleCase(c.paused_reason)}</span>}</span>}
        actions={<>
          {status === 'draft' && <Button loading={a.isLoading} onClick={() => run(action({ id, action: 'launch' }), 'Launched')}><Rocket className="size-4" />Launch</Button>}
          {status === 'running' && <Button variant="outline" loading={a.isLoading} onClick={() => run(action({ id, action: 'pause' }), 'Paused')}><Pause className="size-4" />Pause</Button>}
          {status === 'paused' && <Button loading={a.isLoading} onClick={() => run(action({ id, action: 'resume' }), 'Resumed')}><Play className="size-4" />Resume</Button>}
          {['completed'].includes(status) && <Button variant="outline" loading={a.isLoading} onClick={() => run(action({ id, action: 'retry-exhausted' }), 'Re-dialling people who never connected')}><RotateCcw className="size-4" />Retry unreached</Button>}
          {['running', 'paused', 'scheduled', 'draft'].includes(status) && <Button variant="outline" onClick={() => setConfirm('cancel')}><Square className="size-4" />Stop</Button>}
          <Button variant="outline" onClick={() => downloadFile(`/v1/campaigns/${encodeURIComponent(id)}/contacts.csv`, `${c.name.replace(/\W+/g, '-')}-contacts.csv`).catch((e) => toast(errMsg(e), 'bad'))}><Download className="size-4" />Export CSV</Button>
          <Link to={`/campaigns/new?duplicate=${encodeURIComponent(id)}`}><Button variant="ghost">Run again</Button></Link>
        </>}
      />

      <Card className="mb-5">
        <div className="mb-2 flex justify-between text-[13px]"><span className="font-medium text-ink">{num(done)} of {num(total)} contacts called</span>{(c.dialing_now ?? c.calling_now ?? 0) > 0 && <span className="flex items-center gap-1.5 text-ok"><span className="size-2 rounded-full bg-ok pulse-dot" aria-hidden />{num(c.dialing_now ?? c.calling_now)} on calls now</span>}</div>
        <Progress value={progress} label="Campaign progress" />
      </Card>

      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Connect rate" value={pct(c.connect_rate_pct ?? c.connect_pct)} />
        <Stat label="Qualified" value={num(c.qualified_people ?? counts.interested ?? 0)} tone="ok" />
        <Stat label="Spent" value={inr(c.spend_inr ?? c.total_cost_inr ?? 0, 2)} />
        <Stat label="Launched" value={<span className="text-base">{dateTime(c.launched_at)}</span>} />
      </div>

      <div className="mb-3 flex flex-wrap gap-2" role="tablist" aria-label="Outcome buckets">
        {[{ key: 'all', label: 'All' }, { key: 'waiting', label: 'Waiting' }, ...BUCKETS].map((bk) => (
          <button key={bk.key} role="tab" aria-selected={bucket === bk.key} onClick={() => { setBucket(bk.key); setSelected(new Set()) }}
            className={cx('rounded-xl border px-3 py-2 text-left', bucket === bk.key ? 'border-brand bg-brand-soft' : 'border-border bg-card hover:bg-accent/50')}>
            <div className="text-[12px] text-muted-foreground">{bk.label}</div>
            <div className="text-lg font-semibold tabular-nums text-ink">{num(bk.key === 'all' ? contacts.length : counts[bk.key] ?? 0)}</div>
          </button>
        ))}
      </div>

      <Card pad={false} title="Contacts" actions={selected.size > 0 && (
        <>
          <span className="text-[12.5px] text-muted-foreground">{selected.size} selected</span>
          <Button size="sm" variant="outline" loading={b.isLoading} onClick={() => doBulk('call-now')}><Phone className="size-3.5" />Call now</Button>
          <Button size="sm" variant="outline" loading={b.isLoading} onClick={() => doBulk('retry')}><RotateCcw className="size-3.5" />Retry</Button>
          <Button size="sm" variant="outline" loading={b.isLoading} onClick={() => doBulk('cancel')}><Ban className="size-3.5" />Cancel</Button>
        </>
      )}>
        <QueryState q={contactsQ} empty={() => visible.length === 0 && <Empty title="Nobody is in this group right now." />}>
          {() => (
            <Table head={[<input type="checkbox" aria-label="Select all" checked={allVisibleSelected} onChange={(e) => setSelected(e.target.checked ? new Set(visible.map((x) => x.id)) : new Set())} />, 'Contact', 'Status', 'Outcome', 'Tries', 'Next try', '']}>
              {visible.slice(0, 500).map((x) => (
                <tr key={x.id} className={selected.has(x.id) ? 'bg-brand-soft/50' : undefined}>
                  <Td><input type="checkbox" aria-label={`Select ${x.name || x.phone}`} checked={selected.has(x.id)} onChange={(e) => { const s = new Set(selected); if (e.target.checked) s.add(x.id); else s.delete(x.id); setSelected(s) }} /></Td>
                  <Td><div className="font-medium text-ink">{x.name || '—'}</div><div className="font-mono text-[12px] text-muted-foreground">{x.phone}</div></Td>
                  <Td><StatusBadge value={x.status} /></Td>
                  <Td>{x.last_call_id ? <button className="hover:underline" onClick={() => setCallId(x.last_call_id!)}><StatusBadge value={x.last_outcome ?? x.outcome ?? 'view call'} /></button> : <StatusBadge value={x.last_outcome ?? x.outcome} />}</Td>
                  <Td className="tabular-nums">{num(x.attempts ?? 0)}</Td>
                  <Td className="whitespace-nowrap text-muted-foreground">{dateTime(x.next_attempt_at)}</Td>
                  <Td className="whitespace-nowrap text-right">
                    <Button size="sm" variant="ghost" aria-label={`Call ${x.phone} now`} title="Call now" onClick={() => run(contactAction({ id, cid: x.id, action: 'call-now' }), 'Calling now')}><Phone className="size-3.5" /></Button>
                    <Button size="sm" variant="ghost" aria-label={`Retry ${x.phone}`} title="Retry" onClick={() => run(contactAction({ id, cid: x.id, action: 'retry' }), 'Retry queued')}><RotateCcw className="size-3.5" /></Button>
                    <Button size="sm" variant="ghost" aria-label={`Cancel ${x.phone}`} title="Don't call" onClick={() => run(contactAction({ id, cid: x.id, action: 'cancel' }), "They won't be dialed again")}><Ban className="size-3.5" /></Button>
                  </Td>
                </tr>
              ))}
            </Table>
          )}
        </QueryState>
        {visible.length > 500 && <p className="px-4 py-2 text-[12px] text-muted-foreground">Showing the first 500. Export CSV for the full list.</p>}
      </Card>

      {confirm === 'cancel' && (
        <Modal title="Stop this campaign?" onClose={() => setConfirm(null)} footer={<>
          <Button variant="outline" onClick={() => setConfirm(null)}>Keep running</Button>
          <Button variant="danger" loading={a.isLoading} onClick={async () => { await run(action({ id, action: 'cancel' }), 'Campaign stopped'); setConfirm(null) }}>Stop campaign</Button>
        </>}>
          <p className="text-[13px] text-ink-2">Calls in progress finish. Nobody else on the list is called. This can't be undone, but you can run the campaign again later.</p>
        </Modal>
      )}
      {callId && <CallDrawer id={callId} onClose={() => setCallId(null)} />}
    </>
  )
}
