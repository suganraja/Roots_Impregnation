import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Activity, AlertTriangle, Bell, CheckCircle2, Clock3, Copy,
  Download, Edit3, Eye, EyeOff, FileSpreadsheet, KeyRound, Lock, LogOut,
  RefreshCw, Search, ShieldAlert, Unlock, UserCheck, UserPlus,
  Users as UsersIcon, UserX, X,
} from 'lucide-react'
import { api } from '../api.jsx'
import { formatIST } from '../time.js'

const TABS = [
  { id: 'overview', label: 'Overview & Accounts', icon: UsersIcon },
  { id: 'create', label: 'Create User', icon: UserPlus },
  { id: 'security', label: 'Security Centre', icon: ShieldAlert },
  { id: 'audit', label: 'Activity Log', icon: Activity },
  { id: 'reports', label: 'Reports & Exports', icon: FileSpreadsheet },
]

const PROFILE_TABS = [
  { id: 'profile', label: 'Profile Information' },
  { id: 'account', label: 'Account Information' },
  { id: 'security', label: 'Security Information' },
  { id: 'history', label: 'Account Change History' },
]

const REPORTS = [
  { id: 'all', title: 'Complete User List Report', desc: 'All managed USER accounts with full metadata.' },
  { id: 'active', title: 'Active User Report', desc: 'Currently active and unlocked accounts.' },
  { id: 'inactive', title: 'Inactive User Report', desc: 'Deactivated accounts preserved for audit history.' },
  { id: 'locked', title: 'Locked User Report', desc: 'Accounts locked due to security policies.' },
  { id: 'departments', title: 'Department-wise User Report', desc: 'User counts grouped by department.' },
  { id: 'created', title: 'Account Creation Report', desc: 'Filtered by account creation date range.' },
  { id: 'expiring', title: 'Account Expiry Report', desc: 'Accounts with configured expiry dates.' },
  { id: 'activity', title: 'User Activity Report', desc: 'Authentication and account change events.' },
]

const inputCls = 'w-full rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] px-3 py-2 text-xs text-[#171717] placeholder-[#737373] outline-none transition focus:border-[#F97316] focus:ring-2 focus:ring-[#F97316]/20'
const selectCls = 'rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] px-3 py-2 text-xs text-[#171717] outline-none transition focus:border-[#F97316] focus:ring-2 focus:ring-[#F97316]/20'
const primaryBtn = 'inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#F97316] px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-[#EA580C] disabled:cursor-not-allowed disabled:opacity-50'
const ghostBtn = 'inline-flex items-center justify-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] px-3 py-2 text-xs font-semibold text-[#171717] transition hover:border-[#FED7AA] hover:bg-[#FFF7ED] hover:text-[#EA580C] disabled:cursor-not-allowed disabled:opacity-50'
const iconBtn = 'rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] p-1.5 text-[#737373] transition hover:border-[#FED7AA] hover:bg-[#FFF7ED] hover:text-[#EA580C]'

function fmtDate(value) {
  if (!value) return 'Never'
  return formatIST(value)
}

function getInitials(name = '', username = '') {
  const src = (name || username || '?').trim()
  const parts = src.split(/\s+/)
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase()
  return src.slice(0, 2).toUpperCase()
}

function passwordStrength(pw) {
  if (!pw) return { score: 0, label: 'None', color: '#E5E7EB', textColor: '#737373' }
  let s = 0
  if (pw.length >= 8) s++
  if (pw.length >= 12) s++
  if (/[A-Z]/.test(pw) && /[a-z]/.test(pw)) s++
  if (/\d/.test(pw)) s++
  if (/[^A-Za-z0-9]/.test(pw)) s++
  if (s <= 1) return { score: 20, label: 'Weak', color: '#DC2626', textColor: '#DC2626' }
  if (s === 2) return { score: 45, label: 'Fair', color: '#EA580C', textColor: '#EA580C' }
  if (s === 3) return { score: 70, label: 'Good', color: '#F97316', textColor: '#EA580C' }
  return { score: 100, label: 'Strong', color: '#171717', textColor: '#171717' }
}

function generateTempPassword(length = 14) {
  const upper = 'ABCDEFGHJKLMNPQRSTUVWXYZ'
  const lower = 'abcdefghijkmnpqrstuvwxyz'
  const digits = '23456789'
  const syms = '!@#$%^&*-_'
  const all = upper + lower + digits + syms
  const pick = (pool) => pool[Math.floor(Math.random() * pool.length)]
  const chars = [pick(upper), pick(lower), pick(digits), pick(syms)]
  while (chars.length < length) chars.push(pick(all))
  return chars.sort(() => Math.random() - 0.5).join('')
}

function StatusPill({ status }) {
  const st = String(status || 'ACTIVE').toUpperCase()
  const cls = st === 'ACTIVE'
    ? 'border-[#FED7AA] bg-[#FFF7ED] text-[#EA580C]'
    : st === 'LOCKED' || st === 'EXPIRED'
      ? 'border-red-200 bg-red-50 text-red-700'
      : st === 'PENDING_ACTIVATION'
        ? 'border-[#FED7AA] bg-[#FFFFFF] text-[#EA580C]'
        : 'border-[#E5E7EB] bg-[#F8FAFC] text-[#737373]'
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[10px] font-semibold tracking-wide ${cls}`}>
      {st.replace('_', ' ')}
    </span>
  )
}

function SeverityPill({ severity }) {
  const sev = String(severity || 'INFO').toUpperCase()
  const cls = sev === 'CRITICAL' || sev === 'HIGH'
    ? 'border-red-200 bg-red-50 text-red-700'
    : sev === 'MEDIUM'
      ? 'border-[#FED7AA] bg-[#FFF7ED] text-[#EA580C]'
      : 'border-[#E5E7EB] bg-[#F8FAFC] text-[#737373]'
  return <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${cls}`}>{sev}</span>
}

export default function Users({ embedded = false } = {}) {
  const [activeTab, setActiveTab] = useState('overview')
  const [overview, setOverview] = useState(null)
  const [users, setUsers] = useState([])
  const [totalUsers, setTotalUsers] = useState(0)
  const [departments, setDepartments] = useState([])
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [toast, setToast] = useState(null)

  // Backend-driven filters, sorting, pagination, selection
  const [search, setSearch] = useState('')
  const [deptFilter, setDeptFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [createdFrom, setCreatedFrom] = useState('')
  const [createdTo, setCreatedTo] = useState('')
  const [sortBy, setSortBy] = useState('created_desc')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [selectedIds, setSelectedIds] = useState([])

  // Create form
  const emptyCreate = {
    full_name: '', username: '', email: '', employee_id: '', department: '',
    designation: '', password: '', confirm_password: '', is_active: true,
    must_change_password: true, activate_at: '', account_expires_at: '',
  }
  const [form, setForm] = useState(emptyCreate)
  const [formDirty, setFormDirty] = useState(false)
  const [formErrors, setFormErrors] = useState({})
  const [showPw, setShowPw] = useState(false)
  const [usernameCheck, setUsernameCheck] = useState(null)

  // Modals & Drawer
  const [profileDrawer, setProfileDrawer] = useState(null)
  const [profileTab, setProfileTab] = useState('profile')
  const [profileActivity, setProfileActivity] = useState([])
  const [profileLoading, setProfileLoading] = useState(false)
  const [editTarget, setEditTarget] = useState(null)
  const [editForm, setEditForm] = useState({})
  const [resetTarget, setResetTarget] = useState(null)
  const [newPassword, setNewPassword] = useState('')
  const [resetMustChange, setResetMustChange] = useState(true)
  const [confirmModal, setConfirmModal] = useState(null)

  // Activity Log
  const [auditLogs, setAuditLogs] = useState({ items: [], total: 0, page: 1 })
  const [auditQuery, setAuditQuery] = useState('')
  const [auditUserQ, setAuditUserQ] = useState('')
  const [auditAction, setAuditAction] = useState('')
  const [auditDateFrom, setAuditDateFrom] = useState('')
  const [auditDateTo, setAuditDateTo] = useState('')
  const [auditPage, setAuditPage] = useState(1)
  const [auditDetail, setAuditDetail] = useState(null)

  // Report Export filters
  const [reportQ, setReportQ] = useState('')
  const [reportDept, setReportDept] = useState('')
  const [reportStatus, setReportStatus] = useState('')
  const [reportFrom, setReportFrom] = useState('')
  const [reportTo, setReportTo] = useState('')

  const notify = useCallback((kind, text) => {
    setToast({ kind, text, id: Date.now() })
    setTimeout(() => setToast(t => (t && Date.now() - t.id >= 4000 ? null : t)), 4500)
  }, [])

  const loadOverview = useCallback(async () => {
    try {
      const ovRes = await api('/api/users/overview')
      setOverview(ovRes)
    } catch (err) {
      notify('error', err.message || 'Unable to load user overview')
    }
  }, [notify])

  const loadUsers = useCallback(async () => {
    setLoading(true)
    try {
      const p = new URLSearchParams({
        page: String(page),
        page_size: String(pageSize),
        sort: sortBy,
      })
      if (search.trim()) p.set('q', search.trim())
      if (deptFilter) p.set('department', deptFilter)
      if (statusFilter) p.set('status', statusFilter)
      if (createdFrom) p.set('created_from', createdFrom)
      if (createdTo) p.set('created_to', createdTo)
      const uRes = await api(`/api/users/?${p.toString()}`)
      setUsers(uRes?.users || [])
      setTotalUsers(uRes?.total ?? (uRes?.users || []).length)
      if (uRes?.departments) setDepartments(uRes.departments)
    } catch (err) {
      notify('error', err.message || 'Unable to load user accounts')
    } finally {
      setLoading(false)
    }
  }, [page, pageSize, sortBy, search, deptFilter, statusFilter, createdFrom, createdTo, notify])

  const loadAll = useCallback(async () => {
    await Promise.all([loadOverview(), loadUsers()])
  }, [loadOverview, loadUsers])

  const loadAuditLogs = useCallback(async () => {
    try {
      const p = new URLSearchParams({ page: String(auditPage), page_size: '25' })
      if (auditQuery.trim()) p.set('q', auditQuery.trim())
      if (auditUserQ.trim()) p.set('user_q', auditUserQ.trim())
      if (auditAction) p.set('action', auditAction)
      if (auditDateFrom) p.set('date_from', auditDateFrom)
      if (auditDateTo) p.set('date_to', auditDateTo)
      const data = await api(`/api/users/audit-logs?${p.toString()}`)
      setAuditLogs(data || { items: [], total: 0, page: 1 })
    } catch (err) {
      notify('error', err.message || 'Unable to load activity log')
    }
  }, [auditPage, auditQuery, auditUserQ, auditAction, auditDateFrom, auditDateTo, notify])

  useEffect(() => { loadOverview() }, [loadOverview])
  useEffect(() => { loadUsers() }, [loadUsers])
  useEffect(() => { if (activeTab === 'audit') loadAuditLogs() }, [activeTab, loadAuditLogs])

  // Debounced username availability check
  useEffect(() => {
    const clean = form.username.trim()
    if (!clean || clean.length < 2) { setUsernameCheck(null); return undefined }
    const timer = setTimeout(async () => {
      try {
        const res = await api(`/api/users/check-username?username=${encodeURIComponent(clean)}`)
        setUsernameCheck(res)
      } catch {
        setUsernameCheck(null)
      }
    }, 350)
    return () => clearTimeout(timer)
  }, [form.username])

  const counts = overview?.counts || {
    total_users: totalUsers,
    active_users: 0,
    inactive_users: 0,
    locked_accounts: 0,
    expired_accounts: 0,
    pending_activation: 0,
    online_users: 0,
    password_reset_required: 0,
  }
  const totalPages = Math.max(1, Math.ceil(totalUsers / pageSize))
  const pwStrength = passwordStrength(form.password)

  const exportUrl = (reportType, fmt) => {
    const p = new URLSearchParams({ report_type: reportType })
    if (reportQ.trim()) p.set('q', reportQ.trim())
    if (reportDept) p.set('department', reportDept)
    if (reportStatus) p.set('status', reportStatus)
    if (reportFrom) p.set('date_from', reportFrom)
    if (reportTo) p.set('date_to', reportTo)
    return `/api/users/export.${fmt}?${p.toString()}`
  }

  function updateForm(patch) {
    setForm(prev => ({ ...prev, ...patch }))
    setFormDirty(true)
    setFormErrors(prev => {
      const next = { ...prev }
      Object.keys(patch).forEach(k => delete next[k])
      return next
    })
  }

  function clearFilters() {
    setSearch('')
    setDeptFilter('')
    setStatusFilter('')
    setCreatedFrom('')
    setCreatedTo('')
    setPage(1)
  }

  async function handleCreate(e) {
    e.preventDefault()
    const errs = {}
    if (!form.full_name.trim()) errs.full_name = 'Full Name is required.'
    if (!form.username.trim()) errs.username = 'Username is required.'
    if (usernameCheck && usernameCheck.available === false) errs.username = 'Username is already taken.'
    if (form.email.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.email.trim())) errs.email = 'Invalid email format.'
    if (form.password.length < 8) errs.password = 'Password must be at least 8 characters.'
    if (form.password !== form.confirm_password) errs.confirm_password = 'Passwords do not match.'
    if (Object.keys(errs).length) { setFormErrors(errs); return }

    setSaving(true)
    try {
      const res = await api('/api/users/', {
        json: {
          full_name: form.full_name.trim(),
          username: form.username.trim(),
          email: form.email.trim() || null,
          employee_id: form.employee_id.trim() || null,
          department: form.department.trim() || null,
          designation: form.designation.trim() || null,
          password: form.password,
          is_active: form.is_active,
          must_change_password: form.must_change_password,
          activate_at: form.activate_at || null,
          account_expires_at: form.account_expires_at || null,
        },
      })
      notify('success', `Account "${res.user.username}" created (${res.user.account_status}).`)
      setForm(emptyCreate)
      setFormDirty(false)
      setFormErrors({})
      setUsernameCheck(null)
      await loadAll()
      setActiveTab('overview')
    } catch (err) {
      notify('error', err.message || 'Account creation failed')
    } finally {
      setSaving(false)
    }
  }

  async function openProfile(user) {
    setProfileDrawer(user)
    setProfileTab('profile')
    setProfileActivity([])
    setProfileLoading(true)
    try {
      const res = await api(`/api/users/${user.id}`)
      setProfileDrawer(res.user)
      setProfileActivity(res.activity || [])
    } catch (err) {
      notify('error', err.message || 'Could not load user profile')
    } finally {
      setProfileLoading(false)
    }
  }

  function openEdit(user) {
    setEditTarget(user)
    setEditForm({
      full_name: user.full_name || '',
      email: user.email || '',
      employee_id: user.employee_id || '',
      department: user.department || '',
      designation: user.designation || '',
      must_change_password: Boolean(user.must_change_password),
      activate_at: user.activate_at ? user.activate_at.slice(0, 10) : '',
      account_expires_at: user.account_expires_at ? user.account_expires_at.slice(0, 10) : '',
    })
  }

  async function handleSaveEdit(e) {
    e.preventDefault()
    if (!editTarget) return
    setSaving(true)
    try {
      await api(`/api/users/${editTarget.id}`, {
        method: 'PATCH',
        json: {
          full_name: editForm.full_name,
          email: editForm.email || null,
          employee_id: editForm.employee_id || null,
          department: editForm.department || null,
          designation: editForm.designation || null,
          must_change_password: editForm.must_change_password,
          activate_at: editForm.activate_at || null,
          account_expires_at: editForm.account_expires_at || null,
        },
      })
      notify('success', `Updated account "${editTarget.username}".`)
      setEditTarget(null)
      await loadAll()
    } catch (err) {
      notify('error', err.message || 'Update failed')
    } finally {
      setSaving(false)
    }
  }

  async function handleResetPassword(e) {
    e.preventDefault()
    if (!resetTarget) return
    setSaving(true)
    try {
      await api(`/api/users/${resetTarget.id}/reset-password`, {
        json: { password: newPassword, must_change_password: resetMustChange },
      })
      notify('success', `Password reset for "${resetTarget.username}".`)
      setResetTarget(null)
      setNewPassword('')
      await loadAll()
    } catch (err) {
      notify('error', err.message || 'Password reset failed')
    } finally {
      setSaving(false)
    }
  }

  async function acknowledgeNotification(eventId) {
    try {
      await api(`/api/users/security-notifications/${eventId}/acknowledge`, { method: 'POST' })
      notify('success', `Notification #${eventId} acknowledged.`)
      await loadOverview()
    } catch (err) {
      notify('error', err.message || 'Could not acknowledge notification')
    }
  }

  async function executeConfirmedAction() {
    if (!confirmModal) return
    const { type, user, ids } = confirmModal
    setConfirmModal(null)
    try {
      if (type === 'toggle_status') {
        const next = !user.is_active
        await api(`/api/users/${user.id}`, { method: 'PATCH', json: { is_active: next } })
        notify('success', `Account "${user.username}" ${next ? 'activated' : 'deactivated'}.`)
      } else if (type === 'unlock') {
        await api(`/api/users/${user.id}/unlock`, { method: 'POST' })
        notify('success', `Account "${user.username}" unlocked.`)
      } else if (type === 'force_logout') {
        await api(`/api/users/${user.id}/force-logout`, { method: 'POST' })
        notify('success', `Force logout recorded for "${user.username}".`)
      } else if (type === 'bulk') {
        const res = await api('/api/users/bulk-status', { json: { user_ids: ids, action: confirmModal.action } })
        notify('success', `Bulk ${confirmModal.action} applied to ${res.updated} user(s).`)
        setSelectedIds([])
      }
      await loadAll()
    } catch (err) {
      notify('error', err.message || 'Action failed')
    }
  }

  const securityNotifications = overview?.security_notifications || []
  const expiringSoon = overview?.expiring_soon || []
  const expiredAccounts = overview?.expired_accounts || []

  return (
    <div className="space-y-4 text-[#171717]">
      {/* Compact Module Header & Tabs (standalone /users shows 5 tabs; embedded inside Administration & Security shows only User Accounts + Create User) */}
      <header className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-3.5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-[#171717]">User Accounts</h2>
            {embedded && <p className="text-xs text-[#737373]">Manage USER accounts, lifecycle, password resets and profile history.</p>}
          </div>
          <div className="flex items-center gap-2">
            <button type="button" onClick={loadAll} disabled={loading} className={ghostBtn}>
              <RefreshCw size={13} className={loading ? 'animate-spin text-[#F97316]' : ''} /> Refresh
            </button>
            <button type="button" onClick={() => setActiveTab(embedded && activeTab === 'create' ? 'overview' : 'create')} className={primaryBtn}>
              {embedded && activeTab === 'create' ? 'Back to List' : <><UserPlus size={14} /> Create User</>}
            </button>
          </div>
        </div>
        {!embedded && (
          <nav className="mt-3 flex flex-wrap gap-1.5 border-t border-[#E5E7EB] pt-3">
            {TABS.map(tab => {
              const Icon = tab.icon
              const active = activeTab === tab.id
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                    active
                      ? 'border-[#F97316] bg-[#F97316] text-white'
                      : 'border-[#E5E7EB] bg-[#FFFFFF] text-[#737373] hover:border-[#FED7AA] hover:bg-[#FFF7ED] hover:text-[#171717]'
                  }`}
                >
                  <Icon size={13} /> {tab.label}
                </button>
              )
            })}
          </nav>
        )}
      </header>

      {toast && (
        <div role={toast.kind === 'error' ? 'alert' : 'status'} className={`fixed right-5 top-5 z-50 flex items-center gap-2 rounded-xl border bg-[#FFFFFF] px-4 py-3 text-xs font-semibold shadow-xl ${toast.kind === 'error' ? 'border-red-300 text-red-700' : 'border-[#FED7AA] text-[#171717]'}`}>
          {toast.kind === 'error' ? <AlertTriangle size={15} className="text-red-600" /> : <CheckCircle2 size={15} className="text-[#F97316]" />}
          <span>{toast.text}</span>
          <button type="button" onClick={() => setToast(null)} className="ml-2 text-[#737373] hover:text-[#171717]"><X size={14} /></button>
        </div>
      )}

      {/* TAB 1: Overview & Accounts */}
      {activeTab === 'overview' && (
        <div className="space-y-4">
          {/* KPI strip shown only in standalone /users; embedded view avoids duplicating Overview metrics */}
          {!embedded && (
            <section className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
              {[
                { label: 'Total Users', value: counts.total_users, icon: UsersIcon },
                { label: 'Active Users', value: counts.active_users, icon: UserCheck },
                { label: 'Inactive Users', value: counts.inactive_users, icon: UserX },
                { label: 'Locked Users', value: counts.locked_accounts, icon: Lock, alert: counts.locked_accounts > 0 },
                { label: 'Expired Accounts', value: counts.expired_accounts ?? expiredAccounts.length, icon: Clock3, alert: (counts.expired_accounts ?? expiredAccounts.length) > 0 },
              ].map(card => {
                const Icon = card.icon
                return (
                  <div key={card.label} className={`rounded-xl border bg-[#FFFFFF] px-4 py-3 shadow-sm ${card.alert ? 'border-red-200' : 'border-[#E5E7EB]'}`}>
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <p className="text-[11px] font-medium text-[#737373]">{card.label}</p>
                        <p className={`mt-0.5 text-xl font-bold tabular-nums ${card.alert ? 'text-red-600' : 'text-[#171717]'}`}>{card.value}</p>
                      </div>
                      <span className={`rounded-lg border p-2 ${card.alert ? 'border-red-200 bg-red-50 text-red-600' : 'border-[#FED7AA] bg-[#FFF7ED] text-[#F97316]'}`}><Icon size={16} /></span>
                    </div>
                  </div>
                )
              })}
            </section>
          )}

          {/* Filters & Table */}
          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] shadow-sm">
            <div className="flex flex-wrap items-center gap-2 border-b border-[#E5E7EB] p-3">
              <div className="relative min-w-[200px] flex-1">
                <Search size={13} className="absolute left-3 top-2.5 text-[#737373]" />
                <input value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} placeholder="Search name, username, email, Employee ID…" className={`${inputCls} pl-8`} />
              </div>
              <select value={deptFilter} onChange={e => { setDeptFilter(e.target.value); setPage(1) }} className={selectCls}>
                <option value="">All Departments</option>
                {departments.map(d => <option key={d} value={d}>{d}</option>)}
              </select>
              <select value={statusFilter} onChange={e => { setStatusFilter(e.target.value); setPage(1) }} className={selectCls}>
                <option value="">All Statuses</option>
                <option value="ACTIVE">Active</option>
                <option value="INACTIVE">Inactive</option>
                <option value="LOCKED">Locked</option>
                <option value="PENDING_ACTIVATION">Pending Activation</option>
                <option value="EXPIRED">Expired</option>
              </select>
              <input type="date" title="Created from" value={createdFrom} onChange={e => { setCreatedFrom(e.target.value); setPage(1) }} className={selectCls} />
              <input type="date" title="Created to" value={createdTo} onChange={e => { setCreatedTo(e.target.value); setPage(1) }} className={selectCls} />
              <select value={sortBy} onChange={e => { setSortBy(e.target.value); setPage(1) }} className={selectCls}>
                <option value="created_desc">Newest First</option>
                <option value="created_asc">Oldest First</option>
                <option value="name_asc">Name (A–Z)</option>
                <option value="status">Status</option>
                <option value="last_login">Last Login</option>
              </select>
              <button type="button" onClick={clearFilters} className={ghostBtn}>Clear</button>
            </div>

            {selectedIds.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#FED7AA] bg-[#FFF7ED] px-4 py-2 text-xs">
                <span className="font-semibold">{selectedIds.length} selected</span>
                <div className="flex gap-2">
                  <button type="button" onClick={() => setConfirmModal({ type: 'bulk', action: 'activate', ids: selectedIds, title: 'Activate Selected?', desc: `Activate ${selectedIds.length} account(s).` })} className={ghostBtn}>Activate</button>
                  <button type="button" onClick={() => setConfirmModal({ type: 'bulk', action: 'deactivate', ids: selectedIds, title: 'Deactivate Selected?', desc: `Deactivate ${selectedIds.length} account(s).` })} className={ghostBtn}>Deactivate</button>
                  <button type="button" onClick={() => setConfirmModal({ type: 'bulk', action: 'unlock', ids: selectedIds, title: 'Unlock Selected?', desc: `Unlock ${selectedIds.length} account(s).` })} className={ghostBtn}>Unlock</button>
                </div>
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full min-w-[1120px] text-left text-xs">
                <thead className="border-b border-[#E5E7EB] bg-[#F8FAFC] uppercase text-[#737373]">
                  <tr>
                    <th className="px-3 py-2.5"><input type="checkbox" checked={users.length > 0 && selectedIds.length === users.length} onChange={e => setSelectedIds(e.target.checked ? users.map(u => u.id) : [])} className="accent-[#F97316]" /></th>
                    <th className="px-2 py-2.5">ID</th>
                    <th className="px-2 py-2.5">Full Name</th>
                    <th className="px-2 py-2.5">Username</th>
                    <th className="px-2 py-2.5">Employee ID</th>
                    <th className="px-2 py-2.5">Email</th>
                    <th className="px-2 py-2.5">Department</th>
                    <th className="px-2 py-2.5">Designation</th>
                    <th className="px-2 py-2.5">Status</th>
                    <th className="px-2 py-2.5">Last Login</th>
                    <th className="px-2 py-2.5">Created</th>
                    <th className="px-3 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5E7EB]">
                  {!loading && users.length === 0 && (
                    <tr><td colSpan={12} className="px-4 py-10 text-center text-[#737373]">No user accounts found.</td></tr>
                  )}
                  {users.map(u => (
                    <tr key={u.id} onClick={() => openProfile(u)} className="cursor-pointer transition hover:bg-[#FFF7ED]/50">
                      <td className="px-3 py-2.5" onClick={e => e.stopPropagation()}>
                        <input type="checkbox" checked={selectedIds.includes(u.id)} onChange={() => setSelectedIds(p => (p.includes(u.id) ? p.filter(x => x !== u.id) : [...p, u.id]))} className="accent-[#F97316]" />
                      </td>
                      <td className="px-2 py-2.5 font-mono text-[#737373]">#{u.id}</td>
                      <td className="px-2 py-2.5 font-semibold text-[#171717]">{u.full_name}</td>
                      <td className="px-2 py-2.5 font-mono text-[#171717]">{u.username}</td>
                      <td className="px-2 py-2.5 font-mono text-[#737373]">{u.employee_id || '—'}</td>
                      <td className="px-2 py-2.5 text-[#737373]">{u.email || '—'}</td>
                      <td className="px-2 py-2.5 text-[#171717]">{u.department || '—'}</td>
                      <td className="px-2 py-2.5 text-[#737373]">{u.designation || '—'}</td>
                      <td className="px-2 py-2.5"><StatusPill status={u.account_status} /></td>
                      <td className="px-2 py-2.5 font-mono text-[11px] text-[#737373]">{fmtDate(u.last_login_at)}</td>
                      <td className="px-2 py-2.5 font-mono text-[11px] text-[#737373]">{fmtDate(u.created_at)}</td>
                      <td className="px-3 py-2.5" onClick={e => e.stopPropagation()}>
                        <div className="flex justify-end gap-1">
                          <button type="button" title="View Details" onClick={() => openProfile(u)} className={iconBtn}><Eye size={13} /></button>
                          <button type="button" title="Edit User" onClick={() => openEdit(u)} className={iconBtn}><Edit3 size={13} /></button>
                          <button type="button" title="Reset Password" onClick={() => { setResetTarget(u); setNewPassword('') }} className={iconBtn}><KeyRound size={13} /></button>
                          {u.is_locked && <button type="button" title="Unlock" onClick={() => setConfirmModal({ type: 'unlock', user: u, title: `Unlock ${u.username}?`, desc: 'Clears lock and failed login attempts.' })} className={iconBtn}><Unlock size={13} /></button>}
                          <button type="button" title={u.is_active ? 'Deactivate' : 'Activate'} onClick={() => setConfirmModal({ type: 'toggle_status', user: u, title: `${u.is_active ? 'Deactivate' : 'Activate'} ${u.username}?`, desc: 'Updates account status while preserving history.' })} className={iconBtn}>{u.is_active ? <UserX size={13} /> : <UserCheck size={13} />}</button>
                          <button type="button" title="Force Logout" onClick={() => setConfirmModal({ type: 'force_logout', user: u, title: `Force Logout ${u.username}?`, desc: 'Records forced session termination.' })} className="rounded-lg border border-[#E5E7EB] p-1.5 text-[#737373] hover:border-red-300 hover:bg-red-50 hover:text-red-600"><LogOut size={13} /></button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E5E7EB] bg-[#F8FAFC] px-4 py-2.5 text-xs text-[#737373]">
              <div className="flex items-center gap-2">
                <span>Showing <strong className="text-[#171717]">{users.length}</strong> of <strong className="text-[#171717]">{totalUsers}</strong></span>
                <select value={pageSize} onChange={e => { setPageSize(Number(e.target.value)); setPage(1) }} className={`${selectCls} py-1`}>
                  {[10, 25, 50].map(n => <option key={n} value={n}>{n} / page</option>)}
                </select>
              </div>
              <div className="flex items-center gap-2">
                <button type="button" disabled={page <= 1} onClick={() => setPage(p => p - 1)} className={ghostBtn}>Prev</button>
                <span className="font-mono font-semibold text-[#171717]">Page {page} / {totalPages}</span>
                <button type="button" disabled={page >= totalPages} onClick={() => setPage(p => p + 1)} className={ghostBtn}>Next</button>
              </div>
            </div>
          </section>
        </div>
      )}

      {/* TAB 2: Create User */}
      {activeTab === 'create' && (
        <form onSubmit={handleCreate} className="space-y-4">
          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-sm">
            <h3 className="mb-3 border-b border-[#E5E7EB] pb-2 text-sm font-bold">Personal Information</h3>
            <div className="grid gap-3 md:grid-cols-2">
              <label className="space-y-1 text-xs font-semibold">Full Name *
                <input className={inputCls} value={form.full_name} onChange={e => updateForm({ full_name: e.target.value })} placeholder="Operator full name" />
                {formErrors.full_name && <span className="text-[11px] text-red-600">{formErrors.full_name}</span>}
              </label>
              <label className="space-y-1 text-xs font-semibold">Employee ID
                <input className={inputCls} value={form.employee_id} onChange={e => updateForm({ employee_id: e.target.value })} placeholder="EMP-001" />
              </label>
              <label className="space-y-1 text-xs font-semibold">Email Address
                <input className={inputCls} type="email" value={form.email} onChange={e => updateForm({ email: e.target.value })} placeholder="operator@company.com" />
                {formErrors.email && <span className="text-[11px] text-red-600">{formErrors.email}</span>}
              </label>
              <label className="space-y-1 text-xs font-semibold">Department
                <input className={inputCls} value={form.department} onChange={e => updateForm({ department: e.target.value })} placeholder="Impregnation" />
              </label>
              <label className="space-y-1 text-xs font-semibold md:col-span-2">Designation
                <input className={inputCls} value={form.designation} onChange={e => updateForm({ designation: e.target.value })} placeholder="Line Operator" />
              </label>
            </div>
          </section>

          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-sm">
            <h3 className="mb-3 border-b border-[#E5E7EB] pb-2 text-sm font-bold">Login Credentials</h3>
            <div className="grid gap-3 md:grid-cols-2">
              <label className="space-y-1 text-xs font-semibold md:col-span-2">Username *
                <input className={inputCls} value={form.username} onChange={e => updateForm({ username: e.target.value })} placeholder="Unique username" />
                {usernameCheck && <span className={`text-[11px] ${usernameCheck.available ? 'text-[#EA580C]' : 'text-red-600'}`}>{usernameCheck.available ? 'Username is available' : 'Username is already taken'}</span>}
                {formErrors.username && <span className="block text-[11px] text-red-600">{formErrors.username}</span>}
              </label>
              <label className="space-y-1 text-xs font-semibold">Password *
                <div className="flex gap-1.5">
                  <input className={inputCls} type={showPw ? 'text' : 'password'} autoComplete="new-password" value={form.password} onChange={e => updateForm({ password: e.target.value })} placeholder="Minimum 8 characters" />
                  <button type="button" onClick={() => setShowPw(v => !v)} className={ghostBtn}>{showPw ? <EyeOff size={13} /> : <Eye size={13} />}</button>
                  <button type="button" onClick={() => { const pw = generateTempPassword(); updateForm({ password: pw, confirm_password: pw }); setShowPw(true) }} className={ghostBtn}>Gen</button>
                  <button type="button" onClick={() => { if (form.password) { navigator.clipboard?.writeText(form.password); notify('success', 'Password copied.') } }} className={ghostBtn}><Copy size={13} /></button>
                </div>
                {form.password && <div className="mt-1 space-y-0.5"><div className="h-1.5 rounded-full bg-[#F8FAFC]"><div className="h-full rounded-full" style={{ width: `${pwStrength.score}%`, backgroundColor: pwStrength.color }} /></div><span className="text-[11px]" style={{ color: pwStrength.textColor }}>Strength: {pwStrength.label}</span></div>}
                {formErrors.password && <span className="text-[11px] text-red-600">{formErrors.password}</span>}
              </label>
              <label className="space-y-1 text-xs font-semibold">Confirm Password *
                <input className={inputCls} type={showPw ? 'text' : 'password'} autoComplete="new-password" value={form.confirm_password} onChange={e => updateForm({ confirm_password: e.target.value })} placeholder="Repeat password" />
                {formErrors.confirm_password && <span className="text-[11px] text-red-600">{formErrors.confirm_password}</span>}
              </label>
            </div>
          </section>

          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-sm">
            <h3 className="mb-3 border-b border-[#E5E7EB] pb-2 text-sm font-bold">Account Configuration</h3>
            <div className="grid gap-3 md:grid-cols-2">
              <label className="space-y-1 text-xs font-semibold">Activation Date (optional)<input className={inputCls} type="date" value={form.activate_at} onChange={e => updateForm({ activate_at: e.target.value })} /></label>
              <label className="space-y-1 text-xs font-semibold">Account Expiry Date (optional)<input className={inputCls} type="date" value={form.account_expires_at} onChange={e => updateForm({ account_expires_at: e.target.value })} /></label>
              <div className="flex flex-wrap gap-6 text-xs font-medium md:col-span-2">
                <label className="flex items-center gap-2"><input type="checkbox" checked={form.is_active} onChange={e => updateForm({ is_active: e.target.checked })} className="accent-[#F97316]" /> Account Active Immediately</label>
                <label className="flex items-center gap-2"><input type="checkbox" checked={form.must_change_password} onChange={e => updateForm({ must_change_password: e.target.checked })} className="accent-[#F97316]" /> Require Password Change at First Login</label>
              </div>
            </div>
            <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-[#E5E7EB] pt-4">
              <button type="submit" disabled={saving} className={primaryBtn}>{saving ? 'Creating…' : 'Create USER Account'}</button>
              <button type="button" onClick={() => { setForm(emptyCreate); setFormDirty(false); setFormErrors({}) }} className={ghostBtn}>Reset</button>
              {formDirty && <span className="text-[11px] font-medium text-[#EA580C]">Unsaved changes</span>}
              <span className="ml-auto text-[11px] text-[#737373]">Role is strictly enforced as <strong>USER</strong> by the backend.</span>
            </div>
          </section>
        </form>
      )}

      {/* TAB 3: Security Centre */}
      {activeTab === 'security' && (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {[
              { label: 'Locked Accounts', value: counts.locked_accounts, alert: counts.locked_accounts > 0 },
              { label: 'Password Reset Req.', value: counts.password_reset_required },
              { label: 'Expiring (30d)', value: expiringSoon.length },
              { label: 'Expired Accounts', value: expiredAccounts.length, alert: expiredAccounts.length > 0 },
            ].map(c => (
              <div key={c.label} className={`rounded-xl border bg-[#FFFFFF] p-4 shadow-sm ${c.alert ? 'border-red-200' : 'border-[#E5E7EB]'}`}>
                <p className="text-[11px] font-medium text-[#737373]">{c.label}</p>
                <p className={`mt-1 text-2xl font-bold ${c.alert ? 'text-red-600' : 'text-[#171717]'}`}>{c.value}</p>
              </div>
            ))}
          </div>

          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-3">
            <h3 className="flex items-center gap-2 text-sm font-bold"><Bell size={15} className="text-[#F97316]" /> Security Notifications</h3>
            <div className="max-h-72 space-y-2 overflow-auto text-xs">
              {securityNotifications.map(n => (
                <div key={n.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] p-3">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <SeverityPill severity={n.severity} />
                      <strong className="font-mono text-[#EA580C]">{n.action}</strong>
                      <span className="text-[#737373]">· User/Target: {n.actor_username || `#${n.target_user_id}`}</span>
                    </div>
                    <div className="text-[11px] text-[#737373]">{fmtDate(n.created_at)}</div>
                  </div>
                  {n.acknowledged
                    ? <span className="text-[11px] font-semibold text-[#737373]">Acknowledged</span>
                    : <button type="button" onClick={() => acknowledgeNotification(n.id)} className={ghostBtn}>Acknowledge</button>}
                </div>
              ))}
              {!securityNotifications.length && <p className="text-[#737373]">No real security notifications recorded yet.</p>}
            </div>
          </section>

          <div className="grid gap-4 lg:grid-cols-2">
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
              <h3 className="text-sm font-bold">Expiring Accounts (Next 30 Days)</h3>
              {expiringSoon.map(u => (
                <div key={u.id} className="flex items-center justify-between rounded-lg border border-[#FED7AA] bg-[#FFF7ED]/60 px-3 py-2 text-xs">
                  <span><strong>{u.username}</strong> · Expires {fmtDate(u.account_expires_at)}</span>
                  <button type="button" onClick={() => openEdit(u)} className={ghostBtn}>Manage</button>
                </div>
              ))}
              {!expiringSoon.length && <p className="text-xs text-[#737373]">No accounts expiring in the next 30 days.</p>}
            </section>
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
              <h3 className="text-sm font-bold">Expired Accounts</h3>
              {expiredAccounts.map(u => (
                <div key={u.id} className="flex items-center justify-between rounded-lg border border-red-200 bg-red-50/50 px-3 py-2 text-xs">
                  <span><strong>{u.username}</strong> · Expired {fmtDate(u.account_expires_at)}</span>
                  <button type="button" onClick={() => openEdit(u)} className={ghostBtn}>Extend</button>
                </div>
              ))}
              {!expiredAccounts.length && <p className="text-xs text-[#737373]">No expired accounts.</p>}
            </section>
          </div>
        </div>
      )}

      {/* TAB 4: Activity Log */}
      {activeTab === 'audit' && (
        <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] shadow-sm">
          <div className="flex flex-wrap items-center gap-2 border-b border-[#E5E7EB] p-3">
            <input value={auditQuery} onChange={e => { setAuditQuery(e.target.value); setAuditPage(1) }} placeholder="Search action, target…" className={`${inputCls} max-w-[180px]`} />
            <input value={auditUserQ} onChange={e => { setAuditUserQ(e.target.value); setAuditPage(1) }} placeholder="Filter user/actor…" className={`${inputCls} max-w-[150px]`} />
            <select value={auditAction} onChange={e => { setAuditAction(e.target.value); setAuditPage(1) }} className={selectCls}>
              <option value="">All Activities</option>
              {['LOGIN', 'LOGIN_FAILED', 'LOGOUT', 'USER_CREATED', 'USER_UPDATED', 'USER_ACTIVATED', 'USER_DEACTIVATED', 'USER_PASSWORD_RESET', 'ACCOUNT_AUTO_LOCKED', 'USER_UNLOCKED', 'USER_FORCE_LOGOUT', 'LOGIN_EXPIRED_BLOCKED'].map(a => <option key={a} value={a}>{a}</option>)}
            </select>
            <input type="date" value={auditDateFrom} onChange={e => { setAuditDateFrom(e.target.value); setAuditPage(1) }} className={selectCls} />
            <input type="date" value={auditDateTo} onChange={e => { setAuditDateTo(e.target.value); setAuditPage(1) }} className={selectCls} />
            <button type="button" onClick={loadAuditLogs} className={ghostBtn}><RefreshCw size={13} /> Refresh</button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[880px] text-left text-xs">
              <thead className="border-b border-[#E5E7EB] bg-[#F8FAFC] uppercase text-[#737373]">
                <tr>
                  <th className="px-3 py-2.5">Event ID</th>
                  <th className="px-3 py-2.5">User / Target</th>
                  <th className="px-3 py-2.5">Activity</th>
                  <th className="px-3 py-2.5">Date &amp; Time</th>
                  <th className="px-3 py-2.5">IP Address</th>
                  <th className="px-3 py-2.5">Actor</th>
                  <th className="px-3 py-2.5">Status</th>
                  <th className="px-3 py-2.5">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5E7EB]">
                {(auditLogs.items || []).map(l => (
                  <tr key={l.id} onClick={() => setAuditDetail(l)} className="cursor-pointer hover:bg-[#FFF7ED]/50">
                    <td className="px-3 py-2 font-mono text-[#737373]">#{l.id}</td>
                    <td className="px-3 py-2 font-mono text-[#171717]">{l.resource_id || '—'}</td>
                    <td className="px-3 py-2 font-mono font-semibold text-[#EA580C]">{l.action}</td>
                    <td className="px-3 py-2 font-mono text-[#737373]">{fmtDate(l.created_at)}</td>
                    <td className="px-3 py-2 font-mono text-[#737373]">{l.ip_address || '—'}</td>
                    <td className="px-3 py-2 text-[#171717]">{l.actor_username || 'system'}</td>
                    <td className="px-3 py-2"><span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${l.status === 'FAILURE' ? 'bg-red-50 text-red-700' : 'bg-[#FFF7ED] text-[#EA580C]'}`}>{l.status || 'SUCCESS'}</span></td>
                    <td className="max-w-[180px] truncate px-3 py-2 font-mono text-[11px] text-[#737373]">{JSON.stringify(l.details || {})}</td>
                  </tr>
                ))}
                {!(auditLogs.items || []).length && <tr><td colSpan={8} className="px-4 py-8 text-center text-[#737373]">No activity records found.</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-between border-t border-[#E5E7EB] bg-[#F8FAFC] px-4 py-2.5 text-xs text-[#737373]">
            <span>Total: <strong>{auditLogs.total || 0}</strong></span>
            <div className="flex items-center gap-2">
              <button type="button" disabled={auditPage <= 1} onClick={() => setAuditPage(p => p - 1)} className={ghostBtn}>Prev</button>
              <span className="font-mono font-semibold text-[#171717]">Page {auditPage}</span>
              <button type="button" disabled={(auditLogs.items || []).length < 25} onClick={() => setAuditPage(p => p + 1)} className={ghostBtn}>Next</button>
            </div>
          </div>
        </section>
      )}

      {/* TAB 5: Reports & Exports */}
      {activeTab === 'reports' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm">
            <input value={reportQ} onChange={e => setReportQ(e.target.value)} placeholder="Search filter…" className={`${inputCls} max-w-[180px]`} />
            <select value={reportDept} onChange={e => setReportDept(e.target.value)} className={selectCls}>
              <option value="">All Departments</option>
              {departments.map(d => <option key={d} value={d}>{d}</option>)}
            </select>
            <select value={reportStatus} onChange={e => setReportStatus(e.target.value)} className={selectCls}>
              <option value="">All Statuses</option>
              <option value="ACTIVE">Active</option>
              <option value="INACTIVE">Inactive</option>
              <option value="LOCKED">Locked</option>
              <option value="EXPIRED">Expired</option>
            </select>
            <input type="date" value={reportFrom} onChange={e => setReportFrom(e.target.value)} className={selectCls} />
            <input type="date" value={reportTo} onChange={e => setReportTo(e.target.value)} className={selectCls} />
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {REPORTS.map(rep => (
              <div key={rep.id} className="flex flex-col justify-between rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-3">
                <div>
                  <h3 className="text-sm font-bold text-[#171717]">{rep.title}</h3>
                  <p className="mt-1 text-xs text-[#737373]">{rep.desc}</p>
                </div>
                <div className="flex gap-2">
                  <a href={exportUrl(rep.id, 'csv')} className={ghostBtn}><Download size={12} /> CSV</a>
                  <a href={exportUrl(rep.id, 'xlsx')} className={primaryBtn}><FileSpreadsheet size={12} /> XLSX</a>
                </div>
              </div>
            ))}
          </div>
          <p className="text-[11px] text-[#737373]">All exports respect backend RBAC and exclude password hashes, tokens, and secrets.</p>
        </div>
      )}

      {/* User Profile Details Drawer (4 Areas) */}
      {profileDrawer && (
        <div className="fixed inset-0 z-40 flex justify-end bg-black/30">
          <aside className="flex h-full w-full max-w-lg flex-col overflow-y-auto border-l border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-4">
            <div className="flex items-start justify-between border-b border-[#E5E7EB] pb-3">
              <div className="flex items-center gap-3">
                <div className="flex h-11 w-11 items-center justify-center rounded-full border border-[#FED7AA] bg-[#FFF7ED] text-sm font-bold text-[#EA580C]">
                  {getInitials(profileDrawer.full_name, profileDrawer.username)}
                </div>
                <div>
                  <h3 className="text-base font-bold">{profileDrawer.full_name}</h3>
                  <div className="flex items-center gap-2 text-xs text-[#737373]"><span>{profileDrawer.username}</span><StatusPill status={profileDrawer.account_status} /></div>
                </div>
              </div>
              <button type="button" onClick={() => setProfileDrawer(null)} className="rounded p-1 text-[#737373] hover:bg-[#F8FAFC]"><X size={18} /></button>
            </div>

            <div className="flex flex-wrap gap-1 border-b border-[#E5E7EB]">
              {PROFILE_TABS.map(t => (
                <button key={t.id} type="button" onClick={() => setProfileTab(t.id)} className={`border-b-2 px-2.5 py-2 text-[11px] font-semibold ${profileTab === t.id ? 'border-[#F97316] text-[#EA580C]' : 'border-transparent text-[#737373]'}`}>{t.label}</button>
              ))}
            </div>

            <div className="space-y-2 rounded-xl border border-[#E5E7EB] bg-[#F8FAFC] p-4 text-xs">
              {profileTab === 'profile' && (
                <>
                  <p><span className="text-[#737373]">Full Name:</span> <strong>{profileDrawer.full_name}</strong></p>
                  <p><span className="text-[#737373]">Username:</span> <strong className="font-mono">{profileDrawer.username}</strong></p>
                  <p><span className="text-[#737373]">Employee ID:</span> <strong className="font-mono">{profileDrawer.employee_id || '—'}</strong></p>
                  <p><span className="text-[#737373]">Email:</span> <strong>{profileDrawer.email || '—'}</strong></p>
                  <p><span className="text-[#737373]">Department:</span> <strong>{profileDrawer.department || '—'}</strong></p>
                  <p><span className="text-[#737373]">Designation:</span> <strong>{profileDrawer.designation || '—'}</strong></p>
                  <p><span className="text-[#737373]">Account Status:</span> <StatusPill status={profileDrawer.account_status} /></p>
                </>
              )}
              {profileTab === 'account' && (
                <>
                  <p><span className="text-[#737373]">User ID:</span> <strong className="font-mono">#{profileDrawer.id}</strong></p>
                  <p><span className="text-[#737373]">Created Date:</span> <strong className="font-mono">{fmtDate(profileDrawer.created_at)}</strong></p>
                  <p><span className="text-[#737373]">Created By:</span> <strong>{profileDrawer.created_by_username || '—'}</strong></p>
                  <p><span className="text-[#737373]">Activation Date:</span> <strong className="font-mono">{fmtDate(profileDrawer.activate_at)}</strong></p>
                  <p><span className="text-[#737373]">Expiry Date:</span> <strong className="font-mono">{fmtDate(profileDrawer.account_expires_at)}</strong></p>
                  <p><span className="text-[#737373]">Last Login:</span> <strong className="font-mono">{fmtDate(profileDrawer.last_login_at)}</strong></p>
                  <p><span className="text-[#737373]">Last Activity:</span> <strong className="font-mono">{fmtDate(profileDrawer.last_activity_at)}</strong></p>
                </>
              )}
              {profileTab === 'security' && (
                <>
                  <p><span className="text-[#737373]">Account Lock Status:</span> <strong className={profileDrawer.is_locked ? 'text-red-600' : ''}>{profileDrawer.is_locked ? 'Locked' : 'Unlocked'}</strong></p>
                  <p><span className="text-[#737373]">Failed Login Attempts:</span> <strong className="font-mono">{profileDrawer.failed_login_attempts}</strong></p>
                  <p><span className="text-[#737373]">Password Reset Required:</span> <strong>{profileDrawer.must_change_password ? 'Yes' : 'No'}</strong></p>
                  <p><span className="text-[#737373]">Last Password Reset:</span> <strong className="font-mono">{fmtDate(profileDrawer.last_password_reset_at)}</strong></p>
                  <p><span className="text-[#737373]">Active Session (15m):</span> <strong>{profileDrawer.is_online ? 'Active' : 'Offline / Idle'}</strong></p>
                </>
              )}
              {profileTab === 'history' && (
                profileLoading ? <p className="text-[#737373]">Loading…</p> : !profileActivity.length ? <p className="text-[#737373]">No change history recorded.</p> : (
                  <div className="max-h-72 space-y-2 overflow-auto">
                    {profileActivity.map(a => (
                      <div key={a.id} className="rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] p-2.5">
                        <div className="flex justify-between"><strong className="font-mono text-[#EA580C]">{a.action}</strong><span className="text-[11px] text-[#737373]">{fmtDate(a.created_at)}</span></div>
                        <div className="text-[11px] text-[#737373]">Actor: {a.actor_username || 'system'}</div>
                      </div>
                    ))}
                  </div>
                )
              )}
            </div>
          </aside>
        </div>
      )}

      {/* Activity Detail Drawer */}
      {auditDetail && (
        <div className="fixed inset-0 z-40 flex justify-end bg-black/30">
          <aside className="flex h-full w-full max-w-md flex-col overflow-y-auto border-l border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-[#E5E7EB] pb-2">
              <h3 className="text-sm font-bold">Event Detail #{auditDetail.id}</h3>
              <button type="button" onClick={() => setAuditDetail(null)}><X size={18} className="text-[#737373]" /></button>
            </div>
            <p><span className="text-[#737373]">Activity:</span> <strong className="font-mono text-[#EA580C]">{auditDetail.action}</strong></p>
            <p><span className="text-[#737373]">Actor:</span> <strong>{auditDetail.actor_username || 'system'}</strong></p>
            <p><span className="text-[#737373]">IP Address:</span> <strong className="font-mono">{auditDetail.ip_address || '—'}</strong></p>
            <pre className="overflow-auto rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] p-3 font-mono text-[11px]">{JSON.stringify(auditDetail.details || {}, null, 2)}</pre>
          </aside>
        </div>
      )}

      {/* Edit Modal */}
      {editTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4">
          <form onSubmit={handleSaveEdit} className="w-full max-w-lg rounded-2xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3">
            <h3 className="text-sm font-bold">Edit User: {editTarget.username}</h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-xs font-semibold">Full Name<input className={inputCls} required value={editForm.full_name} onChange={e => setEditForm({ ...editForm, full_name: e.target.value })} /></label>
              <label className="text-xs font-semibold">Email<input className={inputCls} type="email" value={editForm.email} onChange={e => setEditForm({ ...editForm, email: e.target.value })} /></label>
              <label className="text-xs font-semibold">Employee ID<input className={inputCls} value={editForm.employee_id} onChange={e => setEditForm({ ...editForm, employee_id: e.target.value })} /></label>
              <label className="text-xs font-semibold">Department<input className={inputCls} value={editForm.department} onChange={e => setEditForm({ ...editForm, department: e.target.value })} /></label>
              <label className="text-xs font-semibold">Designation<input className={inputCls} value={editForm.designation} onChange={e => setEditForm({ ...editForm, designation: e.target.value })} /></label>
              <label className="text-xs font-semibold">Activation Date<input className={inputCls} type="date" value={editForm.activate_at} onChange={e => setEditForm({ ...editForm, activate_at: e.target.value })} /></label>
              <label className="text-xs font-semibold sm:col-span-2">Expiry Date<input className={inputCls} type="date" value={editForm.account_expires_at} onChange={e => setEditForm({ ...editForm, account_expires_at: e.target.value })} /></label>
            </div>
            <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={editForm.must_change_password} onChange={e => setEditForm({ ...editForm, must_change_password: e.target.checked })} className="accent-[#F97316]" /> Require password change on next login</label>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setEditTarget(null)} className={ghostBtn}>Cancel</button>
              <button type="submit" disabled={saving} className={primaryBtn}>{saving ? 'Saving…' : 'Save Changes'}</button>
            </div>
          </form>
        </div>
      )}

      {/* Reset Password Modal */}
      {resetTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4">
          <form onSubmit={handleResetPassword} className="w-full max-w-md rounded-2xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3">
            <h3 className="text-sm font-bold">Reset Password: {resetTarget.username}</h3>
            <div className="flex gap-1.5">
              <input className={inputCls} required minLength={8} value={newPassword} onChange={e => setNewPassword(e.target.value)} placeholder="Minimum 8 characters" />
              <button type="button" onClick={() => setNewPassword(generateTempPassword())} className={ghostBtn}>Gen</button>
            </div>
            <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={resetMustChange} onChange={e => setResetMustChange(e.target.checked)} className="accent-[#F97316]" /> Force password change on next login</label>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => { setResetTarget(null); setNewPassword('') }} className={ghostBtn}>Cancel</button>
              <button type="submit" disabled={saving} className={primaryBtn}>{saving ? 'Updating…' : 'Reset Password'}</button>
            </div>
          </form>
        </div>
      )}

      {/* Confirm Modal */}
      {confirmModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4">
          <div className="w-full max-w-md rounded-2xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3">
            <h3 className="text-sm font-bold">{confirmModal.title}</h3>
            <p className="text-xs text-[#737373]">{confirmModal.desc}</p>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setConfirmModal(null)} className={ghostBtn}>Cancel</button>
              <button type="button" onClick={executeConfirmedAction} className={primaryBtn}>Confirm</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
