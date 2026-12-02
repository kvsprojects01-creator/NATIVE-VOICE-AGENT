import { Link, useNavigate, useParams } from 'react-router-dom'
import { Plug, Zap } from 'lucide-react'
import { Button, Card, Empty, PageHeader, QueryState, Stat, StatusBadge, Table, Tabs, Td } from '../components/ui'
import { useEmployeesQuery, useLeadsQuery } from '../lib/api'
import { ago, duration, num } from '../lib/format'
import { employeeChannel } from '../lib/types'

export default function Instant() {
  const { tab } = useParams()
  const nav = useNavigate()
  const current = tab === 'sources' ? 'sources' : 'queue'
  const leads = useLeadsQuery({ source: 'instant' }, { pollingInterval: 15000 })
  const emps = useEmployeesQuery()
  const instantEmps = (emps.data ?? []).filter((e) => employeeChannel(e) === 'instant')
  const rows = leads.data ?? []
  const speeds = rows.map((l) => l.time_to_call_s).filter((x): x is number => typeof x === 'number').sort((a, b) => a - b)
  const median = speeds.length ? speeds[Math.floor(speeds.length / 2)] : null
  const waiting = rows.filter((l) => !l.last_call_id && l.status === 'new').length

  return (
    <>
      <PageHeader title="Instant leads" sub="New leads from your forms and ads, called within seconds." actions={<Link to="/employees/new?channel=instant"><Button><Zap className="size-4" />Hire an instant caller</Button></Link>} />
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3">
        <Stat label="Leads received" value={num(rows.length)} />
        <Stat label="Waiting for a call" value={num(waiting)} tone={waiting ? 'warn' : undefined} />
        <Stat label="Median time to call" value={duration(median)} tone="brand" />
      </div>
      <Tabs tabs={[{ key: 'queue', label: 'Queue' }, { key: 'sources', label: 'Sources' }]} value={current} onChange={(k) => nav(`/instant/${k}`)} />
      {current === 'queue' ? (
        <Card pad={false}>
          <QueryState q={leads} empty={(d) => d.length === 0 && <Empty icon={<Zap className="size-5" />} title="No instant leads yet" action={<Button variant="outline" onClick={() => nav('/instant/sources')}>Connect a source</Button>}>Post leads to an employee's intake URL and they're called right away.</Empty>}>
            {(r) => (
              <Table head={['Lead', 'Status', 'Outcome', 'Employee', 'Time to call', 'Received']}>
                {r.map((l) => (
                  <tr key={l.id}>
                    <Td><Link to={`/leads?lead=${encodeURIComponent(l.id)}`} className="font-medium text-ink hover:text-brand">{l.name || l.phone}</Link>{l.name && <div className="font-mono text-[12px] text-muted-foreground">{l.phone}</div>}</Td>
                    <Td><StatusBadge value={l.status} /></Td>
                    <Td><StatusBadge value={l.outcome} /></Td>
                    <Td>{l.employee_name ?? '—'}</Td>
                    <Td className="tabular-nums">{duration(l.time_to_call_s)}</Td>
                    <Td className="text-muted-foreground">{ago(l.created_at)}</Td>
                  </tr>
                ))}
              </Table>
            )}
          </QueryState>
        </Card>
      ) : (
        <Card title="Where leads come from" pad={false}>
          <QueryState q={emps} empty={() => instantEmps.length === 0 && <Empty icon={<Plug className="size-5" />} title="No instant callers" action={<Link to="/employees/new?channel=instant"><Button>Hire one</Button></Link>}>Each instant employee gets its own intake URL.</Empty>}>
            {() => (
              <ul className="divide-y divide-border">
                {instantEmps.map((e) => (
                  <li key={e.id} className="flex items-center justify-between gap-3 px-4 py-3">
                    <div><div className="font-medium text-ink">{e.name}</div><div className="text-[12.5px] text-muted-foreground">Webhook · forms · ads · CRM</div></div>
                    <Link to={`/employees/${encodeURIComponent(e.id)}/instant`}><Button size="sm" variant="outline">Set up intake URL</Button></Link>
                  </li>
                ))}
              </ul>
            )}
          </QueryState>
        </Card>
      )}
    </>
  )
}
