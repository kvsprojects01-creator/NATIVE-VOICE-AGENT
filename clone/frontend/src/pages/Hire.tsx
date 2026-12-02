import { useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Check, Wand2 } from 'lucide-react'
import { Button, Card, cx, ErrorBox, Field, Input, PageHeader, QueryState, Select, Textarea, useRun } from '../components/ui'
import { useCreateEmployeeMutation, useMeQuery, usePreviewScriptMutation, useVoicesQuery } from '../lib/api'
import { CHANNELS, LANGUAGES, TIERS } from '../lib/domain'
import { draftBundle } from '../lib/draft'
import type { Channel, ScriptBundle, Tier } from '../lib/types'
import { channelIcon } from './Employees'

const STEPS = ['Job', 'Voice', 'Script'] as const

export default function Hire() {
  const [params, setParams] = useSearchParams()
  const channel = params.get('channel') as Channel | null
  const nav = useNavigate()
  const me = useMeQuery()
  const voices = useVoicesQuery()
  const [preview, pv] = usePreviewScriptMutation()
  const [create, cr] = useCreateEmployeeMutation()
  const run = useRun()

  const [step, setStep] = useState(0)
  const [job, setJob] = useState({ name: '', role: '', business_name: '', description: '' })
  const [language, setLanguage] = useState<string>('Hindi')
  const [tier, setTier] = useState<Tier>('standard')
  const [voiceId, setVoiceId] = useState('')
  const [bundle, setBundle] = useState<ScriptBundle | null>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)

  const businessName = job.business_name || me.data?.workspace.name || ''
  const matching = useMemo(
    () => (voices.data ?? []).filter((v) => !v.languages?.length || v.languages.some((l) => l.toLowerCase() === language.toLowerCase())),
    [voices.data, language],
  )

  if (!channel || !CHANNELS[channel]) {
    return (
      <>
        <PageHeader title="Hire an employee" sub="What should your new employee do?" />
        <div className="grid gap-3 md:grid-cols-3">
          {(Object.keys(CHANNELS) as Channel[]).map((c) => (
            <button key={c} onClick={() => setParams({ channel: c })} className="rounded-xl border border-border bg-card p-5 text-left transition-shadow hover:border-brand-line hover:shadow-md">
              <div className="mb-3 grid size-10 place-items-center rounded-full bg-brand-soft text-brand">{channelIcon[c]}</div>
              <div className="font-semibold text-ink">{CHANNELS[c].label}</div>
              <p className="mt-1 text-[13px] text-muted-foreground">{CHANNELS[c].blurb}</p>
            </button>
          ))}
        </div>
      </>
    )
  }

  const jobValid = job.name.trim() && job.description.trim().length >= 20
  const generate = async () => {
    const draft = draftBundle({ name: job.name.trim(), role: job.role.trim(), business: businessName, description: job.description, language, channel })
    const r = await run(preview({ ...draft, voice_id: voiceId, tier }))
    if (!r) return
    if (!r.valid) return setPreviewError(r.errors ?? 'The script did not pass validation')
    setPreviewError(null)
    setBundle({ ...draft, ...(r.employee ?? {}) })
    setStep(2)
  }
  const hire = async () => {
    if (!bundle) return
    const r = await run(create({
      name: job.name.trim(), role: job.role.trim() || bundle.role, channel, mode: channel, language, voice_id: voiceId, tier,
      welcome_message: bundle.welcome_message, script: bundle.script, agent_information: bundle.agent_information,
      sections: bundle.sections, variables: bundle.variables,
    }), 'Employee hired')
    if (r) nav(`/employees/${encodeURIComponent(r.id)}/test`)
  }

  return (
    <>
      <PageHeader title={`Hire for ${CHANNELS[channel].label.toLowerCase()}`} sub={CHANNELS[channel].blurb} actions={<Button variant="ghost" onClick={() => setParams({})}><ArrowLeft className="size-4" />Change job type</Button>} />
      <ol className="mb-5 flex gap-2" aria-label="Progress">
        {STEPS.map((s, i) => (
          <li key={s} className={cx('flex items-center gap-1.5 rounded-full px-3 py-1 text-[12.5px] font-medium', i === step ? 'bg-brand text-white dark:text-[#0c0a12]' : i < step ? 'bg-brand-soft text-brand' : 'bg-muted text-muted-foreground')} aria-current={i === step ? 'step' : undefined}>
            {i < step ? <Check className="size-3.5" aria-hidden /> : <span>{i + 1}</span>}{s}
          </li>
        ))}
      </ol>

      {step === 0 && (
        <Card title="Describe the job" className="max-w-2xl">
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Employee name">{(id) => <Input id={id} value={job.name} maxLength={60} onChange={(e) => setJob({ ...job, name: e.target.value })} placeholder="e.g. Priya" />}</Field>
              <Field label="Role">{(id) => <Input id={id} value={job.role} maxLength={120} onChange={(e) => setJob({ ...job, role: e.target.value })} placeholder="e.g. Admissions counsellor" />}</Field>
            </div>
            <Field label="Business name">{(id) => <Input id={id} value={job.business_name} placeholder={me.data?.workspace.name} onChange={(e) => setJob({ ...job, business_name: e.target.value })} />}</Field>
            <Field label="What should they do on each call?" hint="Who you call, what you offer, what to find out, and when to hand over. At least 20 characters.">
              {(id) => <Textarea id={id} rows={6} value={job.description} onChange={(e) => setJob({ ...job, description: e.target.value })} placeholder="Call people who enquired about our coaching classes, explain the weekend batch and fees, and book a free demo class if they're interested." />}
            </Field>
            <div className="flex justify-end"><Button disabled={!jobValid} onClick={() => setStep(1)}>Next: pick a voice</Button></div>
          </div>
        </Card>
      )}

      {step === 1 && (
        <div className="max-w-3xl space-y-5">
          <Card title="Language and voice">
            <div className="space-y-4">
              <Field label="Main language">{(id) => <Select id={id} value={language} onChange={(e) => { setLanguage(e.target.value); setVoiceId('') }} options={LANGUAGES.map((l) => ({ value: l, label: l }))} />}</Field>
              <fieldset>
                <legend className="mb-1.5 text-[13px] font-medium text-ink-2">Voice quality</legend>
                <div className="grid gap-2 sm:grid-cols-2">
                  {(Object.keys(TIERS) as Tier[]).map((t) => (
                    <label key={t} className={cx('cursor-pointer rounded-lg border p-3', tier === t ? 'border-brand bg-brand-soft' : 'border-border hover:bg-accent/50')}>
                      <input type="radio" name="tier" className="sr-only" checked={tier === t} onChange={() => setTier(t)} />
                      <div className="flex justify-between font-medium text-ink"><span>{TIERS[t].label}</span><span>₹{TIERS[t].perMin}/min</span></div>
                      <p className="text-[12.5px] text-muted-foreground">{TIERS[t].blurb}</p>
                    </label>
                  ))}
                </div>
              </fieldset>
              <fieldset>
                <legend className="mb-1.5 text-[13px] font-medium text-ink-2">Voice</legend>
                <QueryState q={voices} empty={() => matching.length === 0 && <p className="text-[13px] text-muted-foreground">No voices speak {language} yet.</p>}>
                  {() => (
                    <div className="grid gap-2 sm:grid-cols-3">
                      {matching.map((v) => (
                        <label key={v.id} className={cx('cursor-pointer rounded-lg border p-3', voiceId === v.id ? 'border-brand bg-brand-soft' : 'border-border hover:bg-accent/50')}>
                          <input type="radio" name="voice" className="sr-only" checked={voiceId === v.id} onChange={() => { setVoiceId(v.id); if (v.tier) setTier(v.tier) }} />
                          <div className="font-medium text-ink">{v.name}</div>
                          <div className="text-[12px] capitalize text-muted-foreground">{[v.gender, v.tier].filter(Boolean).join(' · ')}</div>
                          {v.preview_url && <audio className="mt-2 w-full" controls preload="none" src={v.preview_url} aria-label={`${v.name} sample`} />}
                        </label>
                      ))}
                    </div>
                  )}
                </QueryState>
              </fieldset>
            </div>
          </Card>
          {previewError ? <ErrorBox error={{ message: previewError }} /> : null}
          <div className="flex justify-between">
            <Button variant="outline" onClick={() => setStep(0)}>Back</Button>
            <Button disabled={!voiceId} loading={pv.isLoading} onClick={generate}><Wand2 className="size-4" />Draft the script</Button>
          </div>
        </div>
      )}

      {step === 2 && bundle && (
        <div className="max-w-3xl space-y-5">
          <Card title="Review the script" actions={<Button size="sm" variant="outline" loading={pv.isLoading} onClick={generate}><Wand2 className="size-3.5" />Start over</Button>}>
            <div className="space-y-4">
              <Field label="First thing they say">{(id) => <Textarea id={id} rows={2} value={bundle.welcome_message ?? ''} onChange={(e) => setBundle({ ...bundle, welcome_message: e.target.value })} />}</Field>
              {bundle.script !== undefined && (
                <Field label="Call script">{(id) => <Textarea id={id} rows={10} value={bundle.script ?? ''} onChange={(e) => setBundle({ ...bundle, script: e.target.value })} />}</Field>
              )}
              {bundle.sections?.map((s, i) => (
                <Field key={i} label={s.heading || s.label || s.key || `Step ${i + 1}`}>
                  {(id) => <Textarea id={id} rows={3} value={s.prompt ?? ''} onChange={(e) => setBundle({ ...bundle, sections: bundle.sections!.map((x, j) => (j === i ? { ...x, prompt: e.target.value } : x)) })} />}
                </Field>
              ))}
              {!!bundle.variables?.length && (
                <div>
                  <div className="mb-1 text-[13px] font-medium text-ink-2">Details they'll capture</div>
                  <div className="flex flex-wrap gap-1.5">{bundle.variables.map((v) => <span key={v.key} className="rounded-full bg-muted px-2 py-0.5 text-[12px] text-ink-2">{v.label || v.key}{v.required ? ' *' : ''}</span>)}</div>
                </div>
              )}
            </div>
          </Card>
          {cr.error ? <ErrorBox error={cr.error} /> : null}
          <div className="flex justify-between">
            <Button variant="outline" onClick={() => setStep(1)}>Back</Button>
            <Button loading={cr.isLoading} onClick={hire}><Check className="size-4" />Hire {job.name || 'employee'}</Button>
          </div>
        </div>
      )}
    </>
  )
}
