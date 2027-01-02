import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Activity, AlertTriangle, Bell, CheckCircle2, Download, Edit3, Eye,
  FileSpreadsheet, KeyRound, Lock, LogOut, RefreshCw, Search, Shield,
  ShieldAlert, ShieldCheck, Unlock, UserCheck, UserCog, UserPlus,
  Users as UsersIcon, UserX, X,
} from 'lucide-react'
import { api, useAuth } from '../api.jsx'
import { formatIST } from '../time.js'
import UsersPage from './Users.jsx'
import RoleActivityPanel from '../components/RoleActivityPanel.jsx'

const ALL_SECTIONS = [
  { id: 'overview', label: 'Overview', icon: Shield, roles: ['ADMIN', 'SUPER_ADMIN'] },
  { id: 'users', label: 'User Accounts', icon: UsersIcon, roles: ['ADMIN', 'SUPER_ADMIN'] },
  { id: 'admins', label: 'Admin Accounts', icon: UserCog, roles: ['SUPER_ADMIN'] },
  { id: 'super_admins', label: 'Super Admin Accounts', icon: ShieldCheck, roles: ['SUPER_ADMIN'] },
  { id: 'security', label: 'Security & Recovery', icon: ShieldAlert, roles: ['ADMIN', 'SUPER_ADMIN'] },
  { id: 'audit', label: 'Activity, Audit & Reports', icon: Activity, roles: ['ADMIN', 'SUPER_ADMIN'] },
]

const REPORT_OPTIONS = [
  { group: 'User Reports', items: [
    ['all_users', 'All Users'], ['active_users', 'Active Users'], ['deactivated_users', 'Deactivated Users'],
    ['locked_users', 'Locked Users'], ['expired_users', 'Expired Users'],
    ['department_users', 'Department-wise Users'], ['new_users', 'Newly Created Users (30d)'],
  ]},
  { group: 'Admin Reports', roles: ['SUPER_ADMIN'], items: [
    ['all_admins', 'All Admins'], ['active_admins', 'Active Admins'], ['deactivated_admins', 'Deactivated Admins'],
    ['locked_admins', 'Locked Admins'], ['expired_admins', 'Expired Admins'], ['new_admins', 'Newly Created Admins (30d)'],
  ]},
  { group: 'Super Admin Reports', roles: ['SUPER_ADMIN'], items: [
    ['all_super_admins', 'All Super Admins'], ['active_super_admins', 'Active Super Admins'],
    ['deactivated_super_admins', 'Deactivated Super Admins'], ['locked_super_admins', 'Locked Super Admins'],
    ['expired_super_admins', 'Expired Super Admins'], ['new_super_admins', 'Newly Created Super Admins (30d)'],
  ]},
  { group: 'Consolidated Reports', items: [
    ['all_accounts', 'Complete Administration Report'], ['all_active', 'All Active Accounts'],
    ['all_deactivated', 'All Deactivated Accounts'], ['all_locked', 'All Locked Accounts'],
    ['all_expired', 'All Expired Accounts'], ['role_summary', 'Role-wise Account Summary'],
    ['department_summary', 'Department-wise Account Summary'], ['creation_history', 'Account Creation History'],
  ]},
  { group: 'Security Reports', items: [
    ['failed_logins', 'Failed Login Report'], ['account_lockouts', 'Account Lockout Report'],
    ['password_resets', 'Password Reset Report'], ['account_unlocks', 'Account Unlock Report'],
    ['force_logouts', 'Force Logout Report'], ['security_incidents', 'Security Incident Report'],
    ['password_recovery', 'Password Recovery Report'],
  ]},
  { group: 'Activity Reports', items: [
    ['login_history', 'Login History'], ['logout_history', 'Logout History'],
    ['account_creation_events', 'Account Creation Events'], ['profile_modifications', 'Profile Modifications'],
    ['activation_events', 'Activation / Deactivation'], ['admin_actions', 'Administrative Actions'],
  ]},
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
  const cls = st === 'ACTIVE' || st === 'RESOLVED' || st === 'SUCCESS'
    ? 'border-[#FED7AA] bg-[#FFF7ED] text-[#EA580C]'
    : st === 'LOCKED' || st === 'REJECTED' || st === 'EXPIRED' || st === 'CRITICAL' || st === 'HIGH' || st === 'FAILURE'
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

function RoleStatCard({ title, stats, icon: Icon, onClick }) {
  if (!stats) return null
  return (
    <button type="button" onClick={onClick} className="w-full rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 text-left shadow-sm transition hover:border-[#F97316]">
      <div className="flex items-center justify-between border-b border-[#F8FAFC] pb-2">
        <span className="text-xs font-bold uppercase tracking-wide text-[#171717]">{title}</span>
        <span className="rounded-lg border border-[#FED7AA] bg-[#FFF7ED] p-1.5 text-[#F97316]"><Icon size={15} /></span>
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
        <div><p className="text-[10px] text-[#737373]">Total</p><p className="text-lg font-bold text-[#171717]">{stats.total}</p></div>
        <div><p className="text-[10px] text-[#737373]">Active</p><p className="text-lg font-bold text-[#EA580C]">{stats.active}</p></div>
        <div><p className="text-[10px] text-[#737373]">Deactivated</p><p className="font-semibold text-[#171717]">{stats.deactivated}</p></div>
        <div><p className="text-[10px] text-[#737373]">Locked</p><p className={`font-semibold ${stats.locked > 0 ? 'text-red-600' : 'text-[#171717]'}`}>{stats.locked}</p></div>
      </div>
    </button>
  )
}

function RoleAccountManager({ roleLabel, apiBase, listKey, isSuperAdminRole = false, notify }) {
  const [items, setItems] = useState([])
  const [activeCount, setActiveCount] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [page, setPage] = useState(1)
  const pageSize = 10

  const [showCreate, setShowCreate] = useState(false)
  const [createForm, setCreateForm] = useState({ username: '', full_name: '', email: '', employee_id: '', department: '', designation: '', password: '' })
  const [detailTarget, setDetailTarget] = useState(null)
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
      setLoadError(err?.status === 404
        ? `Route ${apiBase}/ is not loaded on the running backend. Restart Uvicorn (reload=False) to activate it.`
        : (err.message || `Failed to load ${roleLabel} accounts`))
    } finally {
      setLoading(false)
    }
  }, [apiBase, listKey, roleLabel])

  useEffect(() => { load() }, [load])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return items.filter(a => {
      const st = a.account_status || (a.is_locked ? 'LOCKED' : (a.is_active ? 'ACTIVE' : 'DEACTIVATED'))
      if (statusFilter && st !== statusFilter) return false
      if (!q) return true
      return `${a.full_name} ${a.username} ${a.email || ''} ${a.employee_id || ''} ${a.department || ''} ${a.designation || ''}`.toLowerCase().includes(q)
    })
  }, [items, search, statusFilter])

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize))
  const paged = filtered.slice((page - 1) * pageSize, page * pageSize)

  async function handleCreate(e) {
    e.preventDefault()
    setSaving(true)
    try {
      await api(`${apiBase}/`, { json: createForm })
      notify('success', `${roleLabel} account "${createForm.username}" created.`)
      setCreateForm({ username: '', full_name: '', email: '', employee_id: '', department: '', designation: '', password: '' })
      setShowCreate(false)
      await load()
    } catch (err) { notify('error', err.message || `Failed to create ${roleLabel}`) }
    finally { setSaving(false) }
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
    } catch (err) { notify('error', err.message || 'Update failed') }
    finally { setSaving(false) }
  }

  async function handleReset(e) {
    e.preventDefault()
    if (!resetTarget) return
    setSaving(true)
    try {
      await api(`${apiBase}/${resetTarget.id}/reset-password`, { json: { password: newPassword, must_change_password: !isSuperAdminRole } })
      notify('success', `Password reset for "${resetTarget.username}". Older sessions invalidated.`)
      setResetTarget(null)
      setNewPassword('')
      await load()
    } catch (err) { notify('error', err.message || 'Password reset failed') }
    finally { setSaving(false) }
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
        notify('success', `Active sessions revoked for "${target.username}".`)
      }
      await load()
    } catch (err) { notify('error', err.message || 'Action failed') }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm">
        <div>
          <h2 className="text-base font-bold text-[#171717]">{roleLabel} Accounts</h2>
          <p className="text-xs text-[#737373]">
            {isSuperAdminRole
              ? `Active Super Admins: ${activeCount}. Last active Super Admin is protected from deactivation.`
              : `Manage ${roleLabel} accounts. Strictly restricted to Super Admin.`}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={load} className={ghostBtn}><RefreshCw size={13} className={loading ? 'animate-spin' : ''} /> Refresh</button>
          <button type="button" onClick={() => setShowCreate(v => !v)} className={primaryBtn}><UserPlus size={14} /> New {roleLabel}</button>
        </div>
      </div>

      {loadError && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">{loadError}</div>}

      {showCreate && (
        <form onSubmit={handleCreate} className="rounded-xl border border-[#FED7AA] bg-[#FFF7ED]/50 p-4 shadow-sm space-y-3">
          <h3 className="text-sm font-bold text-[#171717]">Create {roleLabel} Account</h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <input className={inputCls} required placeholder="Username *" value={createForm.username} onChange={e => setCreateForm({ ...createForm, username: e.target.value })} />
            <input className={inputCls} required placeholder="Full Name *" value={createForm.full_name} onChange={e => setCreateForm({ ...createForm, full_name: e.target.value })} />
            <input className={inputCls} type="email" placeholder="Email" value={createForm.email} onChange={e => setCreateForm({ ...createForm, email: e.target.value })} />
            <input className={inputCls} placeholder="Employee ID" value={createForm.employee_id} onChange={e => setCreateForm({ ...createForm, employee_id: e.target.value })} />
            <input className={inputCls} placeholder="Department" value={createForm.department} onChange={e => setCreateForm({ ...createForm, department: e.target.value })} />
            <input className={inputCls} placeholder="Designation" value={createForm.designation} onChange={e => setCreateForm({ ...createForm, designation: e.target.value })} />
            <div className="flex gap-1.5 sm:col-span-2 lg:col-span-3">
              <input className={inputCls} required minLength={8} placeholder="Password (min 8 chars) *" value={createForm.password} onChange={e => setCreateForm({ ...createForm, password: e.target.value })} />
              <button type="button" onClick={() => setCreateForm({ ...createForm, password: generateTempPassword() })} className={ghostBtn}>Generate</button>
            </div>
          </div>
          <div className="flex gap-2">
            <button type="submit" disabled={saving} className={primaryBtn}>{saving ? 'Creating…' : `Create ${roleLabel}`}</button>
            <button type="button" onClick={() => setShowCreate(false)} className={ghostBtn}>Cancel</button>
          </div>
        </form>
      )}

      <div className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] shadow-sm">
        <div className="flex flex-wrap items-center gap-2 border-b border-[#E5E7EB] p-3">
          <div className="relative min-w-[200px] flex-1 max-w-sm">
            <Search size={14} className="absolute left-3 top-2.5 text-[#737373]" />
            <input value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} placeholder={`Search ${roleLabel.toLowerCase()} accounts…`} className={`${inputCls} pl-8`} />
          </div>
          <select value={statusFilter} onChange={e => { setStatusFilter(e.target.value); setPage(1) }} className={selectCls}>
            <option value="">All Statuses</option>
            <option value="ACTIVE">Active</option>
            <option value="DEACTIVATED">Deactivated</option>
            <option value="LOCKED">Locked</option>
            <option value="EXPIRED">Expired</option>
          </select>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[1060px] text-left text-xs">
            <thead className="border-b border-[#E5E7EB] bg-[#F8FAFC] uppercase text-[#737373]">
              <tr>
                <th className="px-3 py-2.5">ID</th>
                <th className="px-2 py-2.5">Full Name</th>
                <th className="px-2 py-2.5">Username</th>
                <th className="px-2 py-2.5">Employee ID</th>
                <th className="px-2 py-2.5">Email</th>
                <th className="px-2 py-2.5">Department</th>
                <th className="px-2 py-2.5">Designation</th>
                <th className="px-2 py-2.5">Status</th>
                <th className="px-2 py-2.5">Last Login</th>
                <th className="px-2 py-2.5">Created Date</th>
                <th className="px-3 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5E7EB]">
              {!loading && !loadError && paged.length === 0 && (
                <tr><td colSpan={11} className="px-4 py-8 text-center text-[#737373]">No {roleLabel} accounts found.</td></tr>
              )}
              {paged.map(item => {
                const st = item.account_status || (item.is_locked ? 'LOCKED' : (item.is_active ? 'ACTIVE' : 'DEACTIVATED'))
                const isLastActiveSA = isSuperAdminRole && item.is_active && activeCount <= 1
                return (
                  <tr key={item.id} className="hover:bg-[#FFF7ED]/50">
                    <td className="px-3 py-2.5 font-mono text-[#737373]">#{item.id}</td>
                    <td className="px-2 py-2.5 font-semibold text-[#171717]">{item.full_name}</td>
                    <td className="px-2 py-2.5 font-mono text-[#171717]">{item.username}</td>
                    <td className="px-2 py-2.5 font-mono text-[#737373]">{item.employee_id || '—'}</td>
                    <td className="px-2 py-2.5 text-[#737373]">{item.email || '—'}</td>
                    <td className="px-2 py-2.5 text-[#171717]">{item.department || '—'}</td>
                    <td className="px-2 py-2.5 text-[#737373]">{item.designation || '—'}</td>
                    <td className="px-2 py-2.5">
                      <div className="flex items-center gap-1">
                        <StatusBadge status={st} />
                        {isLastActiveSA && <span className="rounded bg-[#171717] px-1.5 py-0.5 text-[9px] font-semibold text-white">Protected</span>}
                      </div>
                    </td>
                    <td className="px-2 py-2.5 font-mono text-[11px] text-[#737373]">{fmtDate(item.last_login_at)}</td>
                    <td className="px-2 py-2.5 font-mono text-[11px] text-[#737373]">{fmtDate(item.created_at)}</td>
                    <td className="px-3 py-2.5">
                      <div className="flex justify-end gap-1">
                        <button type="button" title="View Details" onClick={() => setDetailTarget(item)} className={iconBtn}><Eye size={13} /></button>
                        <button type="button" title="Edit" onClick={() => { setEditTarget(item); setEditForm({ full_name: item.full_name || '', email: item.email || '', employee_id: item.employee_id || '', department: item.department || '', designation: item.designation || '' }) }} className={iconBtn}><Edit3 size={13} /></button>
                        <button type="button" title="Reset Password" onClick={() => { setResetTarget(item); setNewPassword('') }} className={iconBtn}><KeyRound size={13} /></button>
                        {item.is_locked && <button type="button" title="Unlock" onClick={() => setConfirmModal({ type: 'unlock', target: item, title: `Unlock ${item.username}?`, desc: 'Clears account lock and resets failed login attempts.' })} className={iconBtn}><Unlock size={13} /></button>}
                        <button type="button" disabled={isLastActiveSA} title={isLastActiveSA ? 'Last active Super Admin cannot be deactivated' : (item.is_active ? 'Deactivate' : 'Activate')} onClick={() => setConfirmModal({ type: 'toggle', target: item, title: `${item.is_active ? 'Deactivate' : 'Activate'} ${item.username}?`, desc: 'Updates account status and logs an audit entry.' })} className={`${iconBtn} disabled:opacity-40`}>{item.is_active ? <UserX size={13} /> : <UserCheck size={13} />}</button>
                        <button type="button" title="Force Logout (All Devices)" onClick={() => setConfirmModal({ type: 'force_logout', target: item, title: `Force Logout ${item.username}?`, desc: 'Immediately revokes all active JWT sessions for this account.' })} className="rounded-lg border border-[#E5E7EB] p-1.5 text-[#737373] hover:border-red-300 hover:bg-red-50 hover:text-red-600"><LogOut size={13} /></button>
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between border-t border-[#E5E7EB] bg-[#F8FAFC] px-4 py-2.5 text-xs text-[#737373]">
          <span>Showing {paged.length} of {filtered.length}</span>
          <div className="flex items-center gap-2">
            <button type="button" disabled={page <= 1} onClick={() => setPage(p => p - 1)} className={ghostBtn}>Prev</button>
            <span className="font-mono font-semibold text-[#171717]">Page {page} / {totalPages}</span>
            <button type="button" disabled={page >= totalPages} onClick={() => setPage(p => p + 1)} className={ghostBtn}>Next</button>
          </div>
        </div>
      </div>

      {detailTarget && (
        <div className="fixed inset-0 z-40 flex justify-end bg-black/30">
          <aside className="flex h-full w-full max-w-md flex-col overflow-y-auto border-l border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-[#E5E7EB] pb-2">
              <h3 className="text-sm font-bold">{roleLabel} Details</h3>
              <button type="button" onClick={() => setDetailTarget(null)}><X size={18} className="text-[#737373]" /></button>
            </div>
            <p><span className="text-[#737373]">ID:</span> <strong className="font-mono">#{detailTarget.id}</strong></p>
            <p><span className="text-[#737373]">Full Name:</span> <strong>{detailTarget.full_name}</strong></p>
            <p><span className="text-[#737373]">Username:</span> <strong className="font-mono">{detailTarget.username}</strong></p>
            <p><span className="text-[#737373]">Employee ID:</span> <strong className="font-mono">{detailTarget.employee_id || '—'}</strong></p>
            <p><span className="text-[#737373]">Email:</span> <strong>{detailTarget.email || '—'}</strong></p>
            <p><span className="text-[#737373]">Department:</span> <strong>{detailTarget.department || '—'}</strong></p>
            <p><span className="text-[#737373]">Designation:</span> <strong>{detailTarget.designation || '—'}</strong></p>
            <p><span className="text-[#737373]">Status:</span> <StatusBadge status={detailTarget.account_status} /></p>
            <p><span className="text-[#737373]">Failed Logins:</span> <strong className="font-mono">{detailTarget.failed_login_attempts || 0}</strong></p>
            <p><span className="text-[#737373]">Last Login:</span> <strong className="font-mono">{fmtDate(detailTarget.last_login_at)}</strong></p>
            <p><span className="text-[#737373]">Created:</span> <strong className="font-mono">{fmtDate(detailTarget.created_at)}</strong></p>
          </aside>
        </div>
      )}

      {editTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4">
          <form onSubmit={handleEdit} className="w-full max-w-md rounded-2xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3">
            <h3 className="text-sm font-bold">Edit {roleLabel}: {editTarget.username}</h3>
            <input className={inputCls} required placeholder="Full Name" value={editForm.full_name} onChange={e => setEditForm({ ...editForm, full_name: e.target.value })} />
            <input className={inputCls} type="email" placeholder="Email" value={editForm.email} onChange={e => setEditForm({ ...editForm, email: e.target.value })} />
            <input className={inputCls} placeholder="Employee ID" value={editForm.employee_id} onChange={e => setEditForm({ ...editForm, employee_id: e.target.value })} />
            <input className={inputCls} placeholder="Department" value={editForm.department} onChange={e => setEditForm({ ...editForm, department: e.target.value })} />
            <input className={inputCls} placeholder="Designation" value={editForm.designation} onChange={e => setEditForm({ ...editForm, designation: e.target.value })} />
            <div className="flex justify-end gap-2 pt-2"><button type="button" onClick={() => setEditTarget(null)} className={ghostBtn}>Cancel</button><button type="submit" disabled={saving} className={primaryBtn}>{saving ? 'Saving…' : 'Save'}</button></div>
          </form>
        </div>
      )}

      {resetTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4">
          <form onSubmit={handleReset} className="w-full max-w-md rounded-2xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3">
            <h3 className="text-sm font-bold">Reset Password: {resetTarget.username}</h3>
            <div className="flex gap-1.5"><input className={inputCls} required minLength={8} value={newPassword} onChange={e => setNewPassword(e.target.value)} placeholder="Minimum 8 characters" /><button type="button" onClick={() => setNewPassword(generateTempPassword())} className={ghostBtn}>Gen</button></div>
            <div className="flex justify-end gap-2 pt-2"><button type="button" onClick={() => setResetTarget(null)} className={ghostBtn}>Cancel</button><button type="submit" disabled={saving} className={primaryBtn}>{saving ? 'Updating…' : 'Reset'}</button></div>
          </form>
        </div>
      )}

      {confirmModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 p-4">
          <div className="w-full max-w-md rounded-2xl border border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3">
            <h3 className="text-sm font-bold">{confirmModal.title}</h3>
            <p className="text-xs text-[#737373]">{confirmModal.desc}</p>
            <div className="flex justify-end gap-2 pt-2"><button type="button" onClick={() => setConfirmModal(null)} className={ghostBtn}>Cancel</button><button type="button" onClick={runConfirmed} className={primaryBtn}>Confirm</button></div>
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

  // Overview state
  const [overviewData, setOverviewData] = useState(null)
  const [overviewLoading, setOverviewLoading] = useState(true)
  const [overviewError, setOverviewError] = useState(null)

  // Security & Recovery state
  const [recoveryItems, setRecoveryItems] = useState([])
  const [secNotifications, setSecNotifications] = useState([])
  const [expiringSoon, setExpiringSoon] = useState([])
  const [expiredAccounts, setExpiredAccounts] = useState([])
  const [lockedUsers, setLockedUsers] = useState([])
  const [activeSessions, setActiveSessions] = useState([])
  const [securityLoading, setSecurityLoading] = useState(false)
  const [securityError, setSecurityError] = useState(null)

  // Unified Activity, Audit & Reports state (2 clear sub-workspaces)
  const [auditSubView, setAuditSubView] = useState('activity')
  const [auditRows, setAuditRows] = useState({ items: [], total: 0, page: 1 })
  const [auditQuery, setAuditQuery] = useState('')
  const [auditAction, setAuditAction] = useState('')
  const [auditDateFrom, setAuditDateFrom] = useState('')
  const [auditDateTo, setAuditDateTo] = useState('')
  const [auditPage, setAuditPage] = useState(1)
  const [auditLoading, setAuditLoading] = useState(false)
  const [auditError, setAuditError] = useState(null)
  const [auditDetail, setAuditDetail] = useState(null)

  // Reports builder state
  const [reportType, setReportType] = useState('all_accounts')
  const [reportRole, setReportRole] = useState('')
  const [reportStatus, setReportStatus] = useState('')
  const [reportDept, setReportDept] = useState('')

  const notify = useCallback((kind, text) => {
    setToast({ kind, text, id: Date.now() })
    setTimeout(() => setToast(t => (t && Date.now() - t.id >= 4000 ? null : t)), 4500)
  }, [])

  const loadOverview = useCallback(async () => {
    setOverviewLoading(true)
    setOverviewError(null)
    try {
      const ov = await api('/api/super-admins/overview')
      setOverviewData(ov)
    } catch (err) {
      if (err?.status === 404) {
        setOverviewError('Backend route /api/super-admins/overview is not loaded on the running server (HTTP 404). Restart Uvicorn (reload=False) when ready to activate the updated Administration & Security APIs.')
      } else {
        setOverviewError(err.message || 'Unable to load administration overview from backend.')
      }
      setOverviewData(null)
    } finally {
      setOverviewLoading(false)
    }
  }, [])

  const loadSecurity = useCallback(async () => {
    setSecurityLoading(true)
    setSecurityError(null)
    try {
      const [rec, uOv, uList, allUsers] = await Promise.all([
        api('/api/auth/recovery/requests'),
        api('/api/users/overview'),
        api('/api/users/?status=LOCKED'),
        api('/api/users/'),
      ])
      setRecoveryItems(rec?.requests || [])
      setSecNotifications(uOv?.security_notifications || [])
      setExpiringSoon(uOv?.expiring_soon || [])
      setExpiredAccounts(uOv?.expired_accounts || [])
      setLockedUsers(uList?.users || [])
      setActiveSessions((allUsers?.users || []).filter(u => u.is_online))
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

  const reportUrl = (fmt) => {
    const p = new URLSearchParams({ report_type: reportType })
    if (reportRole) p.set('role', reportRole)
    if (reportStatus) p.set('status', reportStatus)
    if (reportDept.trim()) p.set('department', reportDept.trim())
    if (auditDateFrom) p.set('date_from', auditDateFrom)
    if (auditDateTo) p.set('date_to', auditDateTo)
    if (auditAction) p.set('activity_type', auditAction)
    if (auditQuery.trim()) p.set('q', auditQuery.trim())
    return `/api/super-admins/reports/export.${fmt}?${p.toString()}`
  }

  async function reviewRecovery(id, status) {
    try {
      await api(`/api/auth/recovery/requests/${id}`, { method: 'PATCH', json: { status, resolution_note: `Reviewed by ${user?.username}` } })
      notify('success', `Recovery request marked ${status}.`)
      loadSecurity()
      loadOverview()
    } catch (err) { notify('error', err.message || 'Review failed') }
  }

  async function unlockUser(id, username) {
    try {
      await api(`/api/users/${id}/unlock`, { method: 'POST' })
      notify('success', `Account "${username}" unlocked.`)
      loadSecurity()
      loadOverview()
    } catch (err) { notify('error', err.message || 'Unlock failed') }
  }

  async function revokeUserSession(id, username) {
    try {
      await api(`/api/users/${id}/force-logout`, { method: 'POST' })
      notify('success', `Active session revoked for "${username}".`)
      loadSecurity()
      loadOverview()
    } catch (err) { notify('error', err.message || 'Could not revoke session') }
  }

  async function ackAlert(eventId) {
    try {
      await api(`/api/users/security-notifications/${eventId}/acknowledge`, { method: 'POST' })
      notify('success', `Alert #${eventId} acknowledged.`)
      loadSecurity()
    } catch (err) { notify('error', err.message || 'Could not acknowledge alert') }
  }

  const visibleReportGroups = useMemo(
    () => REPORT_OPTIONS.filter(g => !g.roles || g.roles.includes(user?.role || '')),
    [user?.role],
  )

  return (
    <div className="space-y-4 bg-[#F8FAFC] text-[#171717]">
      <nav className="flex flex-wrap items-center gap-2 rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-3 shadow-sm">
        {sections.map(sec => {
          const Icon = sec.icon
          const isActive = active === sec.id
          return (
            <button key={sec.id} type="button" onClick={() => setActive(sec.id)} className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold transition ${isActive ? 'border-[#F97316] bg-[#F97316] text-white shadow-sm' : 'border-[#E5E7EB] bg-[#FFFFFF] text-[#737373] hover:border-[#FED7AA] hover:bg-[#FFF7ED] hover:text-[#171717]'}`}>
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

      {/* 1. OVERVIEW */}
      {active === 'overview' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-[#171717]">Administration Summary</h2>
            <button type="button" onClick={loadOverview} disabled={overviewLoading} className={ghostBtn}>
              <RefreshCw size={13} className={overviewLoading ? 'animate-spin text-[#F97316]' : ''} /> Refresh
            </button>
          </div>
          {overviewError ? (
            <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-xs font-medium text-red-700">{overviewError}</div>
          ) : overviewLoading || !overviewData ? (
            <div className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-6 text-center text-xs text-[#737373]">Loading live database statistics…</div>
          ) : (
            <>
              <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
                <RoleStatCard title="USER Accounts" stats={overviewData.users} icon={UsersIcon} onClick={() => setActive('users')} />
                {isSuperAdmin && <RoleStatCard title="ADMIN Accounts" stats={overviewData.admins} icon={UserCog} onClick={() => setActive('admins')} />}
                {isSuperAdmin && <RoleStatCard title="SUPER ADMIN" stats={overviewData.super_admins} icon={ShieldCheck} onClick={() => setActive('super_admins')} />}
                <button type="button" onClick={() => setActive('security')} className="w-full rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 text-left shadow-sm transition hover:border-[#F97316]">
                  <div className="flex items-center justify-between border-b border-[#F8FAFC] pb-2">
                    <span className="text-xs font-bold uppercase tracking-wide text-[#171717]">SECURITY</span>
                    <span className="rounded-lg border border-[#FED7AA] bg-[#FFF7ED] p-1.5 text-[#F97316]"><Lock size={15} /></span>
                  </div>
                  <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
                    <div><p className="text-[10px] text-[#737373]">Locked</p><p className={`text-lg font-bold ${overviewData.security.total_locked > 0 ? 'text-red-600' : 'text-[#171717]'}`}>{overviewData.security.total_locked}</p></div>
                    <div><p className="text-[10px] text-[#737373]">Recovery Req.</p><p className="text-lg font-bold text-[#EA580C]">{overviewData.security.pending_recovery_requests}</p></div>
                    <div><p className="text-[10px] text-[#737373]">Expired</p><p className="font-semibold text-[#171717]">{overviewData.security.expired_accounts}</p></div>
                    <div><p className="text-[10px] text-[#737373]">Expiring (30d)</p><p className="font-semibold text-[#171717]">{overviewData.security.expiring_accounts}</p></div>
                  </div>
                </button>
              </div>

              <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="flex items-center gap-2 text-sm font-bold"><Bell size={15} className="text-[#F97316]" /> Recent Security Events</h3>
                  <button type="button" onClick={() => setActive('security')} className="text-xs font-semibold text-[#EA580C] hover:underline">Security &amp; Recovery</button>
                </div>
                {!(overviewData.security.recent_security_events || []).length ? (
                  <p className="text-xs text-[#737373]">No recent security events recorded.</p>
                ) : (
                  <div className="max-h-56 space-y-1.5 overflow-auto text-xs">
                    {overviewData.security.recent_security_events.map(ev => (
                      <div key={ev.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] px-3 py-2">
                        <div className="flex items-center gap-2"><span className="font-mono font-semibold text-[#EA580C]">{ev.action}</span><span className="text-[#737373]">{ev.actor_username} · {ev.resource_type} #{ev.resource_id}</span></div>
                        <span className="font-mono text-[11px] text-[#737373]">{fmtDate(ev.created_at)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      )}

      {/* 2. USER ACCOUNTS */}
      {active === 'users' && <UsersPage embedded />}

      {/* 3. ADMIN ACCOUNTS */}
      {active === 'admins' && isSuperAdmin && <RoleAccountManager roleLabel="Admin" apiBase="/api/admins" listKey="admins" notify={notify} />}

      {/* 4. SUPER ADMIN ACCOUNTS */}
      {active === 'super_admins' && isSuperAdmin && <RoleAccountManager roleLabel="Super Admin" apiBase="/api/super-admins" listKey="super_admins" isSuperAdminRole notify={notify} />}

      {/* 5. SECURITY & RECOVERY (6 clear sub-areas) */}
      {active === 'security' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold">Security &amp; Recovery Workspace</h2>
            <button type="button" onClick={loadSecurity} disabled={securityLoading} className={ghostBtn}><RefreshCw size={13} className={securityLoading ? 'animate-spin' : ''} /> Refresh</button>
          </div>
          {securityError && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700">{securityError}</div>}

          {/* A. Security Overview Strip */}
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
            {[
              { label: 'Locked Accounts', value: lockedUsers.length, alert: lockedUsers.length > 0 },
              { label: 'Failed Logins', value: secNotifications.filter(n => n.action === 'LOGIN_FAILED').length },
              { label: 'Pending Recovery', value: recoveryItems.filter(r => r.status === 'PENDING').length, alert: recoveryItems.some(r => r.status === 'PENDING') },
              { label: 'Active Sessions', value: activeSessions.length },
              { label: 'Expiring (30d)', value: expiringSoon.length },
              { label: 'Expired Accounts', value: expiredAccounts.length, alert: expiredAccounts.length > 0 },
            ].map(st => (
              <div key={st.label} className={`rounded-xl border bg-[#FFFFFF] p-3 shadow-sm ${st.alert ? 'border-red-200' : 'border-[#E5E7EB]'}`}>
                <p className="text-[10px] font-semibold uppercase tracking-wide text-[#737373]">{st.label}</p>
                <p className={`mt-1 text-xl font-bold tabular-nums ${st.alert ? 'text-red-600' : 'text-[#171717]'}`}>{st.value}</p>
              </div>
            ))}
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            {/* B. Locked Accounts */}
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
              <h3 className="text-sm font-bold">Locked Accounts ({lockedUsers.length})</h3>
              {lockedUsers.map(u => (
                <div key={u.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50/40 px-3 py-2 text-xs">
                  <div>
                    <strong className="text-[#171717]">{u.full_name} ({u.username})</strong>
                    <div className="text-[11px] text-[#737373]">{u.role} · {u.failed_login_attempts} failed attempts</div>
                  </div>
                  <button type="button" onClick={() => unlockUser(u.id, u.username)} className={primaryBtn}><Unlock size={12} /> Unlock</button>
                </div>
              ))}
              {!lockedUsers.length && <p className="text-xs text-[#737373]">No locked accounts.</p>}
            </section>

            {/* C. Password Recovery */}
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
              <h3 className="text-sm font-bold">Password Recovery ({recoveryItems.filter(r => r.status === 'PENDING').length} pending)</h3>
              {recoveryItems.map(r => (
                <div key={r.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] px-3 py-2 text-xs">
                  <div>
                    <strong>{r.username}</strong> <StatusBadge status={r.status} />
                    <div className="text-[11px] text-[#737373]">Requested: {fmtDate(r.created_at)}{r.reviewer_username ? ` · Reviewed by ${r.reviewer_username}` : ''}</div>
                  </div>
                  {r.status === 'PENDING' && (
                    <div className="flex gap-1.5"><button type="button" onClick={() => reviewRecovery(r.id, 'RESOLVED')} className={primaryBtn}>Approve</button><button type="button" onClick={() => reviewRecovery(r.id, 'REJECTED')} className={ghostBtn}>Reject</button></div>
                  )}
                </div>
              ))}
              {!recoveryItems.length && <p className="text-xs text-[#737373]">No password recovery requests.</p>}
            </section>
          </div>

          {/* D. Active Sessions */}
          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
            <h3 className="text-sm font-bold">Active Sessions ({activeSessions.length})</h3>
            {activeSessions.length ? (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[640px] text-left text-xs">
                  <thead className="border-b border-[#E5E7EB] bg-[#F8FAFC] uppercase text-[#737373]">
                    <tr><th className="px-3 py-2">Account</th><th className="px-3 py-2">Role</th><th className="px-3 py-2">Login Time</th><th className="px-3 py-2">Last Activity</th><th className="px-3 py-2">Status</th><th className="px-3 py-2 text-right">Action</th></tr>
                  </thead>
                  <tbody className="divide-y divide-[#E5E7EB]">
                    {activeSessions.map(s => (
                      <tr key={s.id}>
                        <td className="px-3 py-2 font-semibold">{s.full_name} ({s.username})</td>
                        <td className="px-3 py-2 font-mono">{s.role}</td>
                        <td className="px-3 py-2 font-mono text-[#737373]">{fmtDate(s.last_login_at)}</td>
                        <td className="px-3 py-2 font-mono text-[#737373]">{fmtDate(s.last_activity_at)}</td>
                        <td className="px-3 py-2"><StatusBadge status="ACTIVE" /></td>
                        <td className="px-3 py-2 text-right"><button type="button" onClick={() => revokeUserSession(s.id, s.username)} className={ghostBtn}>Revoke Session</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <p className="text-xs text-[#737373]">No accounts active within the last 15 minutes.</p>}
          </section>

          {/* E. Account Lifecycle + F. Security Incidents */}
          <div className="grid gap-4 lg:grid-cols-2">
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2"><h3 className="text-sm font-bold">Expiring Accounts (Next 30d)</h3>{expiringSoon.map(u => <div key={u.id} className="rounded-lg border border-[#FED7AA] bg-[#FFF7ED]/50 px-3 py-2 text-xs"><strong>{u.username}</strong> — Expires {fmtDate(u.account_expires_at)}</div>)}{!expiringSoon.length && <p className="text-xs text-[#737373]">No expiring accounts.</p>}</section>
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2"><h3 className="text-sm font-bold">Expired Accounts</h3>{expiredAccounts.map(u => <div key={u.id} className="rounded-lg border border-red-200 bg-red-50/40 px-3 py-2 text-xs"><strong>{u.username}</strong> — Expired {fmtDate(u.account_expires_at)}</div>)}{!expiredAccounts.length && <p className="text-xs text-[#737373]">No expired accounts.</p>}</section>
          </div>

          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
            <h3 className="text-sm font-bold">Security Incidents &amp; Acknowledgements</h3>
            <div className="max-h-64 space-y-1.5 overflow-auto text-xs">
              {secNotifications.map(n => (
                <div key={n.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] px-3 py-2">
                  <div className="flex flex-wrap items-center gap-2"><StatusBadge status={n.severity} /><span className="font-mono font-semibold text-[#EA580C]">{n.action}</span><span className="text-[#737373]">{n.actor_username || `#${n.target_user_id}`} · {fmtDate(n.created_at)}</span></div>
                  {n.acknowledged ? <span className="text-[11px] font-semibold text-[#737373]">Acknowledged</span> : <button type="button" onClick={() => ackAlert(n.id)} className={ghostBtn}>Acknowledge</button>}
                </div>
              ))}
              {!secNotifications.length && <p className="text-[#737373]">No security incidents recorded.</p>}
            </div>
          </section>
        </div>
      )}

      {/* 6. ACTIVITY, AUDIT & REPORTS (Role-wise Workspaces + Consolidated + Reports) */}
      {active === 'audit' && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => setAuditSubView('user_activity')} className={auditSubView === 'user_activity' ? primaryBtn : ghostBtn}>USER Activity</button>
            {isSuperAdmin && <button type="button" onClick={() => setAuditSubView('admin_activity')} className={auditSubView === 'admin_activity' ? primaryBtn : ghostBtn}>ADMIN Activity</button>}
            {isSuperAdmin && <button type="button" onClick={() => setAuditSubView('sa_activity')} className={auditSubView === 'sa_activity' ? primaryBtn : ghostBtn}>SUPER_ADMIN Activity</button>}
            <button type="button" onClick={() => setAuditSubView('activity')} className={auditSubView === 'activity' ? primaryBtn : ghostBtn}>
              <Activity size={13} /> Consolidated Audit
            </button>
            <button type="button" onClick={() => setAuditSubView('reports')} className={auditSubView === 'reports' ? primaryBtn : ghostBtn}>
              <FileSpreadsheet size={13} /> Administration Reports
            </button>
          </div>

          {auditSubView === 'user_activity' && <RoleActivityPanel role="USER" />}
          {auditSubView === 'admin_activity' && isSuperAdmin && <RoleActivityPanel role="ADMIN" />}
          {auditSubView === 'sa_activity' && isSuperAdmin && <RoleActivityPanel role="SUPER_ADMIN" />}

          {auditSubView === 'reports' && (
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-[#171717]">Administration Report Exports</h3>
                  <p className="text-xs text-[#737373]">Select a report category and optional filters. Passwords, hashes, and tokens are never exported.</p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <a href={reportUrl('csv')} className={ghostBtn}><Download size={13} /> Export CSV</a>
                  <a href={reportUrl('xlsx')} className={primaryBtn}><FileSpreadsheet size={13} /> Export XLSX</a>
                </div>
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                <select value={reportType} onChange={e => setReportType(e.target.value)} className={selectCls}>
                  {visibleReportGroups.map(g => (
                    <optgroup key={g.group} label={g.group}>
                      {g.items.map(([val, label]) => <option key={val} value={val}>{label}</option>)}
                    </optgroup>
                  ))}
                </select>
                <select value={reportRole} onChange={e => setReportRole(e.target.value)} className={selectCls}>
                  <option value="">All Visible Roles</option>
                  <option value="USER">USER</option>
                  {isSuperAdmin && <option value="ADMIN">ADMIN</option>}
                  {isSuperAdmin && <option value="SUPER_ADMIN">SUPER_ADMIN</option>}
                </select>
                <select value={reportStatus} onChange={e => setReportStatus(e.target.value)} className={selectCls}>
                  <option value="">All Statuses</option>
                  <option value="ACTIVE">ACTIVE</option>
                  <option value="DEACTIVATED">DEACTIVATED</option>
                  <option value="LOCKED">LOCKED</option>
                  <option value="EXPIRED">EXPIRED</option>
                </select>
                <input value={reportDept} onChange={e => setReportDept(e.target.value)} placeholder="Department filter…" className={inputCls} />
                <input type="date" value={auditDateFrom} onChange={e => setAuditDateFrom(e.target.value)} className={selectCls} />
                <input type="date" value={auditDateTo} onChange={e => setAuditDateTo(e.target.value)} className={selectCls} />
                <input value={auditQuery} onChange={e => setAuditQuery(e.target.value)} placeholder="Search filter…" className={inputCls} />
                <button type="button" onClick={() => { setAuditQuery(''); setAuditAction(''); setAuditDateFrom(''); setAuditDateTo(''); setReportRole(''); setReportStatus(''); setReportDept('') }} className={ghostBtn}>Clear Filters</button>
              </div>
            </section>
          )}

          {auditSubView === 'activity' && (
            <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] shadow-sm">
              <div className="flex flex-wrap items-center gap-2 border-b border-[#E5E7EB] p-3">
                <input value={auditQuery} onChange={e => { setAuditQuery(e.target.value); setAuditPage(1) }} placeholder="Search actor, action, target…" className={`${inputCls} max-w-[200px]`} />
                <select value={auditAction} onChange={e => { setAuditAction(e.target.value); setAuditPage(1) }} className={selectCls}>
                  <option value="">All Activity Types</option>
                  {['LOGIN', 'LOGIN_FAILED', 'LOGOUT', 'USER_CREATED', 'USER_UPDATED', 'USER_PASSWORD_RESET', 'ADMIN_CREATED', 'SUPER_ADMIN_CREATED', 'ACCOUNT_AUTO_LOCKED', 'USER_UNLOCKED', 'USER_FORCE_LOGOUT', 'ADMIN_FORCE_LOGOUT', 'SUPER_ADMIN_FORCE_LOGOUT'].map(a => <option key={a} value={a}>{a}</option>)}
                </select>
                <input type="date" value={auditDateFrom} onChange={e => { setAuditDateFrom(e.target.value); setAuditPage(1) }} className={selectCls} />
                <input type="date" value={auditDateTo} onChange={e => { setAuditDateTo(e.target.value); setAuditPage(1) }} className={selectCls} />
                <button type="button" onClick={() => { setAuditQuery(''); setAuditAction(''); setAuditDateFrom(''); setAuditDateTo(''); setAuditPage(1) }} className={ghostBtn}>Clear Filters</button>
                <button type="button" onClick={loadAudit} disabled={auditLoading} className={ghostBtn}><RefreshCw size={13} className={auditLoading ? 'animate-spin' : ''} /> Refresh</button>
              </div>
              {auditError && <div role="alert" className="m-3 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">{auditError}</div>}
              <div className="overflow-x-auto">
                <table className="w-full min-w-[840px] text-left text-xs">
                  <thead className="border-b border-[#E5E7EB] bg-[#F8FAFC] uppercase text-[#737373]">
                    <tr>
                      <th className="px-3 py-2.5">Event ID</th><th className="px-3 py-2.5">Actor</th><th className="px-3 py-2.5">Target</th>
                      <th className="px-3 py-2.5">Action</th><th className="px-3 py-2.5">Timestamp</th><th className="px-3 py-2.5">Status</th>
                      <th className="px-3 py-2.5">IP Address</th><th className="px-3 py-2.5">Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E5E7EB]">
                    {(auditRows.items || []).map(a => (
                      <tr key={a.id} onClick={() => setAuditDetail(a)} className="cursor-pointer hover:bg-[#FFF7ED]/50">
                        <td className="px-3 py-2 font-mono text-[#737373]">#{a.id}</td>
                        <td className="px-3 py-2 font-semibold">{a.actor || a.actor_username || 'system'}</td>
                        <td className="px-3 py-2 font-mono text-[#737373]">{a.target_type || a.resource_type} #{a.target_id || a.resource_id}</td>
                        <td className="px-3 py-2 font-mono font-semibold text-[#EA580C]">{a.action}</td>
                        <td className="px-3 py-2 font-mono text-[#737373]">{fmtDate(a.created_at)}</td>
                        <td className="px-3 py-2"><StatusBadge status={a.result || a.status || 'SUCCESS'} /></td>
                        <td className="px-3 py-2 font-mono text-[#737373]">{a.ip_address || (a.details || {}).ip || '—'}</td>
                        <td className="max-w-[180px] truncate px-3 py-2 font-mono text-[11px] text-[#737373]">{JSON.stringify(a.details || {})}</td>
                      </tr>
                    ))}
                    {!auditLoading && !auditError && !(auditRows.items || []).length && <tr><td colSpan={8} className="px-4 py-8 text-center text-[#737373]">No activity or audit events found.</td></tr>}
                  </tbody>
                </table>
              </div>
              <div className="flex items-center justify-between border-t border-[#E5E7EB] bg-[#F8FAFC] px-4 py-2.5 text-xs text-[#737373]">
                <span>Total: <strong className="text-[#171717]">{auditRows.total || 0}</strong></span>
                <div className="flex items-center gap-2"><button type="button" disabled={auditPage <= 1} onClick={() => setAuditPage(p => p - 1)} className={ghostBtn}>Prev</button><span className="font-mono font-semibold text-[#171717]">Page {auditPage}</span><button type="button" disabled={(auditRows.items || []).length < 30} onClick={() => setAuditPage(p => p + 1)} className={ghostBtn}>Next</button></div>
              </div>
            </section>
          )}
        </div>
      )}

      {/* Non-intrusive side Event Detail Drawer (NO excessive dark full-screen overlay) */}
      {auditDetail && (
        <div className="pointer-events-none fixed inset-0 z-40 flex justify-end">
          <aside className="pointer-events-auto flex h-full w-full max-w-md flex-col overflow-y-auto border-l border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-[#E5E7EB] pb-2"><h3 className="text-sm font-bold">Event Detail #{auditDetail.id}</h3><button type="button" onClick={() => setAuditDetail(null)} className="rounded p-1 hover:bg-[#F8FAFC]"><X size={18} className="text-[#737373]" /></button></div>
            <p><span className="text-[#737373]">Action:</span> <strong className="font-mono text-[#EA580C]">{auditDetail.action}</strong></p>
            <p><span className="text-[#737373]">Actor:</span> <strong>{auditDetail.actor || auditDetail.actor_username || 'system'}</strong></p>
            <p><span className="text-[#737373]">Target:</span> <strong className="font-mono">{auditDetail.target_type || auditDetail.resource_type} #{auditDetail.target_id || auditDetail.resource_id}</strong></p>
            <p><span className="text-[#737373]">Timestamp:</span> <strong className="font-mono">{fmtDate(auditDetail.created_at)}</strong></p>
            <p><span className="text-[#737373]">IP Address:</span> <strong className="font-mono">{auditDetail.ip_address || (auditDetail.details || {}).ip || '—'}</strong></p>
            <pre className="overflow-auto rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] p-3 font-mono text-[11px]">{JSON.stringify(auditDetail.details || {}, null, 2)}</pre>
          </aside>
        </div>
      )}
    </div>
  )
}
