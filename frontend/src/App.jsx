import { useEffect, useRef, useState } from 'react'
import {
  LayoutDashboard, Radio, Video, Camera as CameraIcon, Layers, Package,
  Activity, Bell, FileSpreadsheet, BarChart3,
  Clock3, Users, Settings, ShieldCheck, Database, BellRing,
  CircleHelp, UserCircle, LogOut, Cpu, BookOpen, ChevronLeft, ChevronRight, Menu
} from 'lucide-react'
import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider, LiveProvider, useLive, useAuth, usePoll, api } from './api.jsx'
import Dashboard from './pages/Dashboard.jsx'
import GlobalLiveDashboardPage from './pages/GlobalLiveDashboard.jsx'
import VideoAnalysis from './pages/VideoAnalysis.jsx'
import ZoneSetup from './pages/ZoneSetup.jsx'
import Batches from './pages/Batches.jsx'
import DigitalDashboard from './pages/DigitalDashboard.jsx'
import ProcessMonitoring from './pages/ProcessMonitoring.jsx'
import Alerts from './pages/Alerts.jsx'
import AccountManagement from './pages/AccountManagement.jsx'
import ActivityLog from './pages/ActivityLog.jsx'
import RecoveryRequests from './pages/RecoveryRequests.jsx'
import GlobalIdentityReviews from './pages/GlobalIdentityReviews.jsx'
import CameraManagement from './pages/CameraManagement.jsx'
import MachineConnection from './pages/MachineConnection.jsx'
import UserManual from './pages/UserManual.jsx'
import Reports from './pages/Reports.jsx'
import Shifts from './pages/Shifts.jsx'
import SystemSettings from './pages/SystemSettings.jsx'
import AuditLogs from './pages/AuditLogs.jsx'
import Backup from './pages/Backup.jsx'
import Notifications from './pages/Notifications.jsx'
import Help from './pages/Help.jsx'
import Profile from './pages/Profile.jsx'
import LiveConnection from './pages/LiveConnection.jsx'
import { LiveMonitoringStateProvider } from './liveMonitoringState.jsx'

const navigation = [
  {
    title: 'MAIN MENU',
    items: [
      { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
      { to: '/live', label: 'AI Process Dashboard', icon: Radio },
      { to: '/video', label: 'Video Analysis', icon: Video },
      { to: '/camera', label: 'Camera Management', icon: CameraIcon },
      { to: '/machines', label: 'Machine Connection', icon: Cpu },
      { to: '/zones', label: 'Zone & Tank Setup', icon: Layers },
      { to: '/batches', label: 'Batch Management', icon: Package },
      { to: '/process', label: 'Process Monitoring', icon: Activity },
      { to: '/alerts', label: 'Alerts & Anomalies', icon: Bell },
      { to: '/digital-dashboard', label: 'Digital Log Sheet', icon: FileSpreadsheet },
    ],
  },
  {
    title: 'ANALYTICS & MANAGEMENT',
    items: [
      { to: '/reports', label: 'Reports & Analytics', icon: BarChart3 },
      { to: '/shifts', label: 'Shift Management', icon: Clock3 },
      { to: '/users', label: 'User Management', icon: Users },
      { to: '/user-log', label: 'User Log', icon: Clock3 },
      { to: '/global-identity-reviews', label: 'Global Identity Reviews', icon: ShieldCheck },
      { to: '/admins', label: 'Admin Management', icon: Users },
      { to: '/admin-log', label: 'Admin Log', icon: ShieldCheck },
      { to: '/recovery-requests', label: 'Password Recovery Requests', icon: ShieldCheck },
      { to: '/settings', label: 'System Settings', icon: Settings },
      { to: '/audit', label: 'Audit Logs', icon: ShieldCheck },
      { to: '/backup', label: 'Data Backup & Recovery', icon: Database },
      { to: '/notifications', label: 'Notification Center', icon: BellRing },
      { to: '/manual', label: 'User Manual', icon: BookOpen },
      { to: '/help', label: 'Help & Support', icon: CircleHelp },
      { to: '/connection', label: 'Live Connection', icon: Radio },
    ],
  },
]

const pageTitles = Object.fromEntries(
  navigation.flatMap((group) => group.items.map(({ to, label }) => [to, label])),
)
pageTitles['/profile'] = 'Profile'
pageTitles['/global-identity-reviews'] = 'Global Identity Reviews'

function LoginPage() {
  const { login } = useAuth()
  const loginInFlight = useRef(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [recoveryOpen, setRecoveryOpen] = useState(false)
  const [recoveryUsername, setRecoveryUsername] = useState('')
  const [recoverySubmitting, setRecoverySubmitting] = useState(false)
  const [recoveryMessage, setRecoveryMessage] = useState('')
  const [recoveryError, setRecoveryError] = useState('')

  async function handleSubmit(event) {
    event.preventDefault()
    if (loginInFlight.current) return
    loginInFlight.current = true
    setError('')
    setSubmitting(true)
    try {
      await login(username.trim(), password)
    } catch (err) {
      if (err?.code === 'REQUEST_TIMEOUT' || err?.name === 'TimeoutError') {
        setError('The RCPL server did not respond in time. Verify the service is running and try again.')
      } else if (err?.status === 429) {
        setError(err?.message || 'Too many sign-in attempts. Please wait briefly and retry.')
      } else if ([502, 503, 504].includes(err?.status)) {
        setError('RCPL service is temporarily unavailable. Please try again shortly.')
      } else if (err?.status === 401) {
        setError(err?.message || 'Invalid username or password.')
      } else if (err?.name === 'NetworkError' || err?.name === 'TypeError') {
        setError('Unable to reach the RCPL service. Check the connection and try again.')
      } else {
        setError(err?.message || 'Login failed. Check your username and password.')
      }
    } finally {
      loginInFlight.current = false
      setSubmitting(false)
    }
  }

  async function handleRecoverySubmit(event) {
    event.preventDefault()
    setRecoveryError('')
    setRecoveryMessage('')
    setRecoverySubmitting(true)

    try {
      const result = await api('/api/auth/recovery/requests', {
        json: { username: recoveryUsername.trim() },
      })
      setRecoveryMessage(result.message || 'If the account is eligible, the recovery request has been recorded.')
    } catch (err) {
      setRecoveryError(err?.message || 'Unable to submit the recovery request. Please try again.')
    } finally {
      setRecoverySubmitting(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-white px-4 py-10">
      <div className="w-full max-w-md">
        <div className="mb-7 text-center">
          <img src="/roots-company-logo-removebg-preview.png" alt="Roots Industries" className="mx-auto mb-4 h-20 w-auto object-contain" />
          <h1 className="mt-2 text-2xl font-bold tracking-wide text-slate-900">RCPL</h1>
          <p className="mt-2 text-sm text-slate-500">Impregnation Control System</p>
        </div>

        <div className="card rounded-xl border border-slate-200 bg-white p-6 shadow-lg sm:p-8">
          <h2 className="text-xl font-bold text-slate-900">Sign in</h2>
          <p className="mt-1 text-sm text-slate-500">Login to access the plant monitoring system.</p>

          <form className="mt-6 space-y-5" onSubmit={handleSubmit}>
            <div>
              <label className="label" htmlFor="login-username">Username</label>
              <input
                id="login-username"
                className="input mt-1 w-full"
                type="text"
                autoComplete="username"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                placeholder="Enter username"
                required
                disabled={submitting}
              />
            </div>

            <div>
              <label className="label" htmlFor="login-password">Password</label>
              <input
                id="login-password"
                className="input mt-1 w-full"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder="Enter password"
                required
                disabled={submitting}
              />
            </div>

            {error && (
              <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                {error}
              </div>
            )}

            <button
              type="submit"
              className="btn btn-primary w-full justify-center"
              disabled={submitting || !username.trim() || !password}
            >
              {submitting ? 'Signing in...' : 'Sign in'}
            </button>
          </form>

          <div className="mt-4 text-center">
            <button
              type="button"
              className="text-sm font-medium text-amber-700 hover:text-amber-800"
              onClick={() => {
                setRecoveryOpen((open) => !open)
                setRecoveryMessage('')
                setRecoveryError('')
                setRecoveryUsername(username.trim())
              }}
            >
              {recoveryOpen ? 'Close password recovery' : 'Forgot Password?'}
            </button>
          </div>

          {recoveryOpen && (
            <form className="mt-5 space-y-3 border-t border-slate-200 pt-5" onSubmit={handleRecoverySubmit}>
              <div>
                <h3 className="text-base font-semibold text-slate-900">Password Recovery Request</h3>
                <p className="mt-1 text-sm leading-5 text-slate-500">
                  Enter your account username. Your request will be sent to the appropriate system administrator for verification.
                </p>
              </div>

              <div>
                <label className="label" htmlFor="recovery-username">Username</label>
                <input
                  id="recovery-username"
                  className="input mt-1 w-full"
                  type="text"
                  autoComplete="username"
                  value={recoveryUsername}
                  onChange={(event) => setRecoveryUsername(event.target.value)}
                  placeholder="Enter your username"
                  minLength={1}
                  maxLength={80}
                  required
                  disabled={recoverySubmitting}
                />
              </div>

              {recoveryMessage && (
                <div role="status" className="rounded-lg border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-800">
                  {recoveryMessage}
                </div>
              )}

              {recoveryError && (
                <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                  {recoveryError}
                </div>
              )}

              <button
                type="submit"
                className="btn btn-primary w-full justify-center"
                disabled={recoverySubmitting || !recoveryUsername.trim()}
              >
                {recoverySubmitting ? 'Submitting request...' : 'Submit Recovery Request'}
              </button>
            </form>
          )}
        </div>

        <p className="mt-5 text-center text-xs text-slate-400">Authorized personnel only</p>
      </div>
    </div>
  )
}

function RoleGuard({ allowedRoles, children }) {
  const { user } = useAuth()

  if (!user || !allowedRoles.includes(user.role)) {
    return <Navigate to="/" replace />
  }

  return children
}

function Sidebar({ mobile = false, onNavigate, expanded = false, onToggleExpand }) {
  const { connected } = useLive()
  const { user, logout } = useAuth()
  const [unread] = usePoll(
    signal => api('/api/notifications/unread-count', { signal }),
    30000,
    [],
    'notifications:unread-count',
  )   // real unread count for the badge

  const visibleNavigation = navigation.map((group) => ({
    ...group,
    items: group.items.filter((item) => {
      if (item.to === '/video') {
        return ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)
      }
      if (item.to === '/machines') {
        return ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)
      }
      if (item.to === '/camera') {
        return ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)
      }
      if (item.to === '/recovery-requests') {
        return ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)
      }
      if (item.to === '/global-identity-reviews') {
        return ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)
      }
      if (item.to === '/users' || item.to === '/user-log') {
        return ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)
      }
      if (item.to === '/admins' || item.to === '/admin-log' || item.to === '/settings' || item.to === '/audit' || item.to === '/backup') {
        return user?.role === 'SUPER_ADMIN'
      }
      return true
    }),
  })).filter((group) => group.items.length > 0)

  return (
    <div className="flex h-full min-h-0 flex-col">
      <style>{`
        /* RCPL V11 COMPLETE SIDEBAR PROFESSIONAL DESIGN */

        .rcpl-app .rcpl-sidebar {
          font-family: Arial, sans-serif !important;
          background: #000000 !important;
          color: #FFFFFF !important;
        }

        .rcpl-app .rcpl-sidebar nav {
          padding: 18px 12px !important;
          gap: 22px !important;
          scrollbar-width: thin;
          scrollbar-color: #7C6B51 #171717;
        }

        .rcpl-app .rcpl-sidebar nav section {
          margin-bottom: 5px;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-group-title {
          color: #E2CEAE !important;
          font-family: Arial, sans-serif !important;
          font-size: 11px !important;
          font-weight: 700 !important;
          line-height: 1.4 !important;
          letter-spacing: .10em !important;
          padding: 0 12px !important;
          margin-bottom: 10px !important;
        }

        .rcpl-app .rcpl-sidebar nav section > div {
          display: flex !important;
          flex-direction: column !important;
          gap: 5px !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-link {
          box-sizing: border-box !important;
          display: flex !important;
          align-items: center !important;
          gap: 11px !important;
          width: 100% !important;
          min-height: 46px !important;
          height: auto !important;
          padding: 10px 12px !important;
          border: 1px solid transparent !important;
          border-radius: 10px !important;
          background: transparent !important;
          color: #F5F5F5 !important;
          font-family: Arial, sans-serif !important;
          font-size: 14px !important;
          font-weight: 600 !important;
          line-height: 1.35 !important;
          text-align: left !important;
          white-space: normal !important;
          overflow-wrap: anywhere !important;
          transition: background .18s ease, border-color .18s ease,
                      color .18s ease, transform .18s ease !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-link:hover {
          background: rgba(252, 92, 2, .14) !important;
          border-color: rgba(252, 92, 2, .45) !important;
          color: #FFFFFF !important;
          transform: translateX(2px);
        }

        .rcpl-app .rcpl-sidebar .sidebar-link-active,
        .rcpl-app .rcpl-sidebar .sidebar-link-active:hover {
          background: #FC5C02 !important;
          border-color: #FC5C02 !important;
          color: #FFFFFF !important;
          box-shadow: 0 4px 13px rgba(252, 92, 2, .24) !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-icon {
          display: inline-flex !important;
          align-items: center !important;
          justify-content: center !important;
          width: 22px !important;
          min-width: 22px !important;
          flex: 0 0 22px !important;
          color: #E2CEAE !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-icon svg {
          width: 19px !important;
          height: 19px !important;
          stroke-width: 1.9 !important;
          color: inherit !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-link-active .sidebar-icon {
          color: #FFFFFF !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-label {
          min-width: 0 !important;
          font-family: Arial, sans-serif !important;
          font-size: 14px !important;
          font-weight: 600 !important;
          line-height: 1.35 !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-link > span[aria-label] {
          flex: 0 0 auto !important;
          min-width: 23px !important;
          padding: 3px 7px !important;
          border-radius: 20px !important;
          background: #FC5C02 !important;
          color: #FFFFFF !important;
          font-size: 11px !important;
          line-height: 1.2 !important;
          text-align: center !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-footer {
          padding: 14px 12px 18px !important;
          border-top: 1px solid rgba(226, 206, 174, .22) !important;
          background: #080808 !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-footer > div {
          min-height: 32px !important;
          gap: 10px !important;
          padding: 4px 10px !important;
          color: #E2CEAE !important;
          font-family: Arial, sans-serif !important;
          font-size: 12px !important;
          font-weight: 600 !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-footer .sidebar-link {
          margin-top: 7px !important;
          min-height: 44px !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-brand {
          border-bottom: 1px solid rgba(226, 206, 174, .22) !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-tagline {
          font-family: Arial, sans-serif !important;
          color: #FFFFFF !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-tagline > div:first-child {
          color: #FC5C02 !important;
          font-size: 19px !important;
          font-weight: 800 !important;
          letter-spacing: .12em !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-toggle {
          border: 1px solid rgba(252, 92, 2, .55) !important;
          border-radius: 9px !important;
          background: #171717 !important;
          color: #FFFFFF !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-toggle:hover {
          background: #FC5C02 !important;
          color: #FFFFFF !important;
        }

        @media (max-width: 767px) {
          .rcpl-app .rcpl-sidebar nav {
            padding: 18px 12px !important;
          }

          .rcpl-app .rcpl-sidebar .sidebar-link {
            min-height: 46px !important;
            font-size: 14px !important;
          }
        }

        @media (min-width: 768px) {
          .rcpl-app .rcpl-sidebar-desktop:not(.is-expanded) .rcpl-sidebar-brand {
            overflow: hidden !important;
          }

          .rcpl-app .rcpl-sidebar-desktop:not(.is-expanded) nav {
            padding-right: 0 !important;
            padding-left: 0 !important;
          }

          .rcpl-app .rcpl-sidebar-desktop:not(.is-expanded) .sidebar-link {
            justify-content: center !important;
            gap: 0 !important;
            width: auto !important;
            margin: 3px 8px !important;
            padding: 9px 0 !important;
            overflow: hidden !important;
          }

          .rcpl-app .rcpl-sidebar-desktop:not(.is-expanded) .rcpl-sidebar-footer > div {
            justify-content: center !important;
            gap: 0 !important;
            padding: 8px 0 !important;
          }
        }

        @media (prefers-reduced-motion: reduce) {
          .rcpl-app .rcpl-sidebar .sidebar-link {
            transition: none !important;
          }
        }

        /* END RCPL V11 COMPLETE SIDEBAR PROFESSIONAL DESIGN */
      `}</style>
      <div className="rcpl-sidebar-brand border-b border-white/10 px-5 pb-5 pt-6">
        {!mobile && (
          <button
            type="button"
            className="rcpl-sidebar-toggle"
            onClick={onToggleExpand}
            aria-label={expanded ? "Collapse sidebar" : "Expand sidebar"}
            aria-expanded={expanded}
            title={expanded ? "Collapse sidebar" : "Expand sidebar"}
          >
            {expanded ? <ChevronLeft size={18} /> : <ChevronRight size={18} />}
          </button>
        )}
        <div className="rcpl-sidebar-logo-wrap mb-4 flex w-full items-center justify-center">
          <img
            src="/roots-company-logo-removebg-preview.png"
            alt="Roots Industries"
            className="rcpl-sidebar-logo h-auto w-[50%] max-w-none object-contain mx-auto"
          />
        </div>
        
        {(mobile || expanded) && (
          <div className="rcpl-sidebar-tagline"><div>RCPL</div><div>Impregnation Control System</div></div>
        )}
      </div>
      <nav className="sidebar-scroll flex-1 space-y-6 overflow-y-auto px-3 py-5" aria-label="Main navigation">
        {visibleNavigation.map((group) => (
          <section key={group.title}>
            <h2 className="rcpl-sidebar-group-title mb-2 px-3 text-[10px] font-bold tracking-[0.16em] text-slate-500">{group.title}</h2>
            <div className="space-y-1">
              {group.items.map((item) => {
                const Icon = item.icon
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    onClick={onNavigate}
                    title={!mobile && !expanded ? item.label : undefined}
                    className={({ isActive }) => `sidebar-link${isActive ? ' sidebar-link-active' : ''}`}
                  >
                    <span className="sidebar-icon" aria-hidden="true">
                      <Icon size={18} strokeWidth={2} className="h-[18px] w-[18px] shrink-0 text-slate-300" />
                    </span>
                    <span className="sidebar-label flex-1">{item.label}</span>
                    {item.to === '/notifications' && unread?.unread_count > 0 && (
                      <span className="sidebar-label rounded-full bg-rose-500 px-1.5 text-[10px] font-bold text-white" aria-label={`${unread.unread_count} unread`}>{unread.unread_count > 99 ? '99+' : unread.unread_count}</span>
                    )}
                  </NavLink>
                )
              })}
            </div>
          </section>
        ))}
      </nav>

      <div className="rcpl-sidebar-footer border-t border-white/10 p-4">
        <div className="flex items-center gap-2 px-2 text-xs text-slate-300" aria-live="polite">
          <span className={`connection-dot ${connected ? 'connection-online' : 'connection-offline'}`} />
          <span className="sidebar-label">{connected ? 'Live connection' : 'Reconnecting...'}</span>
        </div>
        <NavLink to="/profile" onClick={onNavigate} title={!mobile && !expanded ? 'Profile' : undefined} className="sidebar-link mt-3">
          <span className="sidebar-icon flex items-center justify-center" aria-hidden="true"><UserCircle size={18} strokeWidth={1.8} /></span><span className="sidebar-label">Profile</span>
        </NavLink>
        <button type="button" onClick={logout} title={!mobile && !expanded ? 'Logout' : undefined} className="sidebar-link w-full text-left">
          <span className="sidebar-icon flex items-center justify-center" aria-hidden="true"><LogOut size={18} strokeWidth={1.8} /></span><span className="sidebar-label">Logout</span>
        </button>
      </div>
    </div>
  )
}

function Shell() {
  const { connected } = useLive()
  const { user, loading, authError, retrySession } = useAuth()
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()

  const [sidebarExpanded, setSidebarExpanded] = useState(false)

  const toggleSidebarManually = () => {
    setSidebarExpanded((current) => !current)
  }
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-white">
        <div className="text-center">
          <div className="mx-auto h-9 w-9 animate-spin rounded-full border-4 border-slate-200 border-t-amber-500" />
          <p className="mt-3 text-sm text-slate-500">Checking login session...</p>
        </div>
      </div>
    )
  }

  if (!user && authError) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-white px-4">
        <div className="max-w-md text-center">
          <p role="alert" className="text-sm text-red-700">
            Unable to verify the login session: {authError}
          </p>
          <button type="button" className="btn btn-primary mt-4" onClick={retrySession}>
            Retry
          </button>
        </div>
      </div>
    )
  }

  if (!user) return <LoginPage />
  const currentTitle = pageTitles[location.pathname] || 'RCPL Monitor'

  return (
    <div className={`rcpl-app min-h-screen rcpl-shell ${sidebarExpanded ? 'sidebar-expanded' : ''}`}>
      <aside
        className={`rcpl-sidebar rcpl-sidebar-desktop hidden min-h-screen w-[76px] shrink-0 text-slate-200 print:hidden md:sticky md:top-0 md:flex md:h-screen ${sidebarExpanded ? 'is-expanded' : ''}`}
        aria-label="Desktop navigation"
      >
        <Sidebar
          expanded={sidebarExpanded}
          onToggleExpand={toggleSidebarManually}
        />
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 md:hidden" onClick={() => setMobileOpen(false)}>
          <aside
            className="h-full w-[290px] max-w-[85vw] overflow-hidden rcpl-sidebar text-slate-200 shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <Sidebar mobile onNavigate={() => setMobileOpen(false)} />
          </aside>
        </div>
      )}

      <div className="min-w-0 flex-1">
        <header className="rcpl-topbar sticky top-0 z-30 flex h-[56px] items-center justify-between border-b border-slate-200 bg-white/95 px-4 backdrop-blur md:px-7 print:hidden">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              className="mobile-menu-button md:hidden"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              aria-expanded={mobileOpen}
            >
              <Menu size={18} aria-hidden="true" />
            </button>
            <div className="min-w-0">
              <div className="truncate text-[10px] font-semibold tracking-[0.14em] text-slate-400">RCPL INDUSTRIAL MONITOR</div>
              <div className="truncate text-sm font-semibold text-slate-800 md:text-base">{currentTitle}</div>
            </div>
          </div>
          <div className="ml-3 flex shrink-0 items-center gap-3 text-xs text-slate-500">
            <span className="hidden items-center gap-2 sm:flex">
              <span className={`connection-dot ${connected ? 'connection-online' : 'connection-offline'}`} />
              {connected ? 'System connected' : 'Reconnecting'}
            </span>
            <span className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 font-medium text-slate-600">Plant Monitoring</span>
          </div>
        </header>

        <main className={`rcpl-main mx-auto min-h-[calc(100vh-56px)] w-full max-w-[1700px] p-4 md:p-7 print:p-0 ${location.pathname === '/process' ? 'rcpl-main-process' : ''}`}>
          <LiveMonitoringStateProvider>
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/digital-dashboard" element={<DigitalDashboard />} />
              <Route path="/live" element={<GlobalLiveDashboardPage />} />
              <Route path="/camera" element={<RoleGuard allowedRoles={["ADMIN", "SUPER_ADMIN"]}><CameraManagement /></RoleGuard>} />
              <Route path="/machines" element={<RoleGuard allowedRoles={["ADMIN", "SUPER_ADMIN"]}><MachineConnection /></RoleGuard>} />
              <Route path="/manual" element={<UserManual />} />
              <Route path="/video" element={<RoleGuard allowedRoles={["ADMIN", "SUPER_ADMIN"]}><VideoAnalysis /></RoleGuard>} />
              <Route path="/zones" element={<ZoneSetup />} />
              <Route path="/batches" element={<Batches />} />
              <Route path="/process" element={<ProcessMonitoring />} />
              <Route path="/alerts" element={<Alerts />} />
              <Route path="/reports" element={<Reports />} />
              <Route path="/shifts" element={<Shifts />} />
              <Route path="/users" element={<RoleGuard allowedRoles={["ADMIN", "SUPER_ADMIN"]}><AccountManagement endpoint="/api/users/" accountRole="USER" title="User Management" description="Manage user accounts according to your account role and permissions." accessLabel="ADMIN / SUPER ADMIN ACCESS" /></RoleGuard>} />
              <Route path="/user-log" element={<RoleGuard allowedRoles={["ADMIN", "SUPER_ADMIN"]}><ActivityLog endpoint="/api/logs/users" title="User Log" description="Monitor recorded activities performed by user accounts." accessLabel="ADMIN / SUPER ADMIN ACCESS" /></RoleGuard>} />
              <Route path="/admins" element={<RoleGuard allowedRoles={["SUPER_ADMIN"]}><AccountManagement endpoint="/api/admins/" accountRole="ADMIN" title="Admin Management" description="Create and manage Admin accounts across the system." accessLabel="SUPER ADMIN ACCESS" /></RoleGuard>} />
              <Route path="/admin-log" element={<RoleGuard allowedRoles={["SUPER_ADMIN"]}><ActivityLog endpoint="/api/logs/admins" title="Admin Log" description="Monitor recorded activities performed by Admin accounts." accessLabel="SUPER ADMIN ACCESS" /></RoleGuard>} />
              <Route path="/recovery-requests" element={<RoleGuard allowedRoles={["ADMIN", "SUPER_ADMIN"]}><RecoveryRequests /></RoleGuard>} />
              <Route path="/global-identity-reviews" element={<RoleGuard allowedRoles={["ADMIN", "SUPER_ADMIN"]}><GlobalIdentityReviews /></RoleGuard>} />
              <Route path="/settings" element={<RoleGuard allowedRoles={["SUPER_ADMIN"]}><SystemSettings /></RoleGuard>} />
              <Route path="/audit" element={<RoleGuard allowedRoles={["SUPER_ADMIN"]}><AuditLogs /></RoleGuard>} />
              <Route path="/backup" element={<RoleGuard allowedRoles={["SUPER_ADMIN"]}><Backup /></RoleGuard>} />
              <Route path="/notifications" element={<Notifications />} />
              <Route path="/connection" element={<LiveConnection />} />
              <Route path="/help" element={<Help />} />
              <Route path="/profile" element={<Profile />} />
              <Route path="*" element={<Dashboard />} />
            </Routes>
          </LiveMonitoringStateProvider>
        </main>
      </div>
    </div>
  )
}

export default function App() {
  return <AuthProvider><LiveProvider><Shell /></LiveProvider></AuthProvider>
}











