import { Link } from 'react-router-dom'
import { Copy as CopyIcon, Megaphone, Plus } from 'lucide-react'
import { Button, Card, Empty, PageHeader, QueryState, StatusBadge, Table, Td } from '../components/ui'
import { useCampaignsQuery } from '../lib/api'
import { dateTime, inr, num, pct } from '../lib/format'

export function Progress({ value, label }: { value: number; label?: string }) {
  const v = Math.max(0, Math.min(100, value || 0))
  return (
    <div className="flex items-center gap-2" role="progressbar" aria-valuenow={Math.round(v)} aria-valuemin={0} aria-valuemax={100} aria-label={label ?? 'Progress'}>
      <div className="h-1.5 w-full min-w-16 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-brand transition-[width] duration-500" style={{ width: `${v}%` }} /></div>
      <span className="w-9 text-right text-[12px] tabular-nums text-muted-foreground">{Math.round(v)}%</span>
    </div>
  )
}

export default function Campaigns() {
  const q = useCampaignsQuery()
  return (
    <>
      <PageHeader title="Campaigns" sub="Call a list of contacts with one of your employees." actions={<Link to="/campaigns/new"><Button><Plus className="size-4" />New campaign</Button></Link>} />
      <Card pad={false}>
        <QueryState q={q} empty={(d) => d.length === 0 && <Empty icon={<Megaphone className="size-5" />} title="No campaigns yet" action={<Link to="/campaigns/new"><Button>Start a campaign</Button></Link>}>Upload a CSV, pick calling hours and launch.</Empty>}>
          {(rows) => (
            <Table head={['Campaign', 'Status', 'Progress', 'Contacts', 'Connect rate', 'Qualified', 'Spent', '']}>
              {rows.map((c) => (
                <tr key={c.id} className="hover:bg-accent/40">
                  <Td>
                    <Link to={`/campaigns/${encodeURIComponent(c.id)}`} className="font-medium text-ink hover:text-brand">{c.name}</Link>
                    <div className="text-[12px] text-muted-foreground">{c.employee_name ?? 'Employee'} · {dateTime(c.launched_at ?? c.created_at)}</div>
                  </Td>
                  <Td><StatusBadge value={c.display_status ?? c.status} /></Td>
                  <Td className="w-44"><Progress value={c.progress_pct ?? 0} label={`${c.name} progress`} /></Td>
                  <Td className="tabular-nums">{num(c.contacts_total ?? 0)}</Td>
                  <Td className="tabular-nums">{pct(c.connect_rate_pct ?? c.connect_pct)}</Td>
                  <Td className="tabular-nums">{num(c.qualified_people ?? 0)}</Td>
                  <Td className="tabular-nums">{inr(c.spend_inr ?? c.total_cost_inr ?? 0, 2)}</Td>
                  <Td><Link to={`/campaigns/new?duplicate=${encodeURIComponent(c.id)}`} className="inline-flex rounded p-1.5 text-muted-foreground hover:bg-accent" aria-label={`Duplicate ${c.name}`} title="Run again"><CopyIcon className="size-4" /></Link></Td>
                </tr>
              ))}
            </Table>
          )}
        </QueryState>
      </Card>
    </>
  )
}
