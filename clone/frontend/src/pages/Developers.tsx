import { useState } from 'react'
import { KeyRound, Trash2 } from 'lucide-react'
import { Badge, Button, Card, Copy, Empty, Field, Input, Modal, PageHeader, QueryState, Table, Td, useRun } from '../components/ui'
import { useApiKeysQuery, useCreateApiKeyMutation, useRevokeApiKeyMutation } from '../lib/api'
import { ago, dateTime } from '../lib/format'

const Code = ({ children }: { children: string }) => <pre className="overflow-x-auto rounded-lg bg-muted p-3 font-mono text-[12px] leading-relaxed text-ink-2">{children}</pre>

export default function Developers() {
  const keys = useApiKeysQuery()
  const [create, c] = useCreateApiKeyMutation()
  const [revoke, r] = useRevokeApiKeyMutation()
  const run = useRun()
  const [name, setName] = useState('')
  const [newKey, setNewKey] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<string | null>(null)
  const origin = location.origin

  return (
    <>
      <PageHeader title="Developers" sub="Push leads in, pull call results out." />
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          <Card title="API keys" pad={false}>
            <form className="flex gap-2 border-b border-border p-3" onSubmit={async (e) => { e.preventDefault(); if (!name.trim()) return; const k = await run(create({ name: name.trim() })); if (k) { setNewKey(k.key ?? k.secret ?? null); setName('') } }}>
              <Input aria-label="Key name" placeholder="Key name, e.g. Zapier" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
              <Button type="submit" disabled={!name.trim()} loading={c.isLoading}><KeyRound className="size-4" />Create key</Button>
            </form>
            <QueryState q={keys} empty={(d) => d.length === 0 && <Empty title="No API keys">Create one to use the REST API.</Empty>}>
              {(rows) => (
                <Table head={['Name', 'Key', 'Created', 'Last used', '']}>
                  {rows.map((k) => (
                    <tr key={k.id}>
                      <Td className="font-medium text-ink">{k.name}</Td>
                      <Td className="font-mono text-[12px]">{k.key_prefix ? `${k.key_prefix}…` : '••••'}</Td>
                      <Td>{dateTime(k.created_at)}</Td>
                      <Td className="text-muted-foreground">{k.last_used_at ? ago(k.last_used_at) : 'never'}</Td>
                      <Td className="text-right">{k.revoked_at ? <Badge tone="bad">Revoked</Badge> : <Button size="sm" variant="ghost" aria-label={`Revoke ${k.name}`} onClick={() => setConfirm(k.id)}><Trash2 className="size-3.5" /></Button>}</Td>
                    </tr>
                  ))}
                </Table>
              )}
            </QueryState>
          </Card>
          <Card title="Send a lead (instant calling)">
            <p className="mb-2 text-[13px] text-muted-foreground">Each instant-leads employee has its own slug and secret (Employees → Lead webhook). The lead is called within seconds; the endpoint returns <b>202 Accepted</b>.</p>
            <Code>{`POST ${origin}/lead-intake/{slug}
X-Lead-Secret: <employee secret>
Content-Type: application/json

{ "name": "Ravi Kumar", "phone": "+919800000000", "city": "Pune", "interest": "2BHK" }`}</Code>
          </Card>
          <Card title="Call results webhook">
            <p className="mb-2 text-[13px] text-muted-foreground">Add a delivery URL on an employee. After each call we POST:</p>
            <Code>{`{
  "event": "call.completed",
  "call_id": "c_…", "employee_id": "e_…", "campaign_id": null,
  "to_number": "+919800000000", "outcome": "interested",
  "duration_s": 94, "cost_inr": 7.83,
  "captured": { "budget": "40 lakh", "visit_day": "Saturday" },
  "summary": "Wants a site visit on Saturday.",
  "transcript": [{ "role": "agent", "text": "Namaste…" }]
}`}</Code>
            <p className="mt-2 text-[12.5px] text-muted-foreground">Requests carry an <code className="font-mono">X-Signature</code> header (HMAC-SHA256 of the body with the delivery secret). Each delivery's last status code and error are shown on the employee's Deliveries tab.</p>
          </Card>
        </div>
        <Card title="REST API">
          <div className="space-y-3 text-[13px] text-ink-2">
            <p>Base URL <code className="break-all font-mono text-[12px]">{origin}/v1</code></p>
            <p>Authenticate with <code className="font-mono text-[12px]">Authorization: Bearer &lt;api key&gt;</code>.</p>
            <ul className="space-y-1 font-mono text-[12px]">
              {['GET /employees', 'POST /campaigns', 'POST /campaigns/{id}/contacts', 'POST /campaigns/{id}/launch', 'GET /calls?outcomes=interested', 'GET /calls/{id}', 'GET /leads?view=priority'].map((l) => <li key={l}>{l}</li>)}
            </ul>
          </div>
        </Card>
      </div>
      {newKey && (
        <Modal title="Your new API key" onClose={() => setNewKey(null)} footer={<Button onClick={() => setNewKey(null)}>I've saved it</Button>}>
          <p className="text-[13px] text-warn">Copy it now. For your security we won't show it again.</p>
          <Field label="API key">{(id) => <div className="flex gap-2"><Input id={id} readOnly value={newKey} className="font-mono text-[12px]" /><Copy text={newKey} /></div>}</Field>
        </Modal>
      )}
      {confirm && (
        <Modal title="Revoke this key?" onClose={() => setConfirm(null)} footer={<><Button variant="outline" onClick={() => setConfirm(null)}>Cancel</Button><Button variant="danger" loading={r.isLoading} onClick={async () => { await run(revoke(confirm), 'Key revoked'); setConfirm(null) }}>Revoke</Button></>}>
          <p className="text-[13px] text-ink-2">Anything using this key stops working immediately.</p>
        </Modal>
      )}
    </>
  )
}
