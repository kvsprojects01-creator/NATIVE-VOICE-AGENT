import { Link, useNavigate, useParams } from 'react-router-dom'
import { Check, PhoneIncoming, PhoneMissed } from 'lucide-react'
import { Button, Card, Empty, PageHeader, QueryState, Stat, StatusBadge, Table, Tabs, Td, useRun } from '../components/ui'
import { useCallSummaryQuery, useInboundMessagesQuery, useMarkMessageDoneMutation, useMissedCallsQuery } from '../lib/api'
import { ago, dateTime, duration, num } from '../lib/format'

export default function Inbound() {
  const { tab } = useParams()
  const nav = useNavigate()
  const current = tab === 'missed' ? 'missed' : 'messages'
  const summary = useCallSummaryQuery({ direction: 'inbound', days: 1 })
  const messages = useInboundMessagesQuery('open')
  const missed = useMissedCallsQuery()
  const [done, d] = useMarkMessageDoneMutation()
  const run = useRun()
  const s = summary.data

  return (
    <>
      <PageHeader title="Incoming calls" sub="Calls your employees answered, and messages they took for you." actions={<Link to="/employees/new?channel=inbound"><Button><PhoneIncoming className="size-4" />Hire a receptionist</Button></Link>} />
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3">
        <Stat label="Answered today" value={num(s?.answered_today ?? s?.calls ?? 0)} tone="ok" />
        <Stat label="Missed today" value={num(s?.missed_today ?? 0)} tone={(s?.missed_today ?? 0) > 0 ? 'warn' : undefined} />
        <Stat label="Open messages" value={num(messages.data?.length ?? 0)} tone="brand" />
      </div>
      <Tabs tabs={[{ key: 'messages', label: 'Messages' }, { key: 'missed', label: 'Missed calls' }]} value={current} onChange={(k) => nav(`/inbound/${k}`)} />
      {current === 'messages' ? (
        <Card pad={false}>
          <QueryState q={messages} empty={(x) => x.length === 0 && <Empty icon={<Check className="size-5" />} title="All caught up">When a caller leaves a message or asks for a call back, it lands here.</Empty>}>
            {(rows) => (
              <ul className="divide-y divide-border">
                {rows.map((m) => (
                  <li key={m.id} className="flex items-start justify-between gap-3 px-4 py-3">
                    <div className="min-w-0">
                      <div className="font-medium text-ink">{m.caller_name || m.from_number}</div>
                      <p className="text-[13px] text-ink-2">{m.message || m.summary}</p>
                      <div className="text-[12px] text-faint">{m.employee_name} · {ago(m.created_at)}{m.call_id && <> · <Link className="text-brand hover:underline" to={`/conversations?call=${encodeURIComponent(m.call_id)}`}>call</Link></>}</div>
                    </div>
                    <Button size="sm" variant="outline" loading={d.isLoading} onClick={() => run(done({ id: m.id, done: true }), 'Marked done')}><Check className="size-3.5" />Done</Button>
                  </li>
                ))}
              </ul>
            )}
          </QueryState>
        </Card>
      ) : (
        <Card pad={false}>
          <QueryState q={missed} empty={(x) => x.length === 0 && <Empty icon={<PhoneMissed className="size-5" />} title="No missed calls" />}>
            {(rows) => (
              <Table head={['Caller', 'Employee', 'Status', 'Rang for', 'When']}>
                {rows.map((c) => (
                  <tr key={c.id}><Td className="font-mono">{c.from_number}</Td><Td>{c.employee_name ?? '—'}</Td><Td><StatusBadge value={c.status} /></Td><Td>{duration(c.duration_s)}</Td><Td className="text-muted-foreground">{dateTime(c.created_at)}</Td></tr>
                ))}
              </Table>
            )}
          </QueryState>
        </Card>
      )}
    </>
  )
}
