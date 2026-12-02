import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { BRAND_NAME } from '../brand'
import { Wordmark } from '../components/Shell'
import { Button, ErrorBox, Field, Input } from '../components/ui'
import { useLoginMutation, useSignupMutation } from '../lib/api'
import { tokens } from '../lib/auth'

export default function Auth({ mode }: { mode: 'login' | 'signup' }) {
  const [login, l] = useLoginMutation()
  const [signup, s] = useSignupMutation()
  const [f, setF] = useState({ email: '', password: '', name: '', business_name: '' })
  const [err, setErr] = useState<unknown>(null)
  const isSignup = mode === 'signup'
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value })

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setErr(null)
    if (isSignup && f.password.length < 8) return setErr({ message: 'Password must be at least 8 characters.' })
    try {
      const r = isSignup ? await signup(f).unwrap() : await login({ email: f.email, password: f.password }).unwrap()
      tokens.set(r.access_token, r.refresh_token)
    } catch (e) {
      setErr(e)
    }
  }

  return (
    <div className="grid min-h-full place-items-center bg-canvas px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-6 text-center"><Wordmark className="text-2xl" /></div>
        <form onSubmit={submit} className="space-y-4 rounded-xl border border-border bg-card p-6 shadow-sm" noValidate={false}>
          <div>
            <h1 className="text-lg font-semibold text-ink">{isSignup ? 'Create your workspace' : 'Welcome back'}</h1>
            <p className="text-[13px] text-muted-foreground">{isSignup ? 'Start with 50 free credits. No card needed.' : `Sign in to ${BRAND_NAME}.`}</p>
          </div>
          {isSignup && (
            <>
              <Field label="Your name">{(id) => <Input id={id} required autoComplete="name" value={f.name} onChange={set('name')} />}</Field>
              <Field label="Business name">{(id) => <Input id={id} required autoComplete="organization" value={f.business_name} onChange={set('business_name')} />}</Field>
            </>
          )}
          <Field label="Email">{(id) => <Input id={id} type="email" required autoComplete="email" value={f.email} onChange={set('email')} />}</Field>
          <Field label="Password" hint={isSignup ? 'At least 8 characters.' : undefined}>
            {(id) => <Input id={id} type="password" required minLength={isSignup ? 8 : undefined} autoComplete={isSignup ? 'new-password' : 'current-password'} value={f.password} onChange={set('password')} />}
          </Field>
          {err ? <ErrorBox error={err} /> : null}
          <Button type="submit" className="w-full" loading={l.isLoading || s.isLoading}>{isSignup ? 'Create account' : 'Sign in'}</Button>
          <p className="text-center text-[13px] text-muted-foreground">
            {isSignup ? <>Already have an account? <Link className="text-brand hover:underline" to="/login">Sign in</Link></> : <>New here? <Link className="text-brand hover:underline" to="/signup">Create an account</Link></>}
          </p>
        </form>
      </div>
    </div>
  )
}
