import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Coins, CreditCard, ShieldCheck } from 'lucide-react'
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, Input, Modal, PageHeader, QueryState, Stat, StatusBadge, Table, Tabs, Td, useToast } from '../components/ui'
import { useBillingQuery, useConfirmTopupMutation, useCreateTopupMutation, useMeQuery, usePaymentsQuery, useStatementQuery, useTransactionsQuery, useUsageQuery } from '../lib/api'
import { TIERS } from '../lib/domain'
import { dateTime, errMsg, inr, num, titleCase } from '../lib/format'
import type { Topup } from '../lib/types'

const PRESETS = [500, 1000, 2500, 5000, 10000]
const GST = 0.18
const MIN_TOPUP = 100
type TabKey = 'overview' | 'payments' | 'transactions' | 'statement'

export default function Billing() {
  const { tab } = useParams()
  const nav = useNavigate()
  const me = useMeQuery()
  const billing = useBillingQuery()
  const adding = tab === 'add'
  const current: TabKey = (['payments', 'transactions', 'statement'].includes(tab ?? '') ? tab : 'overview') as TabKey
  const balance = me.data?.workspace.credits_balance ?? billing.data?.balance_inr ?? 0

  return (
    <>
      <PageHeader title="Billing" sub="1 credit = ₹1. Credits never expire. Prices exclude GST." actions={<Button onClick={() => nav('/billing/add')}><Coins className="size-4" />Add credits</Button>} />
      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Balance" value={inr(balance, 2)} tone={balance < 50 ? 'warn' : 'brand'} sub={billing.data?.runway_days != null ? `~${num(Math.round(billing.data.runway_days))} days at your pace` : undefined} />
        <Stat label="Spent, last 30 days" value={inr(billing.data?.spend_30d_inr ?? 0, 2)} />
        <Stat label="Standard voice" value={`₹${billing.data?.standard_per_min ?? TIERS.standard.perMin}/min`} />
        <Stat label="Premium voice" value={`₹${billing.data?.premium_per_min ?? TIERS.premium.perMin}/min`} />
      </div>
      <Tabs tabs={[{ key: 'overview', label: 'Usage' }, { key: 'payments', label: 'Payments' }, { key: 'transactions', label: 'Transactions' }, { key: 'statement', label: 'Statement' }]} value={current} onChange={(k) => nav(k === 'overview' ? '/billing' : `/billing/${k}`)} />
      {current === 'overview' && <UsagePanel />}
      {current === 'payments' && <Payments />}
      {current === 'transactions' && <Transactions />}
      {current === 'statement' && <StatementPanel />}
      {adding && <AddCredits onClose={() => nav('/billing')} />}
    </>
  )
}

function UsagePanel() {
  const q = useUsageQuery(30)
  return (
    <Card title="Last 30 days" pad={false}>
      <QueryState q={q} empty={(u) => !u.by_day?.length && <Empty title="No usage yet">Credits are used only for connected call minutes and numbers.</Empty>}>
        {(u) => (
          <Table head={['Day', 'Calls', 'Minutes', 'Credits']}>
            {[...(u.by_day ?? [])].reverse().map((d) => (
              <tr key={d.date}><Td>{new Date(d.date).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })}</Td><Td className="tabular-nums">{num(d.calls ?? 0)}</Td><Td className="tabular-nums">{num(Math.round((d.minutes ?? 0) * 10) / 10)}</Td><Td className="tabular-nums">{inr(d.cost_inr ?? 0, 2)}</Td></tr>
            ))}
          </Table>
        )}
      </QueryState>
    </Card>
  )
}

function Payments() {
  const q = usePaymentsQuery()
  return (
    <Card pad={false}>
      <QueryState q={q} empty={(d) => d.length === 0 && <Empty icon={<CreditCard className="size-5" />} title="No payments yet" />}>
        {(rows) => (
          <Table head={['Date', 'Credits', 'GST', 'Total paid', 'Status', 'Reference']}>
            {rows.map((p) => <tr key={p.id}><Td>{dateTime(p.created_at)}</Td><Td className="tabular-nums">{inr(p.base_inr ?? p.amount_inr)}</Td><Td className="tabular-nums">{inr(p.tax_inr, 2)}</Td><Td className="tabular-nums font-medium">{inr(p.total_inr ?? p.amount_inr, 2)}</Td><Td><StatusBadge value={p.status} /></Td><Td className="font-mono text-[12px] text-muted-foreground">{p.payment_id ?? p.id}</Td></tr>)}
          </Table>
        )}
      </QueryState>
    </Card>
  )
}

function Transactions() {
  const q = useTransactionsQuery()
  return (
    <Card pad={false}>
      <QueryState q={q} empty={(d) => d.length === 0 && <Empty title="No transactions yet" />}>
        {(rows) => (
          <Table head={['When', 'What', 'Type', 'Amount', 'Balance after']}>
            {rows.map((t) => {
              const amt = t.amount_inr ?? 0
              return <tr key={t.id}><Td className="whitespace-nowrap">{dateTime(t.created_at)}</Td><Td>{t.description ?? '—'}</Td><Td><Badge tone={amt >= 0 ? 'ok' : 'muted'}>{titleCase(t.type ?? t.kind ?? (amt >= 0 ? 'credit' : 'debit'))}</Badge></Td><Td className={cx('tabular-nums', amt >= 0 ? 'text-ok' : 'text-ink')}>{amt >= 0 ? '+' : '−'}{inr(Math.abs(amt), 2)}</Td><Td className="tabular-nums">{inr(t.balance_after_inr, 2)}</Td></tr>
            })}
          </Table>
        )}
      </QueryState>
    </Card>
  )
}

function StatementPanel() {
  const today = new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
  const monthStart = today.slice(0, 8) + '01'
  const [range, setRange] = useState({ from: monthStart, to: today })
  const q = useStatementQuery(range)
  return (
    <Card title="Account statement" actions={<div className="flex items-center gap-2"><Input aria-label="From" type="date" value={range.from} max={range.to} onChange={(e) => setRange({ ...range, from: e.target.value })} /><Input aria-label="To" type="date" value={range.to} min={range.from} onChange={(e) => setRange({ ...range, to: e.target.value })} /></div>}>
      <QueryState q={q}>
        {(s) => {
          const lines = s.rows ?? []
          return (
            <>
              <dl className="mb-4 grid grid-cols-2 gap-3 text-[13px] md:grid-cols-4">
                {[['Opening', s.opening_balance_inr], ['Added', s.topup_inr], ['Used', s.spend_inr], ['Closing', s.closing_balance_inr]].map(([l, v]) => <div key={l as string}><dt className="text-muted-foreground">{l}</dt><dd className="font-semibold tabular-nums text-ink">{inr(v as number | undefined, 2)}</dd></div>)}
              </dl>
              {lines.length === 0 ? <p className="text-[13px] text-muted-foreground">No activity in this period.</p> : (
                <Table head={['Date', 'Description', 'Amount']}>
                  {lines.map((t) => <tr key={t.id}><Td>{dateTime(t.created_at)}</Td><Td>{t.description ?? titleCase(t.type)}</Td><Td className="tabular-nums">{inr(t.amount_inr, 2)}</Td></tr>)}
                </Table>
              )}
            </>
          )
        }}
      </QueryState>
    </Card>
  )
}

function AddCredits({ onClose }: { onClose: () => void }) {
  const [amount, setAmount] = useState(1000)
  const [order, setOrder] = useState<Topup | null>(null)
  const [idemKey] = useState(() => crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`)
  const [create, c] = useCreateTopupMutation()
  const [confirm, cf] = useConfirmTopupMutation()
  const toast = useToast()
  const valid = Number.isInteger(amount) && amount >= MIN_TOPUP && amount <= 500000
  const tax = Math.round(amount * GST * 100) / 100

  const pay = async () => {
    if (!order) return
    try {
      await confirm({ order_id: order.order_id }).unwrap()
      toast(`${inr(order.credits ?? amount)} credits added`)
      onClose()
    } catch (e) { toast(errMsg(e), 'bad') }
  }

  return (
    <Modal title={order ? 'Checkout' : 'Add credits'} onClose={onClose} footer={order
      ? <><Button variant="outline" onClick={() => setOrder(null)}>Back</Button><Button loading={cf.isLoading} onClick={pay}><ShieldCheck className="size-4" />Pay {inr(order.total_inr ?? amount + tax, 2)}</Button></>
      : <><Button variant="outline" onClick={onClose}>Cancel</Button><Button disabled={!valid} loading={c.isLoading} onClick={async () => { try { setOrder(await create({ amount_inr: amount, idempotency_key: `${idemKey}-${amount}` }).unwrap()) } catch (e) { toast(errMsg(e), 'bad') } }}>Continue</Button></>}>
      {!order ? (
        <>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((p) => <button key={p} type="button" aria-pressed={amount === p} onClick={() => setAmount(p)} className={cx('rounded-lg border px-3 py-1.5 text-[13px] tabular-nums', amount === p ? 'border-brand bg-brand-soft text-brand' : 'border-border hover:bg-accent')}>{inr(p)}</button>)}
          </div>
          <Field label="Amount (₹)" error={valid ? undefined : `Enter a whole amount from ₹${MIN_TOPUP} to ₹5,00,000`}>{(id) => <Input id={id} type="number" min={MIN_TOPUP} step={1} value={amount} onChange={(e) => setAmount(Number(e.target.value))} />}</Field>
          <dl className="space-y-1 rounded-lg bg-muted p-3 text-[13px]">
            <div className="flex justify-between"><dt className="text-muted-foreground">Credits</dt><dd className="tabular-nums">{inr(amount)}</dd></div>
            <div className="flex justify-between"><dt className="text-muted-foreground">GST (18%)</dt><dd className="tabular-nums">{inr(tax, 2)}</dd></div>
            <div className="flex justify-between font-medium"><dt>You pay</dt><dd className="tabular-nums">{inr(amount + tax, 2)}</dd></div>
            <div className="pt-1 text-[12px] text-faint">≈ {num(Math.floor(amount / TIERS.standard.perMin))} min of Standard calling</div>
          </dl>
        </>
      ) : (
        <div className="space-y-3 text-[13px]">
          <p className="rounded-lg bg-info-soft px-3 py-2 text-info">Demo checkout — no real card is charged. Payment is simulated by the server.</p>
          <dl className="space-y-1">
            <div className="flex justify-between"><dt className="text-muted-foreground">Order</dt><dd className="font-mono">{order.order_id}</dd></div>
            <div className="flex justify-between"><dt className="text-muted-foreground">Credits</dt><dd>{inr(order.credits ?? amount)}</dd></div>
            <div className="flex justify-between"><dt className="text-muted-foreground">Total</dt><dd className="font-medium">{inr(order.total_inr ?? amount + tax, 2)}</dd></div>
          </dl>
          {cf.error ? <ErrorBox error={cf.error} /> : null}
        </div>
      )}
    </Modal>
  )
}
