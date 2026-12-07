import { useEffect, useState, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { BarChart3, Code2, Coins, CreditCard, Hash, HelpCircle, House, LogOut, Menu, MessagesSquare, Monitor, Moon, PhoneIncoming, Settings, Sparkles, Sun, Users, Zap, Megaphone, Target } from 'lucide-react'
import { BRAND_NAME } from '../brand'
import { api, useMeQuery } from '../lib/api'
import { logout } from '../lib/auth'
import { inr } from '../lib/format'
import { useRealtime } from '../lib/realtime'
import { store } from '../store'
import { cx } from './ui'

type Item = { to: string; label: string; icon: ReactNode; end?: boolean }
const NAV: { group?: string; items: Item[] }[] = [
  { items: [{ to: '/', label: 'Home', icon: <House />, end: true }, { to: '/employees', label: 'Employees', icon: <Users /> }] },
  { group: 'Calling', items: [{ to: '/campaigns', label: 'Campaigns', icon: <Megaphone /> }, { to: '/instant', label: 'Instant leads', icon: <Zap /> }, { to: '/inbound', label: 'Incoming calls', icon: <PhoneIncoming /> }] },
  { group: 'Results', items: [{ to: '/leads', label: 'Leads', icon: <Target /> }, { to: '/conversations', label: 'Conversations', icon: <MessagesSquare /> }, { to: '/performance', label: 'Performance', icon: <BarChart3 /> }] },
  { group: 'Workspace', items: [{ to: '/numbers', label: 'Numbers', icon: <Hash /> }, { to: '/billing', label: 'Billing', icon: <CreditCard /> }, { to: '/developers', label: 'Developers', icon: <Code2 /> }, { to: '/settings', label: 'Settings', icon: <Settings /> }, { to: '/help', label: 'Help', icon: <HelpCircle /> }] },
]

export const Wordmark = ({ className }: { className?: string }) => (
  <span className={cx('font-semibold tracking-tight', className)}>
    <span className="text-brand">{BRAND_NAME.slice(0, 5)}</span><span className="text-ink">{BRAND_NAME.slice(5)}</span>
  </span>
)

export function BootLoader() {
  return (
    <div className="grid h-full place-items-center bg-canvas" role="status" aria-label="Loading">
      <span className="wordmark-sweep text-3xl font-semibold tracking-tight">{BRAND_NAME}</span>
    </div>
  )
}

export type Theme = 'light' | 'dark' | 'system'
const systemDark = () => matchMedia('(prefers-color-scheme: dark)').matches
const applyTheme = (t: Theme) => document.documentElement.classList.toggle('dark', t === 'dark' || (t === 'system' && systemDark()))

/** Light / dark / follow-system theme, persisted and shared across components via a window event. */
export function useTheme() {
  const [theme, setThemeState] = useState<Theme>(() => (localStorage.getItem('theme') as Theme | null) ?? 'system')
  useEffect(() => {
    applyTheme(theme)
    const mq = matchMedia('(prefers-color-scheme: dark)')
    const onSys = () => theme === 'system' && applyTheme('system')
    const onSet = (e: Event) => setThemeState((e as CustomEvent<Theme>).detail)
    mq.addEventListener('change', onSys)
    window.addEventListener('theme-change', onSet)
    return () => { mq.removeEventListener('change', onSys); window.removeEventListener('theme-change', onSet) }
  }, [theme])
  const setTheme = (t: Theme) => {
    localStorage.setItem('theme', t)
    window.dispatchEvent(new CustomEvent('theme-change', { detail: t }))
  }
  return [theme, setTheme] as const
}

/** Revokes this session's refresh token on the server, then clears local state. */
export async function signOut() {
  await logout()
  store.dispatch(api.util.resetApiState())
}

export default function Shell() {
  const me = useMeQuery()
  const live = useRealtime(!!me.data)
  const [theme, setTheme] = useTheme()
  const nextTheme: Theme = theme === 'light' ? 'dark' : theme === 'dark' ? 'system' : 'light'
  const [open, setOpen] = useState(false)
  const loc = useLocation()
  useEffect(() => { setOpen(false) }, [loc.pathname])

  if (me.isLoading) return <BootLoader />
  const ws = me.data?.workspace
  const lowCredits = (ws?.credits_balance ?? 0) < 50

  return (
    <div className="flex h-full">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:m-2 focus:rounded focus:bg-card focus:p-2">Skip to content</a>
      <aside className={cx('fixed inset-y-0 left-0 z-30 flex w-60 flex-col border-r border-border bg-sidebar transition-transform md:static md:translate-x-0', open ? 'translate-x-0' : '-translate-x-full')}>
        <div className="flex h-14 items-center px-5"><Link to="/" aria-label={`${BRAND_NAME} home`}><Wordmark className="text-lg" /></Link></div>
        <div className="px-3 pb-2">
          <Link to="/employees/new" className="flex h-9 items-center justify-center gap-1.5 rounded-lg bg-brand text-sm font-medium text-white hover:bg-brand-strong dark:text-[#0c0a12]"><Sparkles className="size-4" aria-hidden />Hire an employee</Link>
        </div>
        <nav className="flex-1 overflow-y-auto px-3 pb-4" aria-label="Main">
          {NAV.map((sec, i) => (
            <div key={i} className="mt-3">
              {sec.group && <div className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-faint">{sec.group}</div>}
              {sec.items.map((it) => (
                <NavLink key={it.to} to={it.to} end={it.end} className={({ isActive }) => cx('flex items-center gap-2.5 rounded-lg px-2 py-1.5 text-[13.5px] [&_svg]:size-4', isActive ? 'bg-sidebar-accent font-medium text-ink [&_svg]:text-brand' : 'text-ink-2 hover:bg-sidebar-accent/70')}>
                  {it.icon}{it.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
      </aside>
      {open && <div className="fixed inset-0 z-20 bg-black/30 md:hidden" onClick={() => setOpen(false)} />}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-card/80 px-4 backdrop-blur">
          <button className="rounded p-1.5 hover:bg-accent md:hidden" onClick={() => setOpen(true)} aria-label="Open menu"><Menu className="size-5" /></button>
          <div className="min-w-0 truncate text-[13.5px] font-medium text-ink">{ws?.name ?? 'Workspace'}</div>
          <span className={cx('size-2 rounded-full', live ? 'bg-ok pulse-dot' : 'bg-faint')} title={live ? 'Live updates on' : 'Live updates reconnecting'} aria-label={live ? 'Live updates on' : 'Live updates reconnecting'} />
          <div className="ml-auto flex items-center gap-2">
            <Link to="/billing" className={cx('flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[13px] font-medium tabular-nums', lowCredits ? 'border-warn/40 bg-warn-soft text-warn' : 'border-border bg-card text-ink hover:bg-accent')} title="Credit balance (1 credit = ₹1)">
              <Coins className="size-4 text-gold" aria-hidden />{inr(ws?.credits_balance, 2)}
            </Link>
            {ws?.plan && <span className="hidden rounded-full bg-brand-soft px-2 py-0.5 text-[11.5px] font-medium text-brand sm:inline">{ws.plan}</span>}
            <button onClick={() => setTheme(nextTheme)} className="rounded-lg p-2 text-ink-2 hover:bg-accent" aria-label={`Theme: ${theme}. Switch to ${nextTheme}`} title={`Theme: ${theme}`}>{theme === 'light' ? <Sun className="size-4" /> : theme === 'dark' ? <Moon className="size-4" /> : <Monitor className="size-4" />}</button>
            <button onClick={signOut} className="rounded-lg p-2 text-ink-2 hover:bg-accent" aria-label="Sign out" title={me.data?.user.email}><LogOut className="size-4" /></button>
          </div>
        </header>
        <main id="main" className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-7xl px-4 py-6 md:px-8">
            {me.error ? <p role="alert" className="text-coral">Couldn't load your workspace. Refresh to try again.</p> : <Outlet />}
          </div>
        </main>
      </div>
    </div>
  )
}
