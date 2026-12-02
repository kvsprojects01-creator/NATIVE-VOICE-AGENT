import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowLeft, FileSpreadsheet, Rocket, Upload } from 'lucide-react'
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, Input, PageHeader, QueryState, Select, Table, Td, Textarea, useToast } from '../components/ui'
import { useAddContactsMutation, useCampaignActionMutation, useCampaignQuery, useCreateCampaignMutation, useEmployeesQuery, useMeQuery } from '../lib/api'
import { normalizePhone, parseCsv } from '../lib/csv'
import { DAYS, TIERS } from '../lib/domain'
import { errMsg, inr, num } from '../lib/format'
import { employeeChannel, type NewContact } from '../lib/types'

const EST_MIN_PER_CONNECT = 1.5 // shortcut: flat average call length for the estimate; use real employee averages when the API exposes them
const CHUNK = 1000

export default function CampaignNew() {
  const [params] = useSearchParams()
  const nav = useNavigate()
  const toast = useToast()
  const me = useMeQuery()
  const emps = useEmployeesQuery()
  const dup = useCampaignQuery(params.get('duplicate') ?? '', { skip: !params.get('duplicate') })
  const [create] = useCreateCampaignMutation()
  const [addContacts] = useAddContactsMutation()
  const [action] = useCampaignActionMutation()

  const [name, setName] = useState('')
  const [employeeId, setEmployeeId] = useState(params.get('employee') ?? '')
  const [rows, setRows] = useState<string[][]>([])
  const [fileName, setFileName] = useState('')
  const [map, setMap] = useState<{ phone: number; name: number }>({ phone: -1, name: -1 })
  const [pasted, setPasted] = useState('')
  const [win, setWin] = useState({ start: '09:00', end: '21:00' })
  const [days, setDays] = useState<string[]>(['mon', 'tue', 'wed', 'thu', 'fri', 'sat'])
  const [concurrency, setConcurrency] = useState(2)
  const [retry, setRetry] = useState({ enabled: true, max_attempts: 3, gap: 60 })
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  // Prefill from ?duplicate=
  useEffect(() => {
    const c = dup.data
    if (!c) return
    setName(`${c.name} (again)`)
    setEmployeeId(c.employee_id)
    if (c.calling_window?.includes('-')) { const [start, end] = c.calling_window.split('-'); setWin({ start, end }) }
    if (c.calling_days?.length) setDays(c.calling_days)
    if (c.concurrency) setConcurrency(c.concurrency)
    setRetry({ enabled: c.retry_enabled ?? true, max_attempts: c.max_attempts ?? 3, gap: c.retry_gap_min ?? 60 })
  }, [dup.data])

  const bulkEmps = (emps.data ?? []).filter((e) => employeeChannel(e) === 'bulk')
  const otherEmps = (emps.data ?? []).filter((e) => employeeChannel(e) !== 'bulk')
  const employee = emps.data?.find((e) => e.id === employeeId)

  const header = useMemo(() => rows[0] ?? [], [rows])
  const loadCsv = async (file?: File) => {
    if (!file) return
    if (file.size > 5_000_000) return toast('CSV must be under 5 MB', 'bad')
    const parsed = parseCsv(await file.text())
    if (parsed.length < 2) return toast('That file has no contact rows', 'bad')
    setRows(parsed)
    setFileName(file.name)
    const h = parsed[0].map((x) => x.toLowerCase())
    setMap({ phone: h.findIndex((x) => /phone|mobile|number|contact/.test(x)), name: h.findIndex((x) => /name/.test(x)) })
  }

  const { contacts, invalid, dupes } = useMemo(() => {
    const seen = new Set<string>()
    const out: NewContact[] = []
    let invalid = 0
    let dupes = 0
    const push = (raw: string, nm?: string, vars?: Record<string, string>) => {
      const phone = normalizePhone(raw)
      if (!phone) return void invalid++
      if (seen.has(phone)) return void dupes++
      seen.add(phone)
      out.push({ phone, name: nm?.trim() || undefined, vars })
    }
    if (rows.length > 1 && map.phone >= 0) {
      rows.slice(1).forEach((r) => {
        const vars: Record<string, string> = {}
        header.forEach((h, i) => { if (i !== map.phone && i !== map.name && h.trim() && r[i]?.trim()) vars[h.trim().toLowerCase().replace(/\W+/g, '_')] = r[i].trim() })
        push(r[map.phone] ?? '', map.name >= 0 ? r[map.name] : undefined, vars)
      })
    }
    pasted.split(/\n/).map((l) => l.trim()).filter(Boolean).forEach((l) => {
      const [phone, ...rest] = l.split(',')
      push(phone, rest.join(','))
    })
    return { contacts: out, invalid, dupes }
  }, [rows, map, pasted, header])

  const perMin = TIERS[employee?.tier ?? 'standard'].perMin
  const estimate = contacts.length * EST_MIN_PER_CONNECT * perMin
  const balance = me.data?.workspace.credits_balance ?? 0
  const winOk = win.start < win.end
  const ready = name.trim() && employeeId && contacts.length > 0 && winOk && days.length > 0

  const submit = async (launch: boolean) => {
    setError(null)
    try {
      setBusy('Creating campaign')
      const c = await create({
        name: name.trim(), employee_id: employeeId, calling_window: `${win.start}-${win.end}`, calling_days: days, timezone: 'Asia/Kolkata',
        concurrency, retry_enabled: retry.enabled, max_attempts: retry.enabled ? retry.max_attempts : 1, retry_gap_min: retry.gap,
      }).unwrap()
      for (let i = 0; i < contacts.length; i += CHUNK) {
        setBusy(`Uploading contacts ${num(Math.min(i + CHUNK, contacts.length))} / ${num(contacts.length)}`)
        await addContacts({ id: c.id, contacts: contacts.slice(i, i + CHUNK) }).unwrap()
      }
      if (launch) { setBusy('Launching'); await action({ id: c.id, action: 'launch' }).unwrap() }
      toast(launch ? 'Campaign launched' : 'Saved as draft')
      nav(`/campaigns/${encodeURIComponent(c.id)}`)
    } catch (e) {
      setError(e)
      toast(errMsg(e), 'bad')
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <Link to="/campaigns" className="mb-2 inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-ink"><ArrowLeft className="size-3.5" />Campaigns</Link>
      <PageHeader title="New campaign" sub="Pick who calls, who gets called, and when." />
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          <Card title="1 · Who calls">
            <QueryState q={emps} empty={(d) => d.length === 0 && <Empty title="Hire a caller first" action={<Link to="/employees/new?channel=bulk"><Button size="sm">Hire an employee</Button></Link>} />}>
              {() => (
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Campaign name">{(id) => <Input id={id} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} placeholder="March admissions follow-up" />}</Field>
                  <Field label="Employee" hint={employee && employeeChannel(employee) !== 'bulk' ? 'This employee was hired for another job type — fine for testing.' : undefined}>
                    {(id) => (
                      <Select id={id} value={employeeId} onChange={(e) => setEmployeeId(e.target.value)} options={[
                        { value: '', label: 'Choose an employee' },
                        ...bulkEmps.map((e) => ({ value: e.id, label: `${e.name} · ${e.language}` })),
                        ...otherEmps.map((e) => ({ value: e.id, label: `${e.name} · ${employeeChannel(e)}` })),
                      ]} />
                    )}
                  </Field>
                </div>
              )}
            </QueryState>
          </Card>

          <Card title="2 · Who gets called">
            <div className="space-y-4">
              <input ref={fileRef} type="file" accept=".csv,text/csv" className="sr-only" aria-label="Upload CSV" onChange={(e) => loadCsv(e.target.files?.[0])} />
              <button type="button" onClick={() => fileRef.current?.click()} className="flex w-full flex-col items-center gap-1 rounded-xl border border-dashed border-line-strong px-4 py-6 text-center hover:bg-accent/40">
                {fileName ? <FileSpreadsheet className="size-6 text-brand" aria-hidden /> : <Upload className="size-6 text-faint" aria-hidden />}
                <span className="text-sm font-medium text-ink">{fileName || 'Upload a CSV'}</span>
                <span className="text-[12px] text-muted-foreground">{fileName ? `${num(rows.length - 1)} rows · click to replace` : 'One row per contact with a phone column. Other columns become call details.'}</span>
              </button>
              {header.length > 0 && (
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Phone column">{(id) => <Select id={id} value={String(map.phone)} onChange={(e) => setMap({ ...map, phone: Number(e.target.value) })} options={[{ value: '-1', label: 'Choose…' }, ...header.map((h, i) => ({ value: String(i), label: h || `Column ${i + 1}` }))]} />}</Field>
                  <Field label="Name column">{(id) => <Select id={id} value={String(map.name)} onChange={(e) => setMap({ ...map, name: Number(e.target.value) })} options={[{ value: '-1', label: 'None' }, ...header.map((h, i) => ({ value: String(i), label: h || `Column ${i + 1}` }))]} />}</Field>
                </div>
              )}
              <Field label="Or paste numbers" hint="One per line: phone, name">{(id) => <Textarea id={id} rows={3} value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder={'9876543210, Ravi\n+919812345678, Sita'} />}</Field>
              <div className="flex flex-wrap gap-2 text-[12.5px]">
                <Badge tone="ok">{num(contacts.length)} ready</Badge>
                {invalid > 0 && <Badge tone="bad">{num(invalid)} invalid numbers skipped</Badge>}
                {dupes > 0 && <Badge tone="warn">{num(dupes)} duplicates skipped</Badge>}
              </div>
              {contacts.length > 0 && (
                <Table head={['Phone', 'Name', 'Details']}>
                  {contacts.slice(0, 5).map((c) => (
                    <tr key={c.phone}><Td className="font-mono text-[12.5px]">{c.phone}</Td><Td>{c.name ?? '—'}</Td><Td className="max-w-72 truncate text-muted-foreground">{Object.entries(c.vars ?? {}).map(([k, v]) => `${k}: ${v}`).join(' · ') || '—'}</Td></tr>
                  ))}
                </Table>
              )}
            </div>
          </Card>

          <Card title="3 · When to call">
            <div className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="From">{(id) => <Input id={id} type="time" value={win.start} onChange={(e) => setWin({ ...win, start: e.target.value })} />}</Field>
                <Field label="Until" error={winOk ? undefined : 'Must be after the start time'}>{(id) => <Input id={id} type="time" value={win.end} onChange={(e) => setWin({ ...win, end: e.target.value })} />}</Field>
              </div>
              <fieldset>
                <legend className="mb-1.5 text-[13px] font-medium text-ink-2">Calling days (India time)</legend>
                <div className="flex flex-wrap gap-1.5">
                  {DAYS.map((d) => {
                    const on = days.includes(d)
                    return <button key={d} type="button" aria-pressed={on} onClick={() => setDays(on ? days.filter((x) => x !== d) : [...days, d])} className={cx('rounded-lg border px-3 py-1.5 text-[13px] capitalize', on ? 'border-brand bg-brand-soft text-brand' : 'border-border text-muted-foreground hover:bg-accent')}>{d}</button>
                  })}
                </div>
              </fieldset>
              <div className="grid gap-4 sm:grid-cols-3">
                <Field label="Calls at once" hint="More lines finish faster.">{(id) => <Input id={id} type="number" min={1} max={20} value={concurrency} onChange={(e) => setConcurrency(Math.max(1, Math.min(20, Number(e.target.value) || 1)))} />}</Field>
                <Field label="Tries per contact">{(id) => <Input id={id} type="number" min={1} max={5} disabled={!retry.enabled} value={retry.max_attempts} onChange={(e) => setRetry({ ...retry, max_attempts: Math.max(1, Math.min(5, Number(e.target.value) || 1)) })} />}</Field>
                <Field label="Minutes between tries">{(id) => <Input id={id} type="number" min={10} max={1440} step={10} disabled={!retry.enabled} value={retry.gap} onChange={(e) => setRetry({ ...retry, gap: Math.max(10, Math.min(1440, Number(e.target.value) || 60)) })} />}</Field>
              </div>
              <label className="flex items-center gap-2 text-[13px] text-ink-2"><input type="checkbox" checked={retry.enabled} onChange={(e) => setRetry({ ...retry, enabled: e.target.checked })} />Retry people who don't pick up</label>
            </div>
          </Card>
        </div>

        <div className="space-y-5 lg:sticky lg:top-4 lg:self-start">
          <Card title="Estimate">
            <dl className="space-y-2 text-[13px]">
              <div className="flex justify-between"><dt className="text-muted-foreground">Contacts</dt><dd className="tabular-nums text-ink">{num(contacts.length)}</dd></div>
              <div className="flex justify-between"><dt className="text-muted-foreground">Rate</dt><dd className="text-ink">₹{perMin}/min</dd></div>
              <div className="flex justify-between"><dt className="text-muted-foreground">Est. talk time</dt><dd className="tabular-nums text-ink">~{num(Math.round(contacts.length * EST_MIN_PER_CONNECT))} min</dd></div>
              <div className="flex justify-between border-t border-border pt-2 font-medium"><dt className="text-ink">Est. credits</dt><dd className="tabular-nums text-ink">{inr(estimate)}</dd></div>
              <div className="flex justify-between"><dt className="text-muted-foreground">Your balance</dt><dd className={cx('tabular-nums', balance < estimate ? 'text-warn' : 'text-ink')}>{inr(balance, 2)}</dd></div>
            </dl>
            <p className="mt-2 text-[12px] text-faint">You pay only for connected minutes. Calls pause if credits run out.</p>
            {balance < estimate && contacts.length > 0 && <Link to="/billing/add" className="mt-2 block text-[13px] text-brand hover:underline">Add credits to cover this</Link>}
          </Card>
          {error ? <ErrorBox error={error} /> : null}
          {busy && <p className="text-[13px] text-muted-foreground" role="status">{busy}…</p>}
          <Button className="w-full" disabled={!ready || !!busy} loading={!!busy} onClick={() => submit(true)}><Rocket className="size-4" />Launch campaign</Button>
          <Button className="w-full" variant="outline" disabled={!ready || !!busy} onClick={() => submit(false)}>Save as draft</Button>
        </div>
      </div>
    </>
  )
}
