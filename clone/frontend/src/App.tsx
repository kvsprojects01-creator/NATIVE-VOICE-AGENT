import { lazy, Suspense, useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import Shell, { BootLoader } from './components/Shell'
import { Spinner } from './components/ui'
import { restoreSession, tokens } from './lib/auth'
import Auth from './pages/Auth'

const Home = lazy(() => import('./pages/Home'))
const Employees = lazy(() => import('./pages/Employees'))
const Hire = lazy(() => import('./pages/Hire'))
const EmployeeDetail = lazy(() => import('./pages/EmployeeDetail'))
const Campaigns = lazy(() => import('./pages/Campaigns'))
const CampaignNew = lazy(() => import('./pages/CampaignNew'))
const CampaignDetail = lazy(() => import('./pages/CampaignDetail'))
const Conversations = lazy(() => import('./pages/Conversations'))
const Leads = lazy(() => import('./pages/Leads'))
const Instant = lazy(() => import('./pages/Instant'))
const Inbound = lazy(() => import('./pages/Inbound'))
const Numbers = lazy(() => import('./pages/Numbers'))
const Performance = lazy(() => import('./pages/Performance'))
const Billing = lazy(() => import('./pages/Billing'))
const Developers = lazy(() => import('./pages/Developers'))
const Help = lazy(() => import('./pages/Help'))
const Settings = lazy(() => import('./pages/Settings'))

/** null while the session is being restored from the refresh cookie on page load. */
function useSignedIn(): boolean | null {
  const [signedIn, set] = useState<boolean | null>(() => (tokens.access ? true : null))
  useEffect(() => {
    const h = () => set(!!tokens.access)
    window.addEventListener('auth-change', h)
    restoreSession().then(h)
    return () => window.removeEventListener('auth-change', h)
  }, [])
  return signedIn
}

export default function App() {
  const signedIn = useSignedIn()
  const loc = useLocation()

  if (signedIn === null) return <BootLoader />
  if (!signedIn) {
    return (
      <Routes>
        <Route path="/login" element={<Auth mode="login" />} />
        <Route path="/signup" element={<Auth mode="signup" />} />
        <Route path="*" element={<Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />} />
      </Routes>
    )
  }

  return (
    <Suspense fallback={<BootLoader />}>
      <Routes>
        <Route path="/login" element={<Navigate to={(loc.state as { from?: string } | null)?.from ?? '/'} replace />} />
        <Route path="/signup" element={<Navigate to="/" replace />} />
        <Route element={<Shell />}>
          {[
            ['/', <Home />], ['/employees', <Employees />], ['/employees/new', <Hire />], ['/employees/:id/:tab?', <EmployeeDetail />],
            ['/campaigns', <Campaigns />], ['/campaigns/new', <CampaignNew />], ['/campaigns/:id', <CampaignDetail />],
            ['/conversations', <Conversations />], ['/leads', <Leads />], ['/instant/:tab?', <Instant />], ['/inbound/:tab?', <Inbound />],
            ['/numbers/:tab?', <Numbers />], ['/performance', <Performance />], ['/billing/:tab?', <Billing />],
            ['/developers', <Developers />], ['/help', <Help />], ['/settings', <Settings />],
          ].map(([path, el]) => (
            <Route key={path as string} path={path as string} element={<Suspense fallback={<Spinner />}>{el}</Suspense>} />
          ))}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </Suspense>
  )
}
