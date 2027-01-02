import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import {
  LayoutDashboard, Radio, Video, Camera as CameraIcon, Layers, Package,
  Activity, Bell, FileSpreadsheet, BarChart3,
  Clock3, Users, Settings, ShieldCheck, Database, BellRing,
  CircleHelp, UserCircle, LogOut, ChevronLeft, ChevronRight, ChevronDown, ChevronUp, Menu, Image as ImageIcon, FolderCog,
  Cpu, BookOpen, CalendarClock, ClipboardList, History, UserCheck, FileCheck2, KeyRound, ScanSearch, Wifi
} from 'lucide-react'
import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider, LiveProvider, useLive, useAuth, usePoll, api } from './api.jsx'
import { formatDateTime } from './time.js'
import { ConfirmDialog } from './components/common.jsx'
import { HeaderMetaContext, createHeaderMetaStore, useHeaderMeta } from './components/headerContext.jsx'
import Dashboard from './pages/Dashboard.jsx'
import GlobalLiveDashboardPage from './pages/GlobalLiveDashboard.jsx'
import VideoAnalysis from './pages/VideoAnalysis.jsx'
import ZoneSetup from './pages/ZoneSetup.jsx'
import Batches from './pages/Batches.jsx'
import DigitalDashboard from './pages/DigitalDashboard.jsx'
import ProcessMonitoring from './pages/ProcessMonitoring.jsx'
import Alerts from './pages/Alerts.jsx'
import AccountManagement from './pages/AccountManagement.jsx'
import UsersDashboard from './pages/Users.jsx'
import AdministrationSecurity from './pages/AdministrationSecurity.jsx'
import ActivityLog from './pages/ActivityLog.jsx'
import RecoveryRequests from './pages/RecoveryRequests.jsx'
import GlobalIdentityReviews from './pages/GlobalIdentityReviews.jsx'
import CameraManagement from './pages/CameraManagement.jsx'
import MachineConnection from './pages/MachineConnection.jsx'
import UserManual from './pages/UserManual.jsx'
import UserAdminLogs from './pages/UserAdminLogs.jsx'
import Reports from './pages/Reports.jsx'
import Shifts from './pages/Shifts.jsx'
import SystemSettings from './pages/SystemSettings.jsx'
import AuditLogs from './pages/AuditLogs.jsx'
import Backup from './pages/Backup.jsx'
import Notifications from './pages/Notifications.jsx'
import Help from './pages/Help.jsx'
import Profile from './pages/Profile.jsx'
import LiveConnection from './pages/LiveConnection.jsx'
import BasketImageCapture from './pages/BasketImageCapture.jsx'
import { LiveMonitoringStateProvider } from './liveMonitoringState.jsx'
import { usePageActivityTracking } from './activityTracker.js'

export const navigation = [
  {
    title: 'MAIN MENU',
    items: [
      { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
      { to: '/live', label: 'AI Process Dashboard', icon: Radio },
      { to: '/video', label: 'Video Analysis', icon: Video, roles: ['ADMIN', 'SUPER_ADMIN'] },
      { to: '/camera', label: 'Camera Management', icon: CameraIcon, roles: ['ADMIN', 'SUPER_ADMIN'] },
      { to: '/zones', label: 'Zone & Tank Setup', icon: Layers },
      { to: '/batches', label: 'Batch Management', icon: Package },
      { to: '/basket-evidence', label: 'Basket Image Capture', icon: ImageIcon },
      { to: '/notifications', label: 'Notification', icon: BellRing },
      { to: '/digital-dashboard', label: 'Digital Log Sheet', icon: FileSpreadsheet },
    ],
  },
  {
    title: 'MANAGEMENT',
    items: [
      { to: '/reports', label: 'Reports & Analytics', icon: BarChart3 },
      { to: '/administration', label: 'Administration & Security', icon: ShieldCheck, roles: ['ADMIN', 'SUPER_ADMIN'] },
      { to: '/settings', label: 'System Settings', icon: Settings, roles: ['SUPER_ADMIN'] },
    ],
  },
]

export const administrationItems = [
  { to: '/backup', label: 'Data Backup & Recovery', icon: Database, roles: ['SUPER_ADMIN'] },
]

const routePageMeta = {
  '/': { eyebrow: 'PRODUCTION CONTROL', title: 'RCPL GLOBAL LIVE', subtitle: 'Overview of production activity, batches and factory operations.', icon: LayoutDashboard },
  '/digital-dashboard': { eyebrow: 'OPERATIONS LOG', title: 'Digital Log Sheet', subtitle: 'View and maintain production operation records.', icon: FileSpreadsheet },
  '/live': { eyebrow: 'RCPL GLOBAL LIVE', title: 'AI Process Dashboard', subtitle: 'Real-time basket tracking, tank movement and production monitoring.', icon: Radio },
  '/camera': { eyebrow: 'SYSTEM HARDWARE', title: 'Camera Management', subtitle: 'Monitor and manage configured factory cameras.', icon: CameraIcon },
  '/machines': { eyebrow: 'INTEGRATIONS', title: 'Machine Connection', subtitle: 'Configure and monitor PLC and machine interface connections.', icon: Cpu },
  '/manual': { eyebrow: 'DOCUMENTATION', title: 'User Manual', subtitle: 'Browse system operating guides and standard procedures.', icon: BookOpen },
  '/video': { eyebrow: 'OFFLINE ANALYSIS', title: 'Video Analysis', subtitle: 'Analyse recorded production videos and review AI detection results.', icon: Video },
  '/zones': { eyebrow: 'CONFIGURATION', title: 'Zone & Tank Setup', subtitle: 'Configure tank zones, camera assignments and detection boundaries.', icon: Layers },
  '/batches': { eyebrow: 'PRODUCTION', title: 'Batch Management', subtitle: 'Create, manage and review production batches.', icon: Package },
  '/basket-evidence': { eyebrow: 'EVIDENCE', title: 'Basket Image Capture', subtitle: 'View and manage confirmed basket entry and exit image evidence.', icon: ImageIcon },
  '/process': { eyebrow: 'MONITORING', title: 'Process Monitoring', subtitle: 'Monitor basket movement, tank duration and process progress.', icon: Activity },
  '/alerts': { eyebrow: 'OPERATIONS', title: 'Alerts & Anomalies', subtitle: 'Review and manage production exceptions and system alerts.', icon: Bell },
  '/reports': { eyebrow: 'ANALYTICS', title: 'Reports & Analytics', subtitle: 'Review production reports and operational performance.', icon: BarChart3 },
  '/shifts': { eyebrow: 'WORKFORCE', title: 'Shift Management', subtitle: 'Configure factory shift schedules and production targets.', icon: CalendarClock },
  '/administration': { eyebrow: 'ADMINISTRATION & SECURITY', title: 'Administration & Security', subtitle: 'Manage users, admins, super admins, recovery requests, activity logs and audit reports.', icon: ShieldCheck },
  '/users': { eyebrow: 'ADMINISTRATION', title: 'User Management', subtitle: 'Manage application users and access permissions.', icon: Users },
  '/logs': { eyebrow: 'ADMINISTRATION', title: 'User & Admin Logs', subtitle: 'Review recorded user and administrator activity logs.', icon: ClipboardList },
  '/user-log': { eyebrow: 'ADMINISTRATION', title: 'User Log', subtitle: 'Monitor recorded activities performed by user accounts.', icon: History },
  '/admins': { eyebrow: 'SUPER ADMIN', title: 'Admin Management', subtitle: 'Create and manage administrator accounts across the system.', icon: UserCheck },
  '/admin-log': { eyebrow: 'SUPER ADMIN', title: 'Admin Log', subtitle: 'Monitor recorded activities performed by administrator accounts.', icon: FileCheck2 },
  '/recovery-requests': { eyebrow: 'SECURITY', title: 'Password Recovery Requests', subtitle: 'Review and process user password recovery requests.', icon: KeyRound },
  '/global-identity-reviews': { eyebrow: 'IDENTITY', title: 'Global Identity Reviews', subtitle: 'Resolve uncertain camera-to-basket associations without merging basket records.', icon: ScanSearch },
  '/settings': { eyebrow: 'SUPER ADMIN', title: 'System Settings', subtitle: 'Configure application and monitoring settings.', icon: Settings },
  '/audit': { eyebrow: 'SUPER ADMIN', title: 'Audit Logs', subtitle: 'Review recorded system and user activities.', icon: ShieldCheck },
  '/backup': { eyebrow: 'SUPER ADMIN', title: 'Data Backup & Recovery', subtitle: 'Manage backup and recovery operations.', icon: Database },
  '/notifications': { eyebrow: 'ALERTS', title: 'Notification Center', subtitle: 'View application notifications and alert updates.', icon: BellRing },
  '/connection': { eyebrow: 'DIAGNOSTICS', title: 'Live Connection', subtitle: 'Monitor application connectivity and service health diagnostics.', icon: Wifi },
  '/help': { eyebrow: 'SUPPORT', title: 'Help & Support', subtitle: 'Access application guidance and support information.', icon: CircleHelp },
  '/profile': { eyebrow: 'ACCOUNT', title: 'Profile', subtitle: "View and manage the authenticated user's profile.", icon: UserCircle },
}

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

export function Sidebar({ mobile = false, onNavigate, expanded = false, onToggleExpand }) {
  const { connected } = useLive()
  const { user, logout } = useAuth()
  const location = useLocation()
  const [unread] = usePoll(
    signal => api('/api/notifications/unread-count', { signal }),
    30000,
    [],
    'notifications:unread-count',
  )   // real unread count for the badge

  const hasRole = (item) => !item.roles || item.roles.includes(user?.role)

  const visibleNavigation = navigation.map((group) => ({
    ...group,
    items: group.items.filter(hasRole),
  })).filter((group) => group.items.length > 0)

  const visibleAdminItems = administrationItems.filter(hasRole)
  const isAdminRouteActive = visibleAdminItems.some((item) => location.pathname === item.to || location.pathname.startsWith(`${item.to}/`))
  const [adminOpen, setAdminOpen] = useState(isAdminRouteActive)
  const [logoutConfirmOpen, setLogoutConfirmOpen] = useState(false)

  useEffect(() => {
    if (isAdminRouteActive) setAdminOpen(true)
  }, [isAdminRouteActive])

  const handleAdminToggle = () => {
    if (!mobile && !expanded && onToggleExpand) {
      onToggleExpand()
      setAdminOpen(true)
      return
    }
    setAdminOpen((prev) => !prev)
  }

  const showLabels = mobile || expanded

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#101010] text-white">
      <style>{`
        /* RCPL INDUSTRIAL SIDEBAR (DEEP BLACK #101010 / WHITE #FFFFFF / RCPL ORANGE #FC5C02) */

        .rcpl-app .rcpl-sidebar {
          font-family: Arial, sans-serif !important;
          background: #101010 !important;
          color: #FFFFFF !important;
          border-right: 1px solid rgba(255, 255, 255, 0.12) !important;
          transition: width 0.16s ease !important;
        }

        .rcpl-app .rcpl-sidebar nav {
          padding: 14px 10px !important;
          gap: 16px !important;
          scrollbar-width: thin;
          scrollbar-color: #404040 #101010;
        }

        .rcpl-app .rcpl-sidebar nav section {
          margin-bottom: 4px;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-group-title {
          color: #A3A3A3 !important;
          font-family: Arial, sans-serif !important;
          font-size: 11px !important;
          font-weight: 700 !important;
          line-height: 1.4 !important;
          letter-spacing: .08em !important;
          padding: 0 10px !important;
          margin-bottom: 6px !important;
        }

        .rcpl-app .rcpl-sidebar nav section > div {
          display: flex !important;
          flex-direction: column !important;
          gap: 3px !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-link {
          box-sizing: border-box !important;
          display: flex !important;
          align-items: center !important;
          gap: 10px !important;
          width: 100% !important;
          min-height: 40px !important;
          height: auto !important;
          padding: 8px 10px !important;
          border: 1px solid transparent !important;
          border-radius: 8px !important;
          background: transparent !important;
          color: #FFFFFF !important;
          font-family: Arial, sans-serif !important;
          font-size: 13.5px !important;
          font-weight: 600 !important;
          line-height: 1.3 !important;
          text-align: left !important;
          white-space: normal !important;
          overflow-wrap: anywhere !important;
          transition: background-color 0.14s ease !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-link:hover {
          background: #292929 !important;
          border-color: rgba(255, 255, 255, 0.10) !important;
          color: #FFFFFF !important;
          transform: none !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-link-active,
        .rcpl-app .rcpl-sidebar .sidebar-link-active:hover {
          background: #FC5C02 !important;
          border-color: #FC5C02 !important;
          color: #FFFFFF !important;
          box-shadow: none !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-icon {
          display: inline-flex !important;
          align-items: center !important;
          justify-content: center !important;
          width: 20px !important;
          min-width: 20px !important;
          flex: 0 0 20px !important;
          color: #FFFFFF !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-icon svg {
          width: 18px !important;
          height: 18px !important;
          stroke-width: 1.9 !important;
          color: #FFFFFF !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-link-active .sidebar-icon,
        .rcpl-app .rcpl-sidebar .sidebar-link-active .sidebar-icon svg {
          color: #FFFFFF !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-label {
          min-width: 0 !important;
          font-family: Arial, sans-serif !important;
          font-size: 13.5px !important;
          font-weight: 600 !important;
          line-height: 1.3 !important;
          color: inherit !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-badge {
          flex: 0 0 auto !important;
          min-width: 22px !important;
          padding: 2px 7px !important;
          border-radius: 20px !important;
          background: #FC5C02 !important;
          color: #FFFFFF !important;
          font-size: 11px !important;
          line-height: 1.2 !important;
          text-align: center !important;
        }

        .rcpl-app .rcpl-sidebar .sidebar-link-active .rcpl-sidebar-badge {
          background: #101010 !important;
          color: #FFFFFF !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-sublink {
          padding-left: 14px !important;
          min-height: 36px !important;
          font-size: 13px !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-footer {
          padding: 12px 10px 14px !important;
          border-top: 1px solid rgba(255, 255, 255, 0.12) !important;
          background: #101010 !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-footer .sidebar-link {
          margin-top: 4px !important;
          min-height: 38px !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-brand {
          border-bottom: 1px solid rgba(255, 255, 255, 0.12) !important;
          background: #101010 !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-tagline {
          font-family: Arial, sans-serif !important;
          text-align: center !important;
          color: #A3A3A3 !important;
          font-size: 12px !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-tagline > div:first-child {
          color: #FFFFFF !important;
          font-size: 19px !important;
          font-weight: 800 !important;
          letter-spacing: .10em !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-toggle {
          border: 1px solid rgba(255, 255, 255, 0.18) !important;
          border-radius: 8px !important;
          background: #1C1C1C !important;
          color: #FFFFFF !important;
        }

        .rcpl-app .rcpl-sidebar .rcpl-sidebar-toggle:hover {
          background: #FC5C02 !important;
          border-color: #FC5C02 !important;
          color: #FFFFFF !important;
        }

        @media (min-width: 768px) {
          .rcpl-app .rcpl-sidebar-desktop:not(.is-expanded) .rcpl-sidebar-brand {
            overflow: hidden !important;
          }

          .rcpl-app .rcpl-sidebar-desktop:not(.is-expanded) nav {
            padding-right: 0 !important;
            padding-left: 0 !important;
          }

          .rcpl-app .rcpl-sidebar-desktop:not(.is-expanded) .rcpl-sidebar-group-title {
            display: none !important;
          }

          .rcpl-app .rcpl-sidebar-desktop:not(.is-expanded) .sidebar-link {
            justify-content: center !important;
            gap: 0 !important;
            width: auto !important;
            margin: 2px 8px !important;
            padding: 8px 0 !important;
            overflow: hidden !important;
          }

          .rcpl-app .rcpl-sidebar-desktop:not(.is-expanded) .sidebar-label,
          .rcpl-app .rcpl-sidebar-desktop:not(.is-expanded) .rcpl-sidebar-badge {
            display: none !important;
          }
        }

        @media (prefers-reduced-motion: reduce) {
          .rcpl-app .rcpl-sidebar,
          .rcpl-app .rcpl-sidebar .sidebar-link {
            transition: none !important;
          }
        }
      `}</style>
      <div className="rcpl-sidebar-brand px-4 pb-4 pt-5">
        {!mobile && (
          <button
            type="button"
            className="rcpl-sidebar-toggle"
            onClick={onToggleExpand}
            aria-label={expanded ? 'Collapse sidebar' : 'Expand sidebar'}
            aria-expanded={expanded}
            title={expanded ? 'Collapse sidebar' : 'Expand sidebar'}
          >
            {expanded ? <ChevronLeft size={18} /> : <ChevronRight size={18} />}
          </button>
        )}
        <div className="rcpl-sidebar-logo-wrap mb-3 flex w-full items-center justify-center">
          <img
            src="/roots-company-logo-removebg-preview.png"
            alt="Roots Industries"
            className="rcpl-sidebar-logo mx-auto h-auto w-[46%] max-w-none rounded-lg bg-white p-1.5 object-contain shadow-sm"
          />
        </div>

        {showLabels && (
          <div className="rcpl-sidebar-tagline">
            <div>RCPL</div>
            <div>Impregnation Control System</div>
          </div>
        )}
      </div>

      <nav className="sidebar-scroll flex-1 space-y-5 overflow-y-auto px-2.5 py-4" aria-label="Main navigation">
        {visibleNavigation.map((group) => (
          <section key={group.title}>
            {showLabels && (
              <h2 className="rcpl-sidebar-group-title mb-1.5 px-2.5 text-[11px] font-bold tracking-[0.08em] text-[#A3A3A3]">
                {group.title}
              </h2>
            )}
            <div className="space-y-1">
              {group.items.map((item) => {
                const Icon = item.icon
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    onClick={onNavigate}
                    title={!showLabels ? item.label : undefined}
                    className={({ isActive }) => `sidebar-link${isActive ? ' sidebar-link-active' : ''}`}
                  >
                    <span className="sidebar-icon" aria-hidden="true">
                      <Icon size={18} strokeWidth={1.9} />
                    </span>
                    <span className="sidebar-label flex-1">{item.label}</span>
                  </NavLink>
                )
              })}

              {group.title === 'MANAGEMENT' && visibleAdminItems.length > 0 && (
                <div className="pt-1">
                  <button
                    type="button"
                    onClick={handleAdminToggle}
                    aria-expanded={adminOpen}
                    title={!showLabels ? 'Administration' : undefined}
                    className={`sidebar-link${isAdminRouteActive && !adminOpen ? ' sidebar-link-active' : ''}`}
                  >
                    <span className="sidebar-icon" aria-hidden="true">
                      <FolderCog size={18} strokeWidth={1.9} />
                    </span>
                    <span className="sidebar-label flex-1">Administration</span>
                    {showLabels && (
                      <span className="sidebar-label text-[#A3A3A3]" aria-hidden="true">
                        {adminOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
                      </span>
                    )}
                  </button>

                  {adminOpen && showLabels && (
                    <div className="ml-3 mt-1 space-y-1 border-l border-white/15 pl-2" role="group" aria-label="Administration">
                      {visibleAdminItems.map((item) => {
                        const Icon = item.icon
                        return (
                          <NavLink
                            key={item.to}
                            to={item.to}
                            onClick={onNavigate}
                            className={({ isActive }) => `sidebar-link rcpl-sidebar-sublink${isActive ? ' sidebar-link-active' : ''}`}
                          >
                            <span className="sidebar-icon" aria-hidden="true">
                              <Icon size={16} strokeWidth={1.9} />
                            </span>
                            <span className="sidebar-label flex-1">{item.label}</span>
                            {item.to === '/notifications' && unread?.unread_count > 0 && (
                              <span className="rcpl-sidebar-badge" aria-label={`${unread.unread_count} unread`}>
                                {unread.unread_count > 99 ? '99+' : unread.unread_count}
                              </span>
                            )}
                          </NavLink>
                        )
                      })}
                    </div>
                  )}
                </div>
              )}
            </div>
          </section>
        ))}
      </nav>

      <div className="rcpl-sidebar-footer border-t border-white/10 p-3">
        <NavLink
          to="/connection"
          onClick={onNavigate}
          title={!showLabels ? `Live Connection (${connected ? 'Online' : 'Reconnecting'})` : undefined}
          className={({ isActive }) => `sidebar-link${isActive ? ' sidebar-link-active' : ''}`}
        >
          <span className="sidebar-icon" aria-hidden="true">
            <span className={`connection-dot ${connected ? 'connection-online' : 'connection-offline'}`} />
          </span>
          <span className="sidebar-label flex-1">{connected ? 'Live Connection' : 'Reconnecting...'}</span>
        </NavLink>

        <NavLink
          to="/profile"
          onClick={onNavigate}
          title={!showLabels ? 'Profile' : undefined}
          className={({ isActive }) => `sidebar-link${isActive ? ' sidebar-link-active' : ''}`}
        >
          <span className="sidebar-icon" aria-hidden="true"><UserCircle size={18} strokeWidth={1.9} /></span>
          <span className="sidebar-label">Profile</span>
        </NavLink>

        <NavLink
          to="/help"
          onClick={onNavigate}
          title={!showLabels ? 'Help & Support' : undefined}
          className={({ isActive }) => `sidebar-link${isActive ? ' sidebar-link-active' : ''}`}
        >
          <span className="sidebar-icon" aria-hidden="true"><CircleHelp size={18} strokeWidth={1.9} /></span>
          <span className="sidebar-label">Help & Support</span>
        </NavLink>

        <button
          type="button"
          onClick={() => setLogoutConfirmOpen(true)}
          title={!showLabels ? 'Logout' : undefined}
          className="sidebar-link w-full text-left"
        >
          <span className="sidebar-icon" aria-hidden="true"><LogOut size={18} strokeWidth={1.9} /></span>
          <span className="sidebar-label">Logout</span>
        </button>
      </div>

      <ConfirmDialog
        open={logoutConfirmOpen}
        title="Confirm Logout"
        confirmLabel="Logout"
        danger
        onCancel={() => setLogoutConfirmOpen(false)}
        onConfirm={() => {
          setLogoutConfirmOpen(false)
          logout()
        }}
      >
        End your current RCPL Impregnation Control System session and return to the sign-in screen?
      </ConfirmDialog>
    </div>
  )
}

export function GlobalHeaderClock() {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(timer)
  }, [])
  return (
    <span
      data-testid="global-header-clock"
      title="System Date & Time (Asia/Kolkata)"
      className="inline-flex h-7 items-center gap-1.5 rounded-md border border-white/10 bg-[#242424] px-2.5 font-mono text-xs font-medium text-neutral-300 tabular-nums"
    >
      <Clock3 size={12} className="text-[#FC5C02]" aria-hidden="true" />
      <span>{formatDateTime(now)}</span>
    </span>
  )
}

export function UnifiedGlobalHeader({ fallbackMeta, systemOnline, fullWidth = false, onOpenMobileMenu }) {
  const headerStore = useHeaderMeta()
  const pageHeaderMeta = useSyncExternalStore(
    headerStore.subscribe,
    headerStore.getSnapshot,
    () => null,
  )
  const PageIcon = pageHeaderMeta?.icon || fallbackMeta.icon || LayoutDashboard
  const activeMeta = {
    title: pageHeaderMeta?.title || fallbackMeta.title,
    subtitle: pageHeaderMeta?.subtitle !== undefined ? pageHeaderMeta.subtitle : fallbackMeta.subtitle,
    actions: pageHeaderMeta?.actions || null,
  }

  return (
    <div className={`mx-auto w-full pt-3 md:pt-4 print:hidden ${fullWidth ? 'max-w-none px-3' : 'max-w-[1700px] px-4 md:px-7'}`}>
      <div className="rcpl-topbar-frame">
        <header
          data-testid="unified-global-header"
          className="rcpl-topbar rounded-[11.5px] bg-[#171717] px-4 py-3 text-white md:px-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                className="mobile-menu-button !h-8 !w-8 !border-white/20 !bg-[#242424] !text-white hover:!bg-[#303030] md:hidden"
                onClick={onOpenMobileMenu}
                aria-label="Open navigation menu"
              >
                <Menu size={16} aria-hidden="true" />
              </button>
              <span
                data-testid="global-header-icon"
                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-[#FC5C02]/30 bg-[#222222] text-[#FC5C02]"
                aria-hidden="true"
              >
                <PageIcon size={18} strokeWidth={2} />
              </span>
              <div className="min-w-0">
                <h1 className="truncate text-base font-bold tracking-tight text-white md:text-lg">
                  {activeMeta.title}
                </h1>
                {activeMeta.subtitle && (
                  <p data-testid="global-header-description" className="mt-0.5 truncate text-xs text-neutral-400">
                    {activeMeta.subtitle}
                  </p>
                )}
              </div>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <span
                data-testid="global-system-status"
                className={`inline-flex h-7 items-center gap-1.5 rounded-md border px-2.5 text-xs font-semibold ${
                  systemOnline
                    ? 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300'
                    : 'border-rose-500/35 bg-rose-500/15 text-rose-300'
                }`}
              >
                <span className={`h-2 w-2 shrink-0 rounded-full ${systemOnline ? 'bg-emerald-400' : 'bg-rose-400'}`} />
                {systemOnline ? 'System Online' : 'Service Unavailable'}
              </span>
              <GlobalHeaderClock />
              {activeMeta.actions}
            </div>
          </div>
        </header>
      </div>
    </div>
  )
}

export function Shell() {
  useLive()
  const { user, loading, authError, retrySession } = useAuth()
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()
  const [health] = usePoll(signal => api('/api/health', { signal }), 15000, [], 'topbar:health')
  usePoll(signal => api('/api/notifications/unread-count', { signal }), 15000, [], 'topbar:unread')
  const headerStore = useMemo(() => createHeaderMetaStore(), [])
  const systemOnline = health?.status === 'ok'
  usePageActivityTracking(user, location.pathname, routePageMeta[location.pathname]?.title || location.pathname)

  const [sidebarExpanded, setSidebarExpanded] = useState(() => {
    try {
      return typeof window !== 'undefined' && window.localStorage?.getItem('rcpl.sidebar.expanded') === 'true'
    } catch {
      return false
    }
  })

  const toggleSidebarManually = () => {
    setSidebarExpanded((current) => {
      const next = !current
      try {
        if (typeof window !== 'undefined') window.localStorage?.setItem('rcpl.sidebar.expanded', String(next))
      } catch {}
      return next
    })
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
  const fallbackMeta = routePageMeta[location.pathname] || { eyebrow: 'RCPL MONITOR', title: 'RCPL Monitor', subtitle: '' }

  return (
    <HeaderMetaContext.Provider value={headerStore}>
    <div className={`rcpl-app min-h-screen rcpl-shell ${sidebarExpanded ? 'sidebar-expanded' : ''}`}>
      <aside
        className={`rcpl-sidebar rcpl-sidebar-desktop hidden min-h-screen w-[76px] shrink-0 text-slate-200 print:hidden md:sticky md:top-0 md:z-40 md:flex md:h-screen ${sidebarExpanded ? 'is-expanded' : ''}`}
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
        <UnifiedGlobalHeader
          fallbackMeta={fallbackMeta}
          systemOnline={systemOnline}
          fullWidth={location.pathname === '/process'}
          onOpenMobileMenu={() => setMobileOpen(true)}
        />

        <main className={`rcpl-main mx-auto min-h-[calc(100vh-84px)] w-full max-w-[1700px] px-4 pb-4 pt-3 md:px-7 md:pb-7 md:pt-4 print:p-0 ${location.pathname === '/process' ? 'rcpl-main-process' : ''}`}>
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
              <Route path="/method2" element={<Navigate to="/live" replace />} />
              <Route path="/batches" element={<Batches />} />
              <Route path="/basket-evidence" element={<BasketImageCapture />} />
              <Route path="/process" element={<Navigate to="/live" replace />} />
              <Route path="/alerts" element={<Navigate to="/notifications" replace />} />
              <Route path="/reports" element={<Reports />} />
              <Route path="/shifts" element={<Shifts />} />
              <Route path="/administration" element={<RoleGuard allowedRoles={["ADMIN", "SUPER_ADMIN"]}><AdministrationSecurity /></RoleGuard>} />
              <Route path="/users" element={<RoleGuard allowedRoles={["ADMIN", "SUPER_ADMIN"]}><UsersDashboard /></RoleGuard>} />
              <Route path="/logs" element={<RoleGuard allowedRoles={["ADMIN", "SUPER_ADMIN"]}><UserAdminLogs /></RoleGuard>} />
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
    </HeaderMetaContext.Provider>
  )
}

export default function App() {
  return <AuthProvider><LiveProvider><Shell /></LiveProvider></AuthProvider>
}











