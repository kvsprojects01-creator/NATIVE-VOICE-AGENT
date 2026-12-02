import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from 'react'
import { AlertCircle, Loader2, X } from 'lucide-react'
import { errMsg, titleCase } from '../lib/format'

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(' ')

// ---------- Button ----------
type Variant = 'primary' | 'outline' | 'ghost' | 'danger'
const variants: Record<Variant, string> = {
  primary: 'bg-brand text-white hover:bg-brand-strong dark:text-[#0c0a12]',
  outline: 'border border-border bg-card text-ink hover:bg-accent',
  ghost: 'text-ink-2 hover:bg-accent',
  danger: 'bg-destructive text-white hover:opacity-90',
}
export function Button({ variant = 'primary', size = 'md', loading, className, children, disabled, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: 'sm' | 'md'; loading?: boolean }) {
  return (
    <button
      {...p}
      disabled={disabled || loading}
      className={cx(
        'inline-flex items-center justify-center gap-1.5 rounded-lg font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50',
        size === 'sm' ? 'h-8 px-2.5 text-[13px]' : 'h-9 px-3.5 text-sm',
        variants[variant],
        className,
      )}
    >
      {loading && <Loader2 className="size-3.5 animate-spin" aria-hidden />}
      {children}
    </button>
  )
}

// ---------- Surfaces ----------
export function Card({ title, actions, children, className, pad = true }: { title?: ReactNode; actions?: ReactNode; children?: ReactNode; className?: string; pad?: boolean }) {
  return (
    <section className={cx('rounded-xl border border-border bg-card shadow-[0_1px_2px_#1410280f]', className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
          <h2 className="text-[13.5px] font-semibold text-ink">{title}</h2>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={pad ? 'p-4' : ''}>{children}</div>
    </section>
  )
}

export function PageHeader({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-ink">{title}</h1>
        {sub && <p className="mt-0.5 text-[13px] text-muted-foreground">{sub}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

export function Stat({ label, value, sub, tone }: { label: ReactNode; value: ReactNode; sub?: ReactNode; tone?: 'ok' | 'warn' | 'brand' }) {
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <div className="text-[12px] font-medium text-muted-foreground">{label}</div>
      <div className={cx('mt-1 text-2xl font-semibold tabular-nums', tone === 'ok' ? 'text-ok' : tone === 'warn' ? 'text-warn' : tone === 'brand' ? 'text-brand' : 'text-ink')}>{value}</div>
      {sub && <div className="mt-0.5 text-[12px] text-faint">{sub}</div>}
    </div>
  )
}

const badgeTones: Record<string, string> = {
  ok: 'bg-ok-soft text-ok', warn: 'bg-warn-soft text-warn', bad: 'bg-coral-soft text-coral', info: 'bg-info-soft text-info', brand: 'bg-brand-soft text-brand', muted: 'bg-muted text-muted-foreground',
}
export function Badge({ tone = 'muted', children }: { tone?: keyof typeof badgeTones; children: ReactNode }) {
  return <span className={cx('inline-flex items-center rounded-full px-2 py-0.5 text-[11.5px] font-medium whitespace-nowrap', badgeTones[tone])}>{children}</span>
}

/** Map any status/outcome string to a badge tone. */
export function toneFor(s?: string | null): keyof typeof badgeTones {
  const v = (s || '').toLowerCase()
  if (/(qualified|interested|completed|active|running|working|live|approved|success|paid|hot|published|answered|connected|done)/.test(v) && !/not_interested|not interested/.test(v)) return 'ok'
  if (/(callback|call_back|paused|pending|scheduled|retry|queued|ringing|draft|warm|in_progress|dialing)/.test(v)) return 'warn'
  if (/(not_interested|failed|cancel|dnc|wrong|missed|error|revoked|inactive|declined|busy)/.test(v)) return 'bad'
  if (/(no_answer|voicemail|cold)/.test(v)) return 'muted'
  return 'info'
}
export const StatusBadge = ({ value }: { value?: string | null }) => (value ? <Badge tone={toneFor(value)}>{titleCase(value)}</Badge> : <span className="text-faint">—</span>)

// ---------- Form controls ----------
const inputCls = 'h-9 w-full rounded-lg border border-input bg-card px-3 text-sm text-ink placeholder:text-faint focus:border-brand focus:outline-none focus:ring-[3px] focus:ring-brand-soft disabled:opacity-60'
export function Field({ label, hint, error, children, id }: { label: string; hint?: ReactNode; error?: string; children: (id: string) => ReactNode; id?: string }) {
  const auto = useId()
  const fid = id ?? auto
  return (
    <div className="space-y-1.5">
      <label htmlFor={fid} className="block text-[13px] font-medium text-ink-2">{label}</label>
      {children(fid)}
      {error ? <p className="text-[12px] text-destructive" role="alert">{error}</p> : hint ? <p className="text-[12px] text-muted-foreground">{hint}</p> : null}
    </div>
  )
}
export const Input = ({ className, ...p }: InputHTMLAttributes<HTMLInputElement>) => <input {...p} className={cx(inputCls, className)} />
export const Textarea = ({ className, ...p }: TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea {...p} className={cx(inputCls, 'h-auto min-h-24 py-2 leading-relaxed', className)} />
export function Select({ className, options, ...p }: SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[] }) {
  return (
    <select {...p} className={cx(inputCls, 'pr-8', className)}>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  )
}

// ---------- Feedback ----------
export const Spinner = ({ label = 'Loading' }: { label?: string }) => (
  <div className="flex items-center justify-center gap-2 py-10 text-[13px] text-muted-foreground" role="status"><Loader2 className="size-4 animate-spin" aria-hidden />{label}…</div>
)
export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-coral/30 bg-coral-soft px-3 py-2.5 text-[13px] text-coral">
      <span className="flex items-center gap-2"><AlertCircle className="size-4 shrink-0" aria-hidden />{errMsg(error)}</span>
      {onRetry && <Button size="sm" variant="outline" onClick={onRetry}>Try again</Button>}
    </div>
  )
}
export function Empty({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center">
      {icon && <div className="mb-1 grid size-10 place-items-center rounded-full bg-brand-soft text-brand">{icon}</div>}
      <p className="text-sm font-medium text-ink">{title}</p>
      {children && <p className="max-w-sm text-[13px] text-muted-foreground">{children}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

/** Standard loading / error / content switch for an RTK Query result. */
export function QueryState<T>({ q, children, empty }: { q: { data?: T; isLoading: boolean; error?: unknown; refetch: () => unknown }; children: (d: T) => ReactNode; empty?: (d: T) => ReactNode | false }) {
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorBox error={q.error} onRetry={() => q.refetch()} />
  if (q.data === undefined) return null
  const e = empty?.(q.data)
  return <>{e || children(q.data)}</>
}

// ---------- Overlays ----------
function useEscape(onClose: () => void) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [onClose])
}
function useFocusOnOpen() {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null
    ref.current?.querySelector<HTMLElement>('input,textarea,select,button:not([data-close])')?.focus()
    return () => prev?.focus()
  }, [])
  return ref
}

export function Modal({ title, onClose, children, footer, wide }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEscape(onClose)
  const ref = useFocusOnOpen()
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} role="dialog" aria-modal="true" aria-label={title} className={cx('max-h-[90vh] w-full overflow-auto rounded-xl border border-border bg-card shadow-xl', wide ? 'max-w-2xl' : 'max-w-md')}>
        <div className="flex items-center justify-between border-b border-border px-5 py-3.5">
          <h2 className="font-semibold text-ink">{title}</h2>
          <button data-close onClick={onClose} className="rounded p-1 text-muted-foreground hover:bg-accent" aria-label="Close"><X className="size-4" /></button>
        </div>
        <div className="space-y-4 px-5 py-4">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-border px-5 py-3">{footer}</div>}
      </div>
    </div>
  )
}

export function Drawer({ title, onClose, children }: { title: ReactNode; onClose: () => void; children: ReactNode }) {
  useEscape(onClose)
  const ref = useFocusOnOpen()
  return (
    <div className="fixed inset-0 z-40 bg-black/30" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} role="dialog" aria-modal="true" className="absolute inset-y-0 right-0 flex w-full max-w-xl flex-col border-l border-border bg-card shadow-2xl">
        <div className="flex items-center justify-between border-b border-border px-5 py-3.5">
          <div className="min-w-0 font-semibold text-ink">{title}</div>
          <button data-close onClick={onClose} className="rounded p-1 text-muted-foreground hover:bg-accent" aria-label="Close"><X className="size-4" /></button>
        </div>
        <div className="flex-1 space-y-5 overflow-auto px-5 py-4">{children}</div>
      </div>
    </div>
  )
}

export function Tabs<K extends string>({ tabs, value, onChange }: { tabs: { key: K; label: string }[]; value: K; onChange: (k: K) => void }) {
  return (
    <div role="tablist" className="mb-4 flex gap-1 overflow-x-auto border-b border-border">
      {tabs.map((t) => (
        <button
          key={t.key}
          role="tab"
          aria-selected={value === t.key}
          onClick={() => onChange(t.key)}
          className={cx('-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-[13px] font-medium', value === t.key ? 'border-brand text-brand' : 'border-transparent text-muted-foreground hover:text-ink')}
        >
          {t.label}
        </button>
      ))}
    </div>
  )
}

// ---------- Table ----------
export function Table({ head, children, empty }: { head: ReactNode[]; children: ReactNode; empty?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-[13px]">
        <thead>
          <tr className="border-b border-border text-[12px] text-muted-foreground">
            {head.map((h, i) => <th key={i} className="px-3 py-2 font-medium whitespace-nowrap">{h}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">{children}</tbody>
      </table>
      {empty && <p className="py-8 text-center text-[13px] text-muted-foreground">Nothing here yet.</p>}
    </div>
  )
}
export const Td = ({ children, className }: { children?: ReactNode; className?: string }) => <td className={cx('px-3 py-2.5 align-middle', className)}>{children}</td>

// ---------- Toasts ----------
type Toast = { id: number; text: string; tone: 'ok' | 'bad' }
const ToastCtx = createContext<(text: string, tone?: 'ok' | 'bad') => void>(() => {})
export const useToast = () => useContext(ToastCtx)
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([])
  const push = useCallback((text: string, tone: 'ok' | 'bad' = 'ok') => {
    const id = Date.now() + Math.random()
    setItems((x) => [...x, { id, text, tone }])
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 4000)
  }, [])
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] space-y-2" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={cx('rounded-lg border px-3.5 py-2.5 text-[13px] shadow-lg', t.tone === 'ok' ? 'border-ok/30 bg-card text-ink' : 'border-coral/30 bg-coral-soft text-coral')}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}

/** Run a mutation and toast its outcome. Returns the result or undefined on failure. */
export function useRun() {
  const toast = useToast()
  return async <R,>(p: { unwrap: () => Promise<R> }, ok?: string): Promise<R | undefined> => {
    try {
      const r = await p.unwrap()
      if (ok) toast(ok)
      // Void endpoints (204) resolve to null; return true so callers can test success with a plain truthy check.
      return (r ?? true) as R
    } catch (e) {
      toast(errMsg(e), 'bad')
      return undefined
    }
  }
}

export function Copy({ text }: { text: string }) {
  const toast = useToast()
  return (
    <Button size="sm" variant="outline" onClick={() => navigator.clipboard?.writeText(text).then(() => toast('Copied'), () => toast('Copy failed', 'bad'))}>Copy</Button>
  )
}
