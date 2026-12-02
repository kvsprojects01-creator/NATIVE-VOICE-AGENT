import { Link } from 'react-router-dom'
import { Megaphone, PhoneIncoming, Sparkles, Users, Zap } from 'lucide-react'
import { Badge, Button, Empty, PageHeader, QueryState, StatusBadge } from '../components/ui'
import { useEmployeesQuery } from '../lib/api'
import { CHANNELS, TIERS } from '../lib/domain'
import { ago, num } from '../lib/format'
import { employeeChannel, type Channel } from '../lib/types'

export const channelIcon: Record<Channel, JSX.Element> = { bulk: <Megaphone className="size-4" />, instant: <Zap className="size-4" />, inbound: <PhoneIncoming className="size-4" /> }

export default function Employees() {
  const q = useEmployeesQuery()
  return (
    <>
      <PageHeader title="Employees" sub="Your AI callers. Each one has a job, a voice and a script." actions={<Link to="/employees/new"><Button><Sparkles className="size-4" />Hire an employee</Button></Link>} />
      <QueryState q={q} empty={(d) => d.length === 0 && (
        <div className="rounded-xl border border-dashed border-line-strong bg-card">
          <Empty icon={<Users className="size-5" />} title="No employees yet" action={<Link to="/employees/new"><Button>Hire an employee</Button></Link>}>Hire one for campaigns, instant leads or incoming calls.</Empty>
        </div>
      )}>
        {(emps) => (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {emps.map((e) => {
              const ch = employeeChannel(e)
              return (
                <Link key={e.id} to={`/employees/${encodeURIComponent(e.id)}`} className="group rounded-xl border border-border bg-card p-4 transition-shadow hover:shadow-md">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-3">
                      <div className="grid size-10 place-items-center rounded-full bg-brand-soft font-semibold text-brand" aria-hidden>{e.name.slice(0, 1).toUpperCase()}</div>
                      <div className="min-w-0">
                        <div className="truncate font-semibold text-ink group-hover:text-brand">{e.name}</div>
                        <div className="truncate text-[12.5px] text-muted-foreground">{e.role || 'No role set'}</div>
                      </div>
                    </div>
                    <StatusBadge value={e.status} />
                  </div>
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    <Badge tone="brand"><span className="mr-1 [&_svg]:size-3">{channelIcon[ch]}</span>{CHANNELS[ch].label}</Badge>
                    {e.language && <Badge>{e.language}</Badge>}
                    {e.tier && <Badge tone={e.tier === 'premium' ? 'warn' : 'muted'}>{TIERS[e.tier]?.label ?? e.tier}</Badge>}
                    {e.has_unpublished_changes && <Badge tone="warn">Unpublished changes</Badge>}
                  </div>
                  <div className="mt-3 flex justify-between text-[12px] text-muted-foreground">
                    <span>{num(e.calls_today ?? 0)} calls today</span>
                    <span>{e.last_active ? `active ${ago(e.last_active)}` : e.number || 'no number'}</span>
                  </div>
                </Link>
              )
            })}
          </div>
        )}
      </QueryState>
    </>
  )
}
