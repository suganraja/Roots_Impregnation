import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Activity, AlertTriangle, Bell, CheckCircle2, Download, Edit3,
  FileSpreadsheet, KeyRound, Lock, LogOut, RefreshCw, Search, Shield,
  ShieldAlert, ShieldCheck, Unlock, UserCheck, UserCog, UserPlus,
  Users as UsersIcon, UserX, X,
} from 'lucide-react'
import { api, useAuth } from '../api.jsx'
import { formatIST } from '../time.js'
import UsersPage from './Users.jsx'

// 6 distinct, zero-overlap sections (Activity Logs & Audit/Reports merged to eliminate duplicate audit_logs tables)
const ALL_SECTIONS = [
  { id: 'overview', label: 'Overview', icon: Shield, roles: ['ADMIN', 'SUPER_ADMIN'] },
  { id: 'users', label: 'User Accounts', icon: UsersIcon, roles: ['ADMIN', 'SUPER_ADMIN'] },
  { id: 'admins', label: 'Admin Accounts', icon: UserCog, roles: ['SUPER_ADMIN'] },
  { id: 'super_admins', label: 'Super Admin Accounts', icon: ShieldCheck, roles: ['SUPER_ADMIN'] },
  { id: 'security', label: 'Security & Recovery', icon: ShieldAlert, roles: ['ADMIN', 'SUPER_ADMIN'] },
  { id: 'audit', label: 'Activity, Audit & Reports', icon: Activity, roles: ['ADMIN', 'SUPER_ADMIN'] },
]

const inputCls = 'w-full rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] px-3 py-2 text-xs text-[#171717] placeholder-[#737373] outline-none transition focus:border-[#F97316] focus:ring-2 focus:ring-[#F97316]/20'
const selectCls = 'rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] px-3 py-2 text-xs text-[#171717] outline-none transition focus:border-[#F97316] focus:ring-2 focus:ring-[#F97316]/20'
const primaryBtn = 'inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#F97316] px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-[#EA580C] disabled:cursor-not-allowed disabled:opacity-50'
const ghostBtn = 'inline-flex items-center justify-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] px-3 py-2 text-xs font-semibold text-[#171717] transition hover:border-[#FED7AA] hover:bg-[#FFF7ED] hover:text-[#EA580C] disabled:cursor-not-allowed disabled:opacity-50'
const iconBtn = 'rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] p-1.5 text-[#737373] transition hover:border-[#FED7AA] hover:bg-[#FFF7ED] hover:text-[#EA580C]'

function fmtDate(val) {
  if (!val) return 'Never'
  return formatIST(val)
}

function StatusBadge({ status }) {
  const st = String(status || 'ACTIVE').toUpperCase()
  const cls = st === 'ACTIVE' || st === 'RESOLVED'
    ? 'border-[#FED7AA] bg-[#FFF7ED] text-[#EA580C]'
    : st === 'LOCKED' || st === 'REJECTED' || st === 'CRITICAL' || st === 'HIGH'
      ? 'border-red-200 bg-red-50 text-red-700'
      : 'border-[#E5E7EB] bg-[#F8FAFC] text-[#737373]'
  return <span className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wide ${cls}`}>{st.replace('_', ' ')}</span>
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

function RoleAccountManager({ roleLabel, apiBase, listKey, isSuperAdminRole = false, notify }) {
  const [items, setItems] = useState([])
  const [activeCount, setActiveCount] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [search, setSearch] = useState('')
  const [showCreate, setShowCreate] = useState(false)
  const [createForm, setCreateForm] = useState({ username: '', full_name: '', email: '', employee_id: '', department: '', designation: '', password: '' })
  const [editTarget, setEditTarget] = useState(null)
  const [editForm, setEditForm] = useState({})
  const [resetTarget, setResetTarget] = useState(null)
  const [newPassword, setNewPassword] = useState('')
  const [confirmModal, setConfirmModal] = useState(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      const res = await api(`${apiBase}/`)
      const list = res?.[listKey] || []
      setItems(list)
      setActiveCount(res?.active_count ?? list.filter(x => x.is_active && !x.is_locked).length)
    } catch (err) {
      setLoadError(err.message || `Failed to load ${roleLabel} accounts`)
    } finally {
      setLoading(false)
    }
  }, [apiBase, listKey, roleLabel])

  useEffect(() => { load() }, [load])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return items
    return items.filter(a => `${a.full_name} ${a.username} ${a.email || ''} ${a.employee_id || ''} ${a.department || ''}`.toLowerCase().includes(q))
  }, [items, search])

  async function handleCreate(e) {
    e.preventDefault()
    setSaving(true)
    try {
      await api(`${apiBase}/`, { json: createForm })
      notify('success', `${roleLabel} account "${createForm.username}" created.`)
      setCreateForm({ username: '', full_name: '', email: '', employee_id: '', department: '', designation: '', password: '' })
      setShowCreate(false)
      await load()
    } catch (err) {
      notify('error', err.message || `Failed to create ${roleLabel}`)
    } finally {
      setSaving(false)
    }
  }

  async function handleEdit(e) {
    e.preventDefault()
    if (!editTarget) return
    setSaving(true)
    try {
      await api(`${apiBase}/${editTarget.id}`, { method: 'PATCH', json: editForm })
      notify('success', `${roleLabel} "${editTarget.username}" updated.`)
      setEditTarget(null)
      await load()
    } catch (err) {
      notify('error', err.message || 'Update failed')
    } finally {
      setSaving(false)
    }
  }

  async function handleReset(e) {
    e.preventDefault()
    if (!resetTarget) return
    setSaving(true)
    try {
      await api(`${apiBase}/${resetTarget.id}/reset-password`, { json: { password: newPassword, must_change_password: !isSuperAdminRole } })
      notify('success', `Password reset for "${resetTarget.username}".`)
      setResetTarget(null)
      setNewPassword('')
      await load()
    } catch (err) {
      notify('error', err.message || 'Password reset failed')
    } finally {
      setSaving(false)
    }
  }

  async function runConfirmed() {
    if (!confirmModal) return
    const { type, target } = confirmModal
    setConfirmModal(null)
    try {
      if (type === 'toggle') {
        await api(`${apiBase}/${target.id}`, { method: 'PATCH', json: { is_active: !target.is_active } })
        notify('success', `${roleLabel} "${target.username}" ${target.is_active ? 'deactivated' : 'activated'}.`)
      } else if (type === 'unlock') {
        await api(`${apiBase}/${target.id}/unlock`, { method: 'POST' })
        notify('success', `${roleLabel} "${target.username}" unlocked.`)
      } else if (type === 'force_logout') {
        await api(`${apiBase}/${target.id}/force-logout`, { method: 'POST' })
        notify('success', `Force logout recorded for "${target.username}".`)
      }
      await load()
    } catch (err) {
      notify('error', err.message || 'Action failed')
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm">
        <div>
          <h2 className="text-base font-bold text-[#171717]">{roleLabel} Accounts</h2>
          <p className="text-xs text-[#737373]">
            {isSuperAdminRole
              ? `Active Super Admins: ${activeCount}. The last active Super Admin is protected from deactivation.`
              : `Manage ${roleLabel} accounts. Restricted to Super Admin.`}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={load} className={ghostBtn}><RefreshCw size={13} className={loading ? 'animate-spin' : ''} /> Refresh</button>
          <button type="button" onClick={() => setShowCreate(v => !v)} className={primaryBtn}><UserPlus size={14} /> New {roleLabel}</button>
        </div>
      </div>

      {loadError && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">{loadError}</div>
      )}

      {showCreate && (
        <form onSubmit={handleCreate} className="rounded-xl border border-[#FED7AA] bg-[#FFF7ED]/50 p-4 shadow-sm space-y-3">
          <h3 className="text-sm font-bold text-[#171717]">Create {roleLabel} Account</h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <input className={inputCls} required placeholder="Username *" value={createForm.username} onChange={e => setCreateForm({ ...createForm, username: e.target.value })} />
            <input className={inputCls} required placeholder="Full Name *" value={createForm.full_name} onChange={e => setCreateForm({ ...createForm, full_name: e.target.value })} />
            <input className={inputCls} type="email" placeholder="Email" value={createForm.email} onChange={e => setCreateForm({ ...createForm, email: e.target.value })} />
            <input className={inputCls} placeholder="Employee ID" value={createForm.employee_id} onChange={e => setCreateForm({ ...createForm, employee_id: e.target.value })} />
            <input className={inputCls} placeholder="Department" value={createForm.department} onChange={e => setCreateForm({ ...createForm, department: e.target.value })} />
            <div className="flex gap-1.5">
              <input className={inputCls} required minLength={8} placeholder="Password (min 8) *" value={createForm.password} onChange={e => setCreateForm({ ...createForm, password: e.target.value })} />
              <button type="button" onClick={() => setCreateForm({ ...createForm, password: generateTempPassword() })} className={ghostBtn}>Gen</button>
            </div>
          </div>
          <div className="flex gap-2">
            <button type="submit" disabled={saving} className={primaryBtn}>{saving ? 'Creating…' : `Create ${roleLabel}`}</button>
            <button type="button" onClick={() => setShowCreate(false)} className={ghostBtn}>Cancel</button>
          </div>
        </form>
      )}

      <div className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] shadow-sm">
        <div className="flex items-center gap-2 border-b border-[#E5E7EB] p-3">
          <div className="relative max-w-sm flex-1">
            <Search size={14} className="absolute left-3 top-2.5 text-[#737373]" />
            <input value={search} onChange={e => setSearch(e.target.value)} placeholder={`Search ${roleLabel.toLowerCase()} accounts…`} className={`${inputCls} pl-8`} />
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-xs">
            <thead className="border-b border-[#E5E7EB] bg-[#F8FAFC] uppercase text-[#737373]">
              <tr>
                <th className="px-4 py-2.5">Account</th>
                <th className="px-4 py-2.5">Department</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Failed Logins</th>
                <th className="px-4 py-2.5">Last Login</th>
                <th className="px-4 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5E7EB]">
              {!loading && !loadError && filtered.length === 0 && (
                <tr><td colSpan={6} className="px-4 py-8 text-center text-[#737373]">No {roleLabel} accounts found.</td></tr>
              )}
              {filtered.map(item => {
                const isLastActiveSA = isSuperAdminRole && item.is_active && activeCount <= 1
                return (
                  <tr key={item.id} className="hover:bg-[#FFF7ED]/50">
                    <td className="px-4 py-2.5">
                      <div className="font-semibold text-[#171717]">{item.full_name}</div>
                      <div className="text-[11px] text-[#737373]">{item.username}{item.email ? ` · ${item.email}` : ''}</div>
                    </td>
                    <td className="px-4 py-2.5 text-[#737373]">{item.department || '—'}</td>
                    <td className="px-4 py-2.5">
                      <div className="flex items-center gap-1.5">
                        <StatusBadge status={item.account_status} />
                        {isLastActiveSA && <span className="rounded bg-[#171717] px-1.5 py-0.5 text-[10px] font-semibold text-white">Protected</span>}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[#171717]">{item.failed_login_attempts || 0}</td>
                    <td className="px-4 py-2.5 font-mono text-[#737373]">{fmtDate(item.last_login_at)}</td>
                    <td className="px-4 py-2.5">
                      <div className="flex justify-end gap-1">
                        <button type="button" title="Edit Profile" onClick={() => { setEditTarget(item); setEditForm({ full_name: item.full_name || '', email: item.email || '', employee_id: item.employee_id || '', department: item.department || '', designation: item.designation || '' }) }} className={iconBtn}><Edit3 size={13} /></button>
                        <button type="button" title="Reset Password" onClick={() => { setResetTarget(item); setNewPassword('') }} className={iconBtn}><KeyRound size={13} /></button>
                        {item.is_locked && <button type="button" title="Unlock" onClick={() => setConfirmModal({ type: 'unlock', target: item, title: `Unlock ${item.username}?`, desc: 'Clears account lock and resets failed login attempts.' })} className={iconBtn}><Unlock size={13} /></button>}
                        <button
                          type="button"
                          disabled={isLastActiveSA}
                          title={isLastActiveSA ? 'Last active Super Admin cannot be deactivated' : (item.is_active ? 'Deactivate' : 'Activate')}
                          onClick={() => setConfirmModal({ type: 'toggle', target: item, title: `${item.is_active ? 'Deactivate' : 'Activate'} ${item.username}?`, desc: 'Updates account status and logs an audit entry.' })}
                          className={`${iconBtn} disabled:cursor-not-allowed disabled:opacity-40`}
                        >
                          {item.is_active ? <UserX size={13} /> : <UserCheck size={13} />}
                        </button>
                        <button type="button" title="Force Logout" onClick={() => setConfirmModal({ type: 'force_logout', target: item, title: `Force Logout ${item.username}?`, desc: 'Records forced session termination.' })} className="rounded-lg border border-[#E5E7EB] p-1.5 text-[#737373] hover:border-red-300 hover:bg-red-50 hover:text-red-600"><LogOut size={13} /></button>
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {editTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4">
          <form onSubmit={handleEdit} className="w-full max-w-md rounded-2xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3">
            <h3 className="text-sm font-bold text-[#171717]">Edit {roleLabel}: {editTarget.username}</h3>
            <input className={inputCls} required placeholder="Full Name" value={editForm.full_name} onChange={e => setEditForm({ ...editForm, full_name: e.target.value })} />
            <input className={inputCls} type="email" placeholder="Email" value={editForm.email} onChange={e => setEditForm({ ...editForm, email: e.target.value })} />
            <input className={inputCls} placeholder="Employee ID" value={editForm.employee_id} onChange={e => setEditForm({ ...editForm, employee_id: e.target.value })} />
            <input className={inputCls} placeholder="Department" value={editForm.department} onChange={e => setEditForm({ ...editForm, department: e.target.value })} />
            <input className={inputCls} placeholder="Designation" value={editForm.designation} onChange={e => setEditForm({ ...editForm, designation: e.target.value })} />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setEditTarget(null)} className={ghostBtn}>Cancel</button>
              <button type="submit" disabled={saving} className={primaryBtn}>{saving ? 'Saving…' : 'Save'}</button>
            </div>
          </form>
        </div>
      )}

      {resetTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4">
          <form onSubmit={handleReset} className="w-full max-w-md rounded-2xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3">
            <h3 className="text-sm font-bold text-[#171717]">Reset Password: {resetTarget.username}</h3>
            <div className="flex gap-1.5">
              <input className={inputCls} required minLength={8} value={newPassword} onChange={e => setNewPassword(e.target.value)} placeholder="Minimum 8 characters" />
              <button type="button" onClick={() => setNewPassword(generateTempPassword())} className={ghostBtn}>Gen</button>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setResetTarget(null)} className={ghostBtn}>Cancel</button>
              <button type="submit" disabled={saving} className={primaryBtn}>{saving ? 'Updating…' : 'Reset Password'}</button>
            </div>
          </form>
        </div>
      )}

      {confirmModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4">
          <div className="w-full max-w-md rounded-2xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3">
            <h3 className="text-sm font-bold text-[#171717]">{confirmModal.title}</h3>
            <p className="text-xs text-[#737373]">{confirmModal.desc}</p>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setConfirmModal(null)} className={ghostBtn}>Cancel</button>
              <button type="button" onClick={runConfirmed} className={primaryBtn}>Confirm</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default function AdministrationSecurity() {
  const { user } = useAuth()
  const isSuperAdmin = user?.role === 'SUPER_ADMIN'
  const sections = useMemo(() => ALL_SECTIONS.filter(s => s.roles.includes(user?.role || '')), [user?.role])
  const [active, setActive] = useState('overview')
  const [toast, setToast] = useState(null)

  // Overview state (strictly real backend state with honest loading/error handling)
  const [overview, setOverview] = useState(null)
  const [overviewAlerts, setOverviewAlerts] = useState([])
  const [overviewLoading, setOverviewLoading] = useState(true)
  const [overviewError, setOverviewError] = useState(null)

  // Security & Recovery state
  const [recoveryItems, setRecoveryItems] = useState([])
  const [secNotifications, setSecNotifications] = useState([])
  const [expiringSoon, setExpiringSoon] = useState([])
  const [expiredAccounts, setExpiredAccounts] = useState([])
  const [lockedUsers, setLockedUsers] = useState([])
  const [securityLoading, setSecurityLoading] = useState(false)
  const [securityError, setSecurityError] = useState(null)

  // Unified Activity, Audit & Reports state
  const [auditRows, setAuditRows] = useState({ items: [], total: 0, page: 1 })
  const [auditQuery, setAuditQuery] = useState('')
  const [auditAction, setAuditAction] = useState('')
  const [auditDateFrom, setAuditDateFrom] = useState('')
  const [auditDateTo, setAuditDateTo] = useState('')
  const [auditPage, setAuditPage] = useState(1)
  const [auditLoading, setAuditLoading] = useState(false)
  const [auditError, setAuditError] = useState(null)
  const [auditDetail, setAuditDetail] = useState(null)

  const notify = useCallback((kind, text) => {
    setToast({ kind, text, id: Date.now() })
    setTimeout(() => setToast(t => (t && Date.now() - t.id >= 4000 ? null : t)), 4500)
  }, [])

  const loadOverview = useCallback(async () => {
    setOverviewLoading(true)
    setOverviewError(null)
    try {
      const [ov, uOv] = await Promise.all([
        api('/api/super-admins/overview'),
        api('/api/users/overview'),
      ])
      setOverview(ov?.counts || null)
      setOverviewAlerts((uOv?.security_notifications || []).filter(n => n.severity === 'CRITICAL' || n.severity === 'HIGH').slice(0, 5))
    } catch (err) {
      setOverviewError(err.message || 'Unable to load administration overview from backend.')
      setOverview(null)
      setOverviewAlerts([])
    } finally {
      setOverviewLoading(false)
    }
  }, [])

  const loadSecurity = useCallback(async () => {
    setSecurityLoading(true)
    setSecurityError(null)
    try {
      const [rec, uOv, uList] = await Promise.all([
        api('/api/auth/recovery/requests'),
        api('/api/users/overview'),
        api('/api/users/?status=LOCKED'),
      ])
      setRecoveryItems(rec?.requests || [])
      setSecNotifications(uOv?.security_notifications || [])
      setExpiringSoon(uOv?.expiring_soon || [])
      setExpiredAccounts(uOv?.expired_accounts || [])
      setLockedUsers(uList?.users || [])
    } catch (err) {
      setSecurityError(err.message || 'Unable to load security and recovery data.')
    } finally {
      setSecurityLoading(false)
    }
  }, [])

  const loadAudit = useCallback(async () => {
    setAuditLoading(true)
    setAuditError(null)
    try {
      const p = new URLSearchParams({ page: String(auditPage), page_size: '30' })
      if (auditQuery.trim()) p.set('q', auditQuery.trim())
      if (auditAction) p.set('action', auditAction)
      if (auditDateFrom) p.set('date_from', auditDateFrom)
      if (auditDateTo) p.set('date_to', auditDateTo)
      const url = isSuperAdmin ? `/api/audit?${p.toString()}` : `/api/users/audit-logs?${p.toString()}`
      const res = await api(url)
      setAuditRows(res || { items: [], total: 0, page: 1 })
    } catch (err) {
      setAuditError(err.message || 'Unable to load activity and audit logs.')
    } finally {
      setAuditLoading(false)
    }
  }, [auditPage, auditQuery, auditAction, auditDateFrom, auditDateTo, isSuperAdmin])

  useEffect(() => { loadOverview() }, [loadOverview])
  useEffect(() => { if (active === 'security') loadSecurity() }, [active, loadSecurity])
  useEffect(() => { if (active === 'audit') loadAudit() }, [active, loadAudit])

  async function reviewRecovery(id, status) {
    try {
      await api(`/api/auth/recovery/requests/${id}`, { method: 'PATCH', json: { status, resolution_note: `Reviewed by ${user?.username}` } })
      notify('success', `Recovery request marked ${status}.`)
      loadSecurity()
      loadOverview()
    } catch (err) {
      notify('error', err.message || 'Review failed')
    }
  }

  async function unlockUser(id, username) {
    try {
      await api(`/api/users/${id}/unlock`, { method: 'POST' })
      notify('success', `Account "${username}" unlocked.`)
      loadSecurity()
      loadOverview()
    } catch (err) {
      notify('error', err.message || 'Unlock failed')
    }
  }

  async function ackAlert(eventId) {
    try {
      await api(`/api/users/security-notifications/${eventId}/acknowledge`, { method: 'POST' })
      notify('success', `Alert #${eventId} acknowledged.`)
      loadSecurity()
    } catch (err) {
      notify('error', err.message || 'Could not acknowledge alert')
    }
  }

  return (
    <div className="space-y-4 bg-[#F8FAFC] text-[#171717]">
      {/* Single Primary Section Bar (6 distinct sections) */}
      <nav className="flex flex-wrap items-center gap-2 rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-3 shadow-sm">
        {sections.map(sec => {
          const Icon = sec.icon
          const isActive = active === sec.id
          return (
            <button
              key={sec.id}
              type="button"
              onClick={() => setActive(sec.id)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                isActive
                  ? 'border-[#F97316] bg-[#F97316] text-white shadow-sm'
                  : 'border-[#E5E7EB] bg-[#FFFFFF] text-[#737373] hover:border-[#FED7AA] hover:bg-[#FFF7ED] hover:text-[#171717]'
              }`}
            >
              <Icon size={14} /> {sec.label}
            </button>
          )
        })}
      </nav>

      {toast && (
        <div role={toast.kind === 'error' ? 'alert' : 'status'} className={`fixed right-5 top-5 z-50 flex items-center gap-2 rounded-xl border bg-[#FFFFFF] px-4 py-3 text-xs font-semibold shadow-xl ${toast.kind === 'error' ? 'border-red-300 text-red-700' : 'border-[#FED7AA] text-[#171717]'}`}>
          {toast.kind === 'error' ? <AlertTriangle size={15} className="text-red-600" /> : <CheckCircle2 size={15} className="text-[#F97316]" />}
          <span>{toast.text}</span>
          <button type="button" onClick={() => setToast(null)} className="ml-2 text-[#737373] hover:text-[#171717]"><X size={14} /></button>
        </div>
      )}

      {/* 1. OVERVIEW (High-level summary ONLY — real loading/error states, zero fake zeros) */}
      {active === 'overview' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-[#171717]">Administration Summary</h2>
            <button type="button" onClick={loadOverview} disabled={overviewLoading} className={ghostBtn}>
              <RefreshCw size={13} className={overviewLoading ? 'animate-spin text-[#F97316]' : ''} /> Refresh
            </button>
          </div>

          {overviewError ? (
            <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-xs font-medium text-red-700">
              {overviewError}
            </div>
          ) : overviewLoading || !overview ? (
            <div className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-6 text-center text-xs text-[#737373]">Loading live administration metrics…</div>
          ) : (
            <>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                {[
                  { label: 'Total Users', value: overview.total_users, icon: UsersIcon, tab: 'users' },
                  ...(isSuperAdmin ? [
                    { label: 'Total Admins', value: overview.total_admins, icon: UserCog, tab: 'admins' },
                    { label: 'Total Super Admins', value: overview.total_super_admins, icon: ShieldCheck, tab: 'super_admins' },
                  ] : []),
                  { label: 'Locked Accounts', value: overview.locked_accounts, icon: Lock, tab: 'security', alert: overview.locked_accounts > 0 },
                  { label: 'Pending Recovery', value: overview.pending_recovery_requests, icon: KeyRound, tab: 'security', alert: overview.pending_recovery_requests > 0 },
                ].map(card => {
                  const Icon = card.icon
                  return (
                    <button
                      key={card.label}
                      type="button"
                      onClick={() => setActive(card.tab)}
                      className={`rounded-xl border bg-[#FFFFFF] p-4 text-left shadow-sm transition hover:border-[#F97316] ${card.alert ? 'border-red-200' : 'border-[#E5E7EB]'}`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div>
                          <p className="text-[11px] font-semibold uppercase tracking-wide text-[#737373]">{card.label}</p>
                          <p className={`mt-1 text-2xl font-bold tabular-nums ${card.alert ? 'text-red-600' : 'text-[#171717]'}`}>{card.value}</p>
                        </div>
                        <span className={`rounded-lg border p-2 ${card.alert ? 'border-red-200 bg-red-50 text-red-600' : 'border-[#FED7AA] bg-[#FFF7ED] text-[#F97316]'}`}><Icon size={18} /></span>
                      </div>
                    </button>
                  )
                })}
              </div>

              <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="flex items-center gap-2 text-sm font-bold text-[#171717]"><Bell size={15} className="text-[#F97316]" /> Recent Critical Security Alerts</h3>
                  <button type="button" onClick={() => setActive('security')} className="text-xs font-semibold text-[#EA580C] hover:underline">Open Security &amp; Recovery</button>
                </div>
                {overviewAlerts.length === 0 ? (
                  <p className="text-xs text-[#737373]">No critical or high-severity security alerts recorded.</p>
                ) : (
                  <div className="space-y-1.5 text-xs">
                    {overviewAlerts.map(a => (
                      <div key={a.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50/40 px-3 py-2">
                        <div className="flex items-center gap-2">
                          <StatusBadge status={a.severity} />
                          <span className="font-mono font-semibold text-[#171717]">{a.action}</span>
                          <span className="text-[#737373]">({a.actor_username || `#${a.target_user_id}`})</span>
                        </div>
                        <span className="font-mono text-[11px] text-[#737373]">{fmtDate(a.created_at)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      )}

      {/* 2. USER ACCOUNTS (embedded = NO duplicate KPI strip or sub-tabs) */}
      {active === 'users' && <UsersPage embedded />}

      {/* 3. ADMIN ACCOUNTS (SUPER_ADMIN only) */}
      {active === 'admins' && isSuperAdmin && (
        <RoleAccountManager roleLabel="Admin" apiBase="/api/admins" listKey="admins" notify={notify} />
      )}

      {/* 4. SUPER ADMIN ACCOUNTS (SUPER_ADMIN only) */}
      {active === 'super_admins' && isSuperAdmin && (
        <RoleAccountManager roleLabel="Super Admin" apiBase="/api/super-admins" listKey="super_admins" isSuperAdminRole notify={notify} />
      )}

      {/* 5. SECURITY & RECOVERY (Operational Workspace) */}
      {active === 'security' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-[#171717]">Security &amp; Recovery Workspace</h2>
            <button type="button" onClick={loadSecurity} disabled={securityLoading} className={ghostBtn}>
              <RefreshCw size={13} className={securityLoading ? 'animate-spin' : ''} /> Refresh
            </button>
          </div>
          {securityError && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700">{securityError}</div>}

          <div className="grid gap-4 lg:grid-cols-2">
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
              <h3 className="text-sm font-bold">Locked Accounts ({lockedUsers.length})</h3>
              {lockedUsers.map(u => (
                <div key={u.id} className="flex items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50/40 px-3 py-2 text-xs">
                  <div><strong className="text-[#171717]">{u.username}</strong><span className="ml-2 text-[#737373]">{u.failed_login_attempts} failed attempts</span></div>
                  <button type="button" onClick={() => unlockUser(u.id, u.username)} className={primaryBtn}><Unlock size={12} /> Unlock</button>
                </div>
              ))}
              {!lockedUsers.length && <p className="text-xs text-[#737373]">No locked user accounts.</p>}
            </section>

            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
              <h3 className="text-sm font-bold">Password Recovery Requests ({recoveryItems.filter(r => r.status === 'PENDING').length} pending)</h3>
              {recoveryItems.map(r => (
                <div key={r.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] px-3 py-2 text-xs">
                  <div><strong>{r.username}</strong> <StatusBadge status={r.status} /><div className="text-[11px] text-[#737373]">{fmtDate(r.created_at)}</div></div>
                  {r.status === 'PENDING' && (
                    <div className="flex gap-1.5">
                      <button type="button" onClick={() => reviewRecovery(r.id, 'RESOLVED')} className={primaryBtn}>Approve</button>
                      <button type="button" onClick={() => reviewRecovery(r.id, 'REJECTED')} className={ghostBtn}>Reject</button>
                    </div>
                  )}
                </div>
              ))}
              {!recoveryItems.length && <p className="text-xs text-[#737373]">No password recovery requests.</p>}
            </section>
          </div>

          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
            <h3 className="text-sm font-bold">Security Incidents &amp; Acknowledgements</h3>
            <div className="max-h-72 space-y-1.5 overflow-auto text-xs">
              {secNotifications.map(n => (
                <div key={n.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] px-3 py-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge status={n.severity} />
                    <span className="font-mono font-semibold text-[#EA580C]">{n.action}</span>
                    <span className="text-[#737373]">{n.actor_username || `#${n.target_user_id}`} · {fmtDate(n.created_at)}</span>
                  </div>
                  {n.acknowledged
                    ? <span className="text-[11px] font-semibold text-[#737373]">Acknowledged</span>
                    : <button type="button" onClick={() => ackAlert(n.id)} className={ghostBtn}>Acknowledge</button>}
                </div>
              ))}
              {!secNotifications.length && <p className="text-[#737373]">No security incidents recorded.</p>}
            </div>
          </section>

          <div className="grid gap-4 lg:grid-cols-2">
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
              <h3 className="text-sm font-bold">Expiring Accounts (Next 30d)</h3>
              {expiringSoon.map(u => <div key={u.id} className="rounded-lg border border-[#FED7AA] bg-[#FFF7ED]/50 px-3 py-2 text-xs"><strong>{u.username}</strong> — Expires {fmtDate(u.account_expires_at)}</div>)}
              {!expiringSoon.length && <p className="text-xs text-[#737373]">No expiring accounts.</p>}
            </section>
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
              <h3 className="text-sm font-bold">Expired Accounts</h3>
              {expiredAccounts.map(u => <div key={u.id} className="rounded-lg border border-red-200 bg-red-50/40 px-3 py-2 text-xs"><strong>{u.username}</strong> — Expired {fmtDate(u.account_expires_at)}</div>)}
              {!expiredAccounts.length && <p className="text-xs text-[#737373]">No expired accounts.</p>}
            </section>
          </div>
        </div>
      )}

      {/* 6. UNIFIED ACTIVITY, AUDIT & REPORTS (Single chronological table + CSV/XLSX exports) */}
      {active === 'audit' && (
        <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5E7EB] p-3">
            <div className="flex flex-wrap items-center gap-2">
              <input value={auditQuery} onChange={e => { setAuditQuery(e.target.value); setAuditPage(1) }} placeholder="Search actor, action, target…" className={`${inputCls} max-w-[200px]`} />
              <select value={auditAction} onChange={e => { setAuditAction(e.target.value); setAuditPage(1) }} className={selectCls}>
                <option value="">All Actions</option>
                {['LOGIN', 'LOGIN_FAILED', 'LOGOUT', 'USER_CREATED', 'USER_UPDATED', 'USER_PASSWORD_RESET', 'ADMIN_CREATED', 'SUPER_ADMIN_CREATED', 'ACCOUNT_AUTO_LOCKED', 'USER_UNLOCKED'].map(a => <option key={a} value={a}>{a}</option>)}
              </select>
              <input type="date" value={auditDateFrom} onChange={e => { setAuditDateFrom(e.target.value); setAuditPage(1) }} className={selectCls} />
              <input type="date" value={auditDateTo} onChange={e => { setAuditDateTo(e.target.value); setAuditPage(1) }} className={selectCls} />
              <button type="button" onClick={loadAudit} disabled={auditLoading} className={ghostBtn}><RefreshCw size={13} className={auditLoading ? 'animate-spin' : ''} /> Refresh</button>
            </div>
            <div className="flex flex-wrap gap-2">
              <a href="/api/users/export.xlsx" className={primaryBtn}><FileSpreadsheet size={13} /> Users XLSX</a>
              <a href="/api/users/export.csv" className={ghostBtn}><Download size={13} /> Users CSV</a>
              {isSuperAdmin && <a href="/api/audit/export.csv" className={ghostBtn}><Download size={13} /> Audit CSV</a>}
            </div>
          </div>

          {auditError && <div role="alert" className="m-3 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">{auditError}</div>}

          <div className="overflow-x-auto">
            <table className="w-full min-w-[840px] text-left text-xs">
              <thead className="border-b border-[#E5E7EB] bg-[#F8FAFC] uppercase text-[#737373]">
                <tr>
                  <th className="px-3 py-2.5">Event ID</th>
                  <th className="px-3 py-2.5">Actor</th>
                  <th className="px-3 py-2.5">Target</th>
                  <th className="px-3 py-2.5">Activity</th>
                  <th className="px-3 py-2.5">Timestamp</th>
                  <th className="px-3 py-2.5">Status</th>
                  <th className="px-3 py-2.5">IP</th>
                  <th className="px-3 py-2.5">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5E7EB]">
                {(auditRows.items || []).map(a => (
                  <tr key={a.id} onClick={() => setAuditDetail(a)} className="cursor-pointer hover:bg-[#FFF7ED]/50">
                    <td className="px-3 py-2 font-mono text-[#737373]">#{a.id}</td>
                    <td className="px-3 py-2 font-semibold text-[#171717]">{a.actor || a.actor_username || 'system'}</td>
                    <td className="px-3 py-2 font-mono text-[#737373]">{a.target_type || a.resource_type} #{a.target_id || a.resource_id}</td>
                    <td className="px-3 py-2 font-mono font-semibold text-[#EA580C]">{a.action}</td>
                    <td className="px-3 py-2 font-mono text-[#737373]">{fmtDate(a.created_at)}</td>
                    <td className="px-3 py-2"><StatusBadge status={a.result || a.status || 'SUCCESS'} /></td>
                    <td className="px-3 py-2 font-mono text-[#737373]">{a.ip_address || (a.details || {}).ip || '—'}</td>
                    <td className="max-w-[180px] truncate px-3 py-2 font-mono text-[11px] text-[#737373]">{JSON.stringify(a.details || {})}</td>
                  </tr>
                ))}
                {!auditLoading && !auditError && !(auditRows.items || []).length && (
                  <tr><td colSpan={8} className="px-4 py-8 text-center text-[#737373]">No activity or audit events found.</td></tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-between border-t border-[#E5E7EB] bg-[#F8FAFC] px-4 py-2.5 text-xs text-[#737373]">
            <span>Total: <strong className="text-[#171717]">{auditRows.total || 0}</strong></span>
            <div className="flex items-center gap-2">
              <button type="button" disabled={auditPage <= 1} onClick={() => setAuditPage(p => p - 1)} className={ghostBtn}>Prev</button>
              <span className="font-mono font-semibold text-[#171717]">Page {auditPage}</span>
              <button type="button" disabled={(auditRows.items || []).length < 30} onClick={() => setAuditPage(p => p + 1)} className={ghostBtn}>Next</button>
            </div>
          </div>
        </section>
      )}

      {auditDetail && (
        <div className="fixed inset-0 z-40 flex justify-end bg-black/30">
          <aside className="flex h-full w-full max-w-md flex-col overflow-y-auto border-l border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-[#E5E7EB] pb-2">
              <h3 className="text-sm font-bold">Event Detail #{auditDetail.id}</h3>
              <button type="button" onClick={() => setAuditDetail(null)}><X size={18} className="text-[#737373]" /></button>
            </div>
            <p><span className="text-[#737373]">Action:</span> <strong className="font-mono text-[#EA580C]">{auditDetail.action}</strong></p>
            <p><span className="text-[#737373]">Actor:</span> <strong>{auditDetail.actor || auditDetail.actor_username || 'system'}</strong></p>
            <p><span className="text-[#737373]">Timestamp:</span> <strong className="font-mono">{fmtDate(auditDetail.created_at)}</strong></p>
            <pre className="overflow-auto rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] p-3 font-mono text-[11px]">{JSON.stringify(auditDetail.details || {}, null, 2)}</pre>
          </aside>
        </div>
      )}
    </div>
  )
}
