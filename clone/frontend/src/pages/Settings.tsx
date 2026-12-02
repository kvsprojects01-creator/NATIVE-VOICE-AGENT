import { useEffect, useState } from 'react'
import { Button, Card, Field, Input, PageHeader, Select } from '../components/ui'
import { useMeQuery, useUpdateWorkspaceMutation } from '../lib/api'
import { useRun } from '../components/ui'
import { signOut, useTheme } from '../components/Shell'

export default function Settings() {
  const me = useMeQuery()
  const [save, s] = useUpdateWorkspaceMutation()
  const run = useRun()
  const [name, setName] = useState('')
  const [theme, setTheme] = useTheme()
  useEffect(() => { if (me.data) setName(me.data.workspace.name) }, [me.data])

  return (
    <>
      <PageHeader title="Settings" />
      <div className="grid max-w-3xl gap-5">
        <Card title="Workspace">
          <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (name.trim()) run(save({ name: name.trim() }), 'Workspace renamed') }}>
            <Field label="Business name" hint="Your employees introduce themselves as calling from this business.">{(id) => <Input id={id} required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
            <Button type="submit" loading={s.isLoading} disabled={!name.trim() || name === me.data?.workspace.name}>Save</Button>
          </form>
        </Card>
        <Card title="Account">
          <dl className="space-y-2 text-[13px]">
            <div className="flex justify-between"><dt className="text-muted-foreground">Name</dt><dd className="text-ink">{me.data?.user.name || '—'}</dd></div>
            <div className="flex justify-between"><dt className="text-muted-foreground">Email</dt><dd className="text-ink">{me.data?.user.email}</dd></div>
            <div className="flex justify-between"><dt className="text-muted-foreground">Plan</dt><dd className="text-ink">{me.data?.workspace.plan ?? 'Pay as you go'}</dd></div>
          </dl>
          <Button className="mt-4" variant="outline" onClick={signOut}>Sign out</Button>
        </Card>
        <Card title="Appearance">
          <Field label="Theme">{(id) => <Select id={id} className="w-48" value={theme} onChange={(e) => setTheme(e.target.value as typeof theme)} options={[{ value: 'system', label: 'Match system' }, { value: 'light', label: 'Light' }, { value: 'dark', label: 'Dark' }]} />}</Field>
        </Card>
      </div>
    </>
  )
}
