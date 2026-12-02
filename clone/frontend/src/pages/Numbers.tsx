import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Check, Hash, ShieldCheck, Trash2 } from 'lucide-react'
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, Input, Modal, PageHeader, QueryState, Select, Spinner, Stat, StatusBadge, Table, Tabs, Td, useRun } from '../components/ui'
import {
  useChannelConfirmMutation, useChannelQuoteMutation, useChannelsQuery, useEmployeesQuery, useInventoryQuery, useKycCitiesQuery, useKycStatesQuery, useKycStatusQuery, useKycStepMutation, useMeQuery,
  useNumbersQuery, usePurchaseNumberMutation, useReleaseNumberMutation, useUpdateNumberMutation,
} from '../lib/api'
import { dateTime, inr, num } from '../lib/format'
import type { ChannelQuote, InventoryNumber } from '../lib/types'

const NUMBER_PRICE = 649 // ₹/month, observed public price

export default function Numbers() {
  const { tab } = useParams()
  const nav = useNavigate()
  const current = (['buy', 'channels'].includes(tab ?? '') ? tab : 'list') as 'list' | 'buy' | 'channels'
  return (
    <>
      <PageHeader title="Numbers" sub={`Business numbers your employees call from and answer on. ₹${NUMBER_PRICE}/month each.`} actions={current !== 'buy' && <Button onClick={() => nav('/numbers/buy')}><Hash className="size-4" />Get a number</Button>} />
      <Tabs tabs={[{ key: 'list', label: 'Your numbers' }, { key: 'buy', label: 'Get a number' }, { key: 'channels', label: 'Channels' }]} value={current} onChange={(k) => nav(k === 'list' ? '/numbers' : `/numbers/${k}`)} />
      {current === 'list' && <NumberList />}
      {current === 'buy' && <BuyFlow onDone={() => nav('/numbers')} />}
      {current === 'channels' && <ChannelsPanel />}
    </>
  )
}

function NumberList() {
  const q = useNumbersQuery()
  const emps = useEmployeesQuery()
  const [update] = useUpdateNumberMutation()
  const [release, r] = useReleaseNumberMutation()
  const run = useRun()
  const [confirm, setConfirm] = useState<string | null>(null)
  return (
    <Card pad={false}>
      <QueryState q={q} empty={(d) => d.length === 0 && <Empty icon={<Hash className="size-5" />} title="No numbers yet">Until you get one, calls go out on a shared line.</Empty>}>
        {(rows) => (
          <Table head={['Number', 'Status', 'Employee', 'Monthly', 'Renews', '']}>
            {rows.map((n) => (
              <tr key={n.id}>
                <Td><div className="font-mono font-medium text-ink">{n.number}</div>{n.label && <div className="text-[12px] text-muted-foreground">{n.label}</div>}</Td>
                <Td><StatusBadge value={n.status} /></Td>
                <Td className="w-56"><Select aria-label={`Employee for ${n.number}`} value={n.assigned_employee_id ?? ''} onChange={(e) => run(update({ id: n.id, assigned_employee_id: e.target.value || null }), 'Assignment saved')} options={[{ value: '', label: 'Unassigned' }, ...(emps.data ?? []).map((e) => ({ value: e.id, label: e.name }))]} /></Td>
                <Td className="tabular-nums">{inr(n.monthly_fee ?? NUMBER_PRICE)}</Td>
                <Td className="text-muted-foreground">{dateTime(n.renews_on)}</Td>
                <Td className="text-right"><Button size="sm" variant="ghost" aria-label={`Release ${n.number}`} onClick={() => setConfirm(n.id)}><Trash2 className="size-3.5" /></Button></Td>
              </tr>
            ))}
          </Table>
        )}
      </QueryState>
      {confirm && (
        <Modal title="Release this number?" onClose={() => setConfirm(null)} footer={<>
          <Button variant="outline" onClick={() => setConfirm(null)}>Keep it</Button>
          <Button variant="danger" loading={r.isLoading} onClick={async () => { await run(release(confirm), 'Number released'); setConfirm(null) }}>Release</Button>
        </>}>
          <p className="text-[13px] text-ink-2">You'll lose this number for good and employees using it fall back to the shared line. No refund for the current month.</p>
        </Modal>
      )}
    </Card>
  )
}

const KYC_STEPS = [
  { key: 'step1', label: 'Business' }, { key: 'pan', label: 'PAN' }, { key: 'gst', label: 'GST' }, { key: 'aadhaar', label: 'Aadhaar' }, { key: 'final', label: 'Submit' },
] as const

function BuyFlow({ onDone }: { onDone: () => void }) {
  const kyc = useKycStatusQuery()
  const inv = useInventoryQuery()
  const [step, stepS] = useKycStepMutation()
  const [purchase, p] = usePurchaseNumberMutation()
  const me = useMeQuery()
  const states = useKycStatesQuery()
  const run = useRun()
  const [i, setI] = useState(0)
  const [f, setF] = useState({ legal_name: '', business_type: 'proprietorship', state: '', city: '', address: '', pan: '', gstin: '', aadhaar_last4: '', otp: '' })
  const [otpSent, setOtpSent] = useState(false)
  const [aadhaarReq, setAadhaarReq] = useState('')
  const cities = useKycCitiesQuery(f.state, { skip: !f.state })
  const [pick, setPick] = useState<InventoryNumber | null>(null)
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value })

  if (kyc.isLoading) return <Spinner />
  const approved = !!kyc.data?.can_buy

  if (approved) {
    return (
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <Card title="Pick a number" className="lg:col-span-2" pad={false}>
          <QueryState q={inv} empty={(d) => d.length === 0 && <Empty title="No numbers available right now">Check back in a little while.</Empty>}>
            {(rows) => (
              <div className="grid gap-2 p-4 sm:grid-cols-2">
                {rows.map((n) => (
                  <label key={n.did_id} className={cx('flex cursor-pointer items-center justify-between rounded-lg border p-3', pick?.did_id === n.did_id ? 'border-brand bg-brand-soft' : 'border-border hover:bg-accent/50')}>
                    <input type="radio" name="did" className="sr-only" checked={pick?.did_id === n.did_id} onChange={() => setPick(n)} />
                    <span><span className="block font-mono font-medium text-ink">{n.did_number}</span><span className="text-[12px] text-muted-foreground">{[n.city, n.state].filter(Boolean).join(' · ')}</span></span>
                    <span className="text-[13px] tabular-nums text-ink-2">{inr(n.monthly_fee ?? NUMBER_PRICE)}/mo</span>
                  </label>
                ))}
              </div>
            )}
          </QueryState>
        </Card>
        <Card title="Checkout">
          <p className="mb-3 flex items-center gap-1.5 text-[13px] text-ok"><ShieldCheck className="size-4" />KYC verified</p>
          <dl className="mb-4 space-y-1.5 text-[13px]">
            <div className="flex justify-between"><dt className="text-muted-foreground">Number</dt><dd className="font-mono text-ink">{pick?.did_number ?? '—'}</dd></div>
            <div className="flex justify-between"><dt className="text-muted-foreground">First month (from credits)</dt><dd className="tabular-nums text-ink">{inr(pick?.monthly_fee ?? NUMBER_PRICE)}</dd></div>
          </dl>
          <Button className="w-full" disabled={!pick} loading={p.isLoading} onClick={async () => { if (pick && (await run(purchase({ did_id: pick.did_id }), `${pick.did_number} is yours`))) onDone() }}>Buy number</Button>
        </Card>
      </div>
    )
  }

  const submitStep = async () => {
    const calls: Record<number, () => Promise<unknown>> = {
      0: () => run(step({ step: 'step1', body: { holder_name: f.legal_name, business_name: f.legal_name, holder_email: me.data?.user.email ?? '', business_type: f.business_type, state: f.state, city: f.city, address: f.address } })),
      1: () => run(step({ step: 'pan', body: { pan: f.pan.toUpperCase() } })),
      2: () => (f.gstin ? run(step({ step: 'gst', body: { gstin: f.gstin.toUpperCase() } })) : Promise.resolve(true)),
      3: async () => {
        if (!otpSent) { const r = await run(step({ step: 'aadhaar-init', body: {} }), 'OTP sent (demo: any 6 digits)'); if (r?.request_id) { setAadhaarReq(r.request_id); setOtpSent(true) } return undefined }
        return run(step({ step: 'aadhaar-callback', body: { request_id: aadhaarReq, otp: f.otp } }))
      },
      4: () => run(step({ step: 'final-submit', body: {} }), 'KYC submitted'),
    }
    if ((await calls[i]()) !== undefined && i < 4) setI(i + 1)
  }
  const valid = [
    f.legal_name.trim() && f.state.trim() && f.city.trim() && f.address.trim(),
    /^[A-Z]{5}[0-9]{4}[A-Z]$/i.test(f.pan),
    !f.gstin || /^[0-9]{2}[A-Z0-9]{13}$/i.test(f.gstin),
    otpSent ? /^\d{6}$/.test(f.otp) : /^\d{4}$/.test(f.aadhaar_last4),
    true,
  ][i]

  return (
    <Card title="Verify your business" className="max-w-2xl">
      <p className="mb-4 text-[13px] text-muted-foreground">Telecom rules need a quick KYC before we can give you a number. This demo simulates the checks — nothing is sent to a real carrier.</p>
      <ol className="mb-5 flex flex-wrap gap-2" aria-label="KYC steps">
        {KYC_STEPS.map((s, j) => <li key={s.key} aria-current={i === j ? 'step' : undefined} className={cx('flex items-center gap-1 rounded-full px-2.5 py-1 text-[12px] font-medium', j < i ? 'bg-ok-soft text-ok' : j === i ? 'bg-brand text-white dark:text-[#0c0a12]' : 'bg-muted text-muted-foreground')}>{j < i && <Check className="size-3" />}{s.label}</li>)}
      </ol>
      <div className="space-y-4">
        {i === 0 && <>
          <Field label="Legal business name">{(id) => <Input id={id} value={f.legal_name} onChange={set('legal_name')} />}</Field>
          <Field label="Business type">{(id) => <Select id={id} value={f.business_type} onChange={set('business_type')} options={['proprietorship', 'partnership', 'llp', 'private_limited', 'public_limited'].map((v) => ({ value: v, label: v.replace(/_/g, ' ') }))} />}</Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="State">{(id) => <Select id={id} value={f.state} onChange={(e) => setF({ ...f, state: e.target.value, city: '' })} options={[{ value: '', label: 'Choose a state' }, ...(states.data ?? []).map((s) => ({ value: s.state, label: s.state }))]} />}</Field>
            <Field label="City">{(id) => <Select id={id} value={f.city} disabled={!f.state} onChange={set('city')} options={[{ value: '', label: f.state ? 'Choose a city' : 'Pick a state first' }, ...(cities.data ?? []).map((c) => ({ value: c.city, label: c.city }))]} />}</Field>
          </div>
          <Field label="Registered address">{(id) => <Input id={id} value={f.address} onChange={set('address')} />}</Field>
        </>}
        {i === 1 && <Field label="Business or owner PAN" hint="10 characters, like ABCDE1234F" error={f.pan && !valid ? 'That PAN format looks wrong' : undefined}>{(id) => <Input id={id} value={f.pan} maxLength={10} className="uppercase" onChange={set('pan')} />}</Field>}
        {i === 2 && <Field label="GSTIN (optional)" hint="Skip if you're not GST registered." error={f.gstin && !valid ? 'GSTIN is 15 characters' : undefined}>{(id) => <Input id={id} value={f.gstin} maxLength={15} className="uppercase" onChange={set('gstin')} />}</Field>}
        {i === 3 && (otpSent
          ? <Field label="OTP sent to your Aadhaar-linked phone">{(id) => <Input id={id} inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={f.otp} onChange={set('otp')} />}</Field>
          : <Field label="Last 4 digits of the owner's Aadhaar" hint="We never store the full number.">{(id) => <Input id={id} inputMode="numeric" maxLength={4} value={f.aadhaar_last4} onChange={set('aadhaar_last4')} />}</Field>)}
        {i === 4 && <p className="text-[13px] text-ink-2">Everything looks good. Submit to finish verification.</p>}
        {stepS.error ? <ErrorBox error={stepS.error} /> : null}
        <div className="flex justify-between">
          <Button variant="outline" disabled={i === 0} onClick={() => { setI(i - 1); setOtpSent(false) }}>Back</Button>
          <Button disabled={!valid} loading={stepS.isLoading} onClick={submitStep}>{i === 4 ? 'Submit KYC' : i === 3 && !otpSent ? 'Send OTP' : 'Continue'}</Button>
        </div>
      </div>
    </Card>
  )
}

function ChannelsPanel() {
  const q = useChannelsQuery()
  const [quote, qs] = useChannelQuoteMutation()
  const [confirm, c] = useChannelConfirmMutation()
  const run = useRun()
  const [n, setN] = useState(1)
  const [result, setResult] = useState<ChannelQuote | null>(null)
  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
      <div className="grid grid-cols-2 gap-3 lg:col-span-2">
        <QueryState q={q}>
          {(d) => <>
            <Stat label="Channels (calls at once)" value={num(d.channel_count ?? 0)} tone="brand" />
            <Stat label="Price per extra channel" value={`${inr(d.unit_price_inr ?? 0)}/mo`} />
            <Stat label="Included free" value={num(d.included ?? 0)} />
            <Stat label="Purchased" value={num(d.extra ?? 0)} />
          </>}
        </QueryState>
      </div>
      <Card title="Add channels">
        <div className="space-y-3">
          <p className="text-[13px] text-muted-foreground">Each channel lets one more call run at the same time.</p>
          <Field label="Extra channels">{(id) => <Input id={id} type="number" min={1} max={50} value={n} onChange={(e) => { setN(Math.max(1, Math.min(50, Number(e.target.value) || 1))); setResult(null) }} />}</Field>
          {result && <p className="text-[13px] text-ink">Price: <b className="tabular-nums">{inr(result.total_inr)}</b>/month <Badge>from credits</Badge></p>}
          {!result
            ? <Button className="w-full" variant="outline" loading={qs.isLoading} onClick={async () => { const r = await run(quote({ count: n })); if (r) setResult(r) }}>Get price</Button>
            : <Button className="w-full" loading={c.isLoading} onClick={async () => { if (result && (await run(confirm({ quote_id: result.quote_id }), 'Channels added'))) setResult(null) }}>Confirm</Button>}
        </div>
      </Card>
    </div>
  )
}
