import { useState } from 'react'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { BarChart3 } from 'lucide-react'
import { Card, Empty, PageHeader, QueryState, Select, Stat, Table, Td } from '../components/ui'
import { useCallSummaryQuery, useCallsQuery } from '../lib/api'
import { CHART_COLORS } from '../lib/domain'
import { duration, inr, num, pct, titleCase } from '../lib/format'
import type { Call } from '../lib/types'

const axis = { stroke: 'var(--faint)', fontSize: 11, tickLine: false, axisLine: false }
const tooltip = { contentStyle: { background: 'var(--card)', border: '1px solid var(--border)', borderRadius: 8, fontSize: 12, color: 'var(--foreground)' } }
const CONNECTED = ['interested', 'qualified', 'callback', 'not_interested']
const istDay = (iso: string) => new Date(iso).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })

/** One row per IST day in the window (zero-filled), from the raw call list. */
function perDay(calls: Call[], days: number) {
  const rows = new Map<string, { label: string; calls: number; connected: number; qualified: number; minutes: number; cost: number }>()
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(Date.now() - i * 86400000)
    rows.set(istDay(d.toISOString()), { label: d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata' }), calls: 0, connected: 0, qualified: 0, minutes: 0, cost: 0 })
  }
  for (const c of calls) {
    const r = rows.get(istDay(c.started_at ?? c.created_at ?? ''))
    if (!r) continue
    r.calls++
    if (CONNECTED.includes(c.outcome ?? '')) r.connected++
    if (c.outcome === 'interested' || c.outcome === 'qualified') r.qualified++
    r.minutes += (c.duration_s ?? 0) / 60
    r.cost += c.cost_inr ?? 0
  }
  return [...rows.values()].map((r) => ({ ...r, minutes: Math.round(r.minutes * 10) / 10, cost: Math.round(r.cost * 100) / 100 }))
}

export default function Performance() {
  const [days, setDays] = useState(30)
  const q = useCallSummaryQuery({ days })
  // shortcut: daily series aggregated client-side from up to 1000 calls; move to a server-side by_day when the API adds one.
  const calls = useCallsQuery({ days, limit: 1000 })

  return (
    <>
      <PageHeader title="Performance" sub="How your employees are doing, and what it costs." actions={<Select aria-label="Period" className="w-40" value={String(days)} onChange={(e) => setDays(Number(e.target.value))} options={[{ value: '7', label: 'Last 7 days' }, { value: '30', label: 'Last 30 days' }, { value: '90', label: 'Last 90 days' }]} />} />
      <QueryState q={q} empty={(s) => !(s.calls ?? s.total_calls) && <Card><Empty icon={<BarChart3 className="size-5" />} title="No calls in this period">Charts fill in as your employees make calls.</Empty></Card>}>
        {(s) => {
          const byDay = perDay(calls.data ?? [], days)
          const total = s.calls ?? s.total_calls ?? 0
          const spend = s.spend_inr ?? s.total_cost_inr ?? 0
          const outcomes = Object.entries(s.by_outcome ?? {}).map(([name, value]) => ({ name: titleCase(name), value })).sort((a, b) => b.value - a.value)
          return (
            <div className="space-y-5">
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Stat label="Qualified leads" value={num(s.qualified ?? 0)} tone="ok" sub={`${pct(s.qualify_rate_pct ?? s.conversion_pct)} of connected calls`} />
                <Stat label="Calls" value={num(total)} sub={`${pct(s.connect_rate_pct)} picked up`} />
                <Stat label="Talk time" value={`${num(Math.round(s.minutes ?? s.total_minutes ?? 0))} min`} sub={`avg ${duration(s.avg_duration_s)}`} />
                <Stat label="Spent" value={inr(spend, 2)} sub={s.qualified ? `${inr(spend / s.qualified)} per qualified lead` : undefined} />
              </div>
              <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
                <Card title="Calls per day" className="lg:col-span-2">
                  <div className="h-64" role="img" aria-label="Calls, connected and qualified per day">
                    <ResponsiveContainer>
                      <AreaChart data={byDay}>
                        <CartesianGrid stroke="var(--border)" vertical={false} />
                        <XAxis dataKey="label" {...axis} /><YAxis allowDecimals={false} {...axis} width={32} />
                        <Tooltip {...tooltip} /><Legend wrapperStyle={{ fontSize: 12 }} />
                        <Area type="monotone" dataKey="calls" name="Calls" stroke={CHART_COLORS[0]} fill={CHART_COLORS[0]} fillOpacity={0.15} />
                        <Area type="monotone" dataKey="connected" name="Connected" stroke={CHART_COLORS[3]} fill={CHART_COLORS[3]} fillOpacity={0.1} />
                        <Area type="monotone" dataKey="qualified" name="Qualified" stroke={CHART_COLORS[1]} fill={CHART_COLORS[1]} fillOpacity={0.15} />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                </Card>
                <Card title="How calls ended">
                  {outcomes.length === 0 ? <p className="text-[13px] text-muted-foreground">No outcomes yet.</p> : (
                    <>
                      <div className="h-44" role="img" aria-label="Outcome mix">
                        <ResponsiveContainer>
                          <PieChart>
                            <Pie data={outcomes} dataKey="value" nameKey="name" innerRadius={45} outerRadius={70} paddingAngle={2}>
                              {outcomes.map((_, i) => <Cell key={i} fill={CHART_COLORS[i % CHART_COLORS.length]} />)}
                            </Pie>
                            <Tooltip {...tooltip} />
                          </PieChart>
                        </ResponsiveContainer>
                      </div>
                      <ul className="mt-2 space-y-1 text-[12.5px]">
                        {outcomes.map((o, i) => <li key={o.name} className="flex items-center justify-between"><span className="flex items-center gap-1.5"><span className="size-2 rounded-full" style={{ background: CHART_COLORS[i % CHART_COLORS.length] }} />{o.name}</span><span className="tabular-nums">{num(o.value)}</span></li>)}
                      </ul>
                    </>
                  )}
                </Card>
              </div>
              <div className="grid gap-5 lg:grid-cols-2">
                <Card title="Minutes per day">
                  <div className="h-56" role="img" aria-label="Talk minutes per day">
                    <ResponsiveContainer>
                      <BarChart data={byDay}>
                        <CartesianGrid stroke="var(--border)" vertical={false} />
                        <XAxis dataKey="label" {...axis} /><YAxis {...axis} width={32} /><Tooltip {...tooltip} />
                        <Bar dataKey="minutes" name="Minutes" fill={CHART_COLORS[0]} radius={[3, 3, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </Card>
                <Card title="Credits spent per day">
                  <div className="h-56" role="img" aria-label="Credits spent per day">
                    <ResponsiveContainer>
                      <BarChart data={byDay}>
                        <CartesianGrid stroke="var(--border)" vertical={false} />
                        <XAxis dataKey="label" {...axis} /><YAxis {...axis} width={40} /><Tooltip {...tooltip} formatter={(v) => inr(Number(v), 2)} />
                        <Bar dataKey="cost" name="₹ spent" fill={CHART_COLORS[2]} radius={[3, 3, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </Card>
              </div>
              {!!s.agent_leaderboard?.length && (
                <Card title="By employee" pad={false}>
                  <Table head={['Employee', 'Calls', 'Qualified', 'Spent']}>
                    {s.agent_leaderboard.map((a) => <tr key={a.employee_id}><Td className="font-medium text-ink">{a.employee_name ?? a.employee_id}</Td><Td className="tabular-nums">{num(a.calls)}</Td><Td className="tabular-nums">{num(a.qualified)}</Td><Td className="tabular-nums">{inr(a.spend_inr, 2)}</Td></tr>)}
                  </Table>
                </Card>
              )}
            </div>
          )
        }}
      </QueryState>
    </>
  )
}
