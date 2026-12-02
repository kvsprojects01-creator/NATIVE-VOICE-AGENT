import { Link } from 'react-router-dom'
import { Coins, Flame, Megaphone, Phone, Sparkles, Zap } from 'lucide-react'
import { Badge, Button, Card, Empty, PageHeader, QueryState, StatusBadge } from '../components/ui'
import { useCallSummaryQuery, useEmployeesQuery, useLeadsQuery, useLiveCallsQuery, useMeQuery } from '../lib/api'
import { ago, inr, num, pct, titleCase } from '../lib/format'
import { callPartyName, employeeChannel } from '../lib/types'
import { CHANNELS } from '../lib/domain'

export default function Home() {
  const me = useMeQuery()
  const today = useCallSummaryQuery({ days: 1 })
  const live = useLiveCallsQuery(undefined, { pollingInterval: 15000 })
  const leads = useLeadsQuery({ view: 'priority' })
  const team = useEmployeesQuery()
  const s = today.data
  const balance = me.data?.workspace.credits_balance ?? 0
  const name = me.data?.user.name?.split(' ')[0]
  const hot = (leads.data ?? []).filter((l) => !l.is_called && !l.called_at && l.status !== 'won' && l.status !== 'lost').length

  return (
    <>
      <PageHeader
        title={name ? `Hi ${name}` : 'Home'}
        sub="What your AI team did today."
        actions={<>
          <Link to="/campaigns/new"><Button variant="outline"><Megaphone className="size-4" />Start a campaign</Button></Link>
          <Link to="/employees/new"><Button><Sparkles className="size-4" />Hire an employee</Button></Link>
        </>}
      />

      {/* First read: the people worth calling back today; supporting metrics stay compact. */}
      <section aria-label="Today" className="flex flex-col gap-4 rounded-xl border border-border bg-card p-4 md:flex-row md:items-center">
        <div className="flex items-center gap-4 md:min-w-72">
          <div className="grid size-12 place-items-center rounded-full bg-ok-soft text-ok"><Flame className="size-6" aria-hidden /></div>
          <div>
            <div className="text-3xl font-semibold tabular-nums text-ink">{num(s?.qualified ?? 0)}</div>
            <div className="text-[13px] text-muted-foreground">qualified leads today · {num(hot)} to follow up</div>
          </div>
        </div>
        <dl className="grid flex-1 grid-cols-2 gap-x-6 gap-y-2 border-border text-[13px] sm:grid-cols-4 md:border-l md:pl-6">
          {[
            ['Calls', num(s?.calls ?? s?.total_calls ?? 0)], ['Picked up', pct(s?.connect_rate_pct)],
            ['Talk time', `${num(Math.round(s?.minutes ?? s?.total_minutes ?? 0))} min`], ['Credits used', inr(s?.spend_inr ?? s?.total_cost_inr ?? 0, 2)],
          ].map(([l, v]) => <div key={l}><dt className="text-muted-foreground">{l}</dt><dd className="font-semibold tabular-nums text-ink">{v}</dd></div>)}
        </dl>
        <Link to="/leads?view=priority" className="md:ml-auto"><Button variant={hot ? 'primary' : 'outline'} className="w-full md:w-auto">Follow up</Button></Link>
      </section>

      <div className="mt-5 grid grid-cols-1 gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          <Card title={<span className="flex items-center gap-2"><span className="bar-wave flex h-3 items-end gap-0.5" aria-hidden><span className="h-3" /><span className="h-3" /><span className="h-3" /></span>Live calls</span>} actions={<Link className="text-[13px] text-brand hover:underline" to="/conversations">All conversations</Link>} pad={false}>
            <QueryState q={live} empty={(d) => d.length === 0 && <Empty icon={<Phone className="size-5" />} title="No one on the line right now">Calls show up here the moment they start.</Empty>}>
              {(calls) => (
                <ul className="divide-y divide-border">
                  {calls.map((c) => (
                    <li key={c.id} className="flex items-center justify-between gap-3 px-4 py-2.5 text-[13px]">
                      <div className="min-w-0">
                        <div className="truncate font-medium text-ink">{callPartyName(c) || (c.direction === 'inbound' ? c.from_number : c.to_number)}</div>
                        <div className="truncate text-muted-foreground">{c.employee_name} · {c.direction === 'inbound' ? 'incoming' : 'outgoing'}</div>
                      </div>
                      <StatusBadge value={c.status} />
                    </li>
                  ))}
                </ul>
              )}
            </QueryState>
          </Card>

          <Card title={<span className="flex items-center gap-2"><Flame className="size-4 text-coral" aria-hidden />Priority leads</span>} actions={<Link className="text-[13px] text-brand hover:underline" to="/leads?view=priority">See all</Link>} pad={false}>
            <QueryState q={leads} empty={(d) => d.length === 0 && <Empty title="No hot leads yet">Interested people and callbacks land here, best first.</Empty>}>
              {(rows) => (
                <ul className="divide-y divide-border">
                  {rows.slice(0, 6).map((l) => (
                    <li key={l.id}>
                      <Link to={`/leads?lead=${encodeURIComponent(l.id)}`} className="flex items-center justify-between gap-3 px-4 py-2.5 text-[13px] hover:bg-accent/50">
                        <div className="min-w-0">
                          <div className="truncate font-medium text-ink">{l.name || l.phone}</div>
                          <div className="truncate text-muted-foreground">{l.summary || l.employee_name || l.phone}</div>
                        </div>
                        <div className="flex shrink-0 items-center gap-2">
                          {l.priority === 'hot' && <Badge tone="bad">Hot</Badge>}
                          <StatusBadge value={l.outcome || l.status} />
                          <span className="text-faint">{ago(l.created_at)}</span>
                        </div>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </QueryState>
          </Card>
        </div>

        <div className="space-y-5">
          <Card title="Your balance">
            <div className="flex items-center gap-3">
              <div className="grid size-10 place-items-center rounded-full bg-brand-soft text-gold"><Coins className="size-5" aria-hidden /></div>
              <div>
                <div className="text-2xl font-semibold tabular-nums text-ink">{inr(balance, 2)}</div>
                <div className="text-[12px] text-muted-foreground">≈ {num(Math.floor(balance / 5))} min of Standard calling</div>
              </div>
            </div>
            <Link to="/billing/add"><Button className="mt-4 w-full" variant={balance < 50 ? 'primary' : 'outline'}>Add credits</Button></Link>
          </Card>

          <Card title="Your team" actions={<Link className="text-[13px] text-brand hover:underline" to="/employees">All</Link>} pad={false}>
            <QueryState q={team} empty={(d) => d.length === 0 && <Empty icon={<Zap className="size-5" />} title="Hire your first employee" action={<Link to="/employees/new"><Button size="sm">Hire an employee</Button></Link>}>Describe the job and get a calling agent in minutes.</Empty>}>
              {(emps) => (
                <ul className="divide-y divide-border">
                  {emps.slice(0, 6).map((e) => (
                    <li key={e.id}>
                      <Link to={`/employees/${encodeURIComponent(e.id)}`} className="flex items-center justify-between gap-2 px-4 py-2.5 text-[13px] hover:bg-accent/50">
                        <div className="min-w-0">
                          <div className="truncate font-medium text-ink">{e.name}</div>
                          <div className="truncate text-muted-foreground">{CHANNELS[employeeChannel(e)].label} · {e.language}</div>
                        </div>
                        <StatusBadge value={e.status} />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </QueryState>
          </Card>

          {s?.by_outcome && Object.keys(s.by_outcome).length > 0 && (
            <Card title="How calls ended today">
              <ul className="space-y-1.5 text-[13px]">
                {Object.entries(s.by_outcome).sort((a, b) => b[1] - a[1]).map(([k, v]) => (
                  <li key={k} className="flex justify-between"><span className="text-ink-2">{titleCase(k)}</span><span className="tabular-nums text-ink">{num(v)}</span></li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      </div>
    </>
  )
}
