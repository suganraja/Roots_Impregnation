import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api.jsx'
import { formatIST } from '../time.js'
import { PageHeader } from '../components/common.jsx'

const inputClass = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-100"
const buttonClass = "rounded-lg px-4 py-2 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-50"

function formatDate(value) {
  if (!value) return 'Never'
  return formatIST(value)
}

export default function AccountManagement({
  endpoint,
  accountRole,
  title,
  description,
  accessLabel,
}) {
  const [accounts, setAccounts] = useState([])
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(null)
  const [resetTarget, setResetTarget] = useState(null)
  const [form, setForm] = useState({ username: '', full_name: '', password: '' })
  const [editForm, setEditForm] = useState({ full_name: '' })
  const [newPassword, setNewPassword] = useState('')
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('ALL')

  const loadAccounts = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const result = await api(endpoint)
      setAccounts(result.users || result.admins || [])
    } catch (err) {
      setError(err.message || 'Unable to load accounts')
    } finally {
      setLoading(false)
    }
  }, [endpoint])

  useEffect(() => {
    loadAccounts()
  }, [loadAccounts])

  async function createAccount(event) {
    event.preventDefault()
    setSaving(true)
    setError('')
    setMessage('')
    try {
      await api(endpoint, { json: form })
      setForm({ username: '', full_name: '', password: '' })
      setMessage(`${accountRole} account created successfully.`)
      await loadAccounts()
    } catch (err) {
      setError(err.message || 'Account creation failed')
    } finally {
      setSaving(false)
    }
  }

  function startEdit(account) {
    setEditing(account)
    setEditForm({ full_name: account.full_name || '' })
    setError('')
    setMessage('')
  }

  async function saveEdit(event) {
    event.preventDefault()
    if (!editing) return
    setSaving(true)
    setError('')
    setMessage('')
    try {
      await api(`${endpoint}${editing.id}`, {
        method: 'PATCH',
        json: editForm,
      })
      setEditing(null)
      setMessage('Account details updated.')
      await loadAccounts()
    } catch (err) {
      setError(err.message || 'Account update failed')
    } finally {
      setSaving(false)
    }
  }

  const filteredAccounts = useMemo(() => {
    const term = search.trim().toLowerCase()
    return accounts.filter((acc) => {
      if (statusFilter === 'ACTIVE' && !acc.is_active) return false
      if (statusFilter === 'INACTIVE' && acc.is_active) return false
      if (!term) return true
      return [acc.username, acc.full_name, acc.role].some((v) => String(v || '').toLowerCase().includes(term))
    })
  }, [accounts, search, statusFilter])

  async function toggleStatus(account) {
    const nextStatus = !account.is_active
    const action = nextStatus ? 'activate' : 'deactivate'
    if (!window.confirm(`Are you sure you want to ${action} ${account.username}?`)) return

    setError('')
    setMessage('')
    try {
      await api(`${endpoint}${account.id}`, {
        method: 'PATCH',
        json: { is_active: nextStatus },
      })
      setMessage(`Account ${action}d successfully.`)
      await loadAccounts()
    } catch (err) {
      setError(err.message || `Unable to ${action} account`)
    }
  }

  async function resetPassword(event) {
    event.preventDefault()
    if (!resetTarget) return
    setSaving(true)
    setError('')
    setMessage('')
    try {
      await api(`${endpoint}${resetTarget.id}/reset-password`, {
        json: { password: newPassword },
      })
      setResetTarget(null)
      setNewPassword('')
      setMessage(`Password reset for ${resetTarget.username}.`)
    } catch (err) {
      setError(err.message || 'Password reset failed')
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="space-y-6">
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / ACCOUNT MANAGEMENT" title={title} subtitle={description}>
        <div className="rounded-lg border border-orange-200 bg-orange-50 px-3 py-2 text-xs font-semibold text-orange-800">
          {accessLabel}
        </div>
      </PageHeader>

      {error && <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
      {message && <div role="status" className="rounded-lg border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-700">{message}</div>}

      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Create {accountRole} Account</h2>
        <p className="mb-4 mt-1 text-sm text-slate-500">Create an account with the {accountRole} role. The role is assigned securely by the backend.</p>

        <form onSubmit={createAccount} className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <label className="space-y-1.5 text-sm font-medium text-slate-700">
            Full name
            <input className={inputClass} required maxLength={120} value={form.full_name}
              onChange={e => setForm({ ...form, full_name: e.target.value })} placeholder="Enter full name" />
          </label>
          <label className="space-y-1.5 text-sm font-medium text-slate-700">
            Username
            <input className={inputClass} required maxLength={80} value={form.username}
              onChange={e => setForm({ ...form, username: e.target.value })} placeholder="Enter username" />
          </label>
          <label className="space-y-1.5 text-sm font-medium text-slate-700">
            Password
            <input className={inputClass} type="password" required minLength={8} maxLength={256}
              autoComplete="new-password" value={form.password}
              onChange={e => setForm({ ...form, password: e.target.value })} placeholder="Minimum 8 characters" />
          </label>
          <div className="flex items-end">
            <button type="submit" disabled={saving} className={`${buttonClass} bg-orange-600 text-white hover:bg-orange-700`}>
              {saving ? 'Creating...' : `Create ${accountRole}`}
            </button>
          </div>
        </form>
      </div>

      {editing && (
        <div className="rounded-xl border border-blue-200 bg-blue-50/50 p-5">
          <h2 className="text-lg font-semibold text-slate-900">Edit Account: {editing.username}</h2>
          <form onSubmit={saveEdit} className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
            <label className="space-y-1.5 text-sm font-medium text-slate-700">
              Full name
              <input className={inputClass} required maxLength={120} value={editForm.full_name}
                onChange={e => setEditForm({ full_name: e.target.value })} />
            </label>
            <div className="flex items-end gap-2">
              <button disabled={saving} className={`${buttonClass} bg-blue-600 text-white hover:bg-blue-700`}>
                {saving ? 'Saving...' : 'Save Changes'}
              </button>
              <button type="button" onClick={() => setEditing(null)} className={`${buttonClass} border border-slate-300 bg-white text-slate-700`}>Cancel</button>
            </div>
          </form>
        </div>
      )}

      {resetTarget && (
        <div className="rounded-xl border border-amber-200 bg-amber-50/50 p-5">
          <h2 className="text-lg font-semibold text-slate-900">Reset Password: {resetTarget.username}</h2>
          <form onSubmit={resetPassword} className="mt-4 flex flex-wrap items-end gap-3">
            <label className="min-w-60 flex-1 space-y-1.5 text-sm font-medium text-slate-700">
              New password
              <input className={inputClass} type="password" required minLength={8} maxLength={256}
                autoComplete="new-password" value={newPassword}
                onChange={e => setNewPassword(e.target.value)} placeholder="Minimum 8 characters" />
            </label>
            <button disabled={saving} className={`${buttonClass} bg-amber-600 text-white hover:bg-amber-700`}>
              {saving ? 'Updating...' : 'Reset Password'}
            </button>
            <button type="button" onClick={() => { setResetTarget(null); setNewPassword('') }}
              className={`${buttonClass} border border-slate-300 bg-white text-slate-700`}>Cancel</button>
          </form>
        </div>
      )}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">{accountRole} Accounts</h2>
            <p className="text-xs text-slate-500">{accounts.length} account(s)</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="search"
              aria-label={`Search ${accountRole} accounts`}
              className="input py-1.5 text-sm"
              placeholder="Search username or name..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <select
              aria-label="Filter by account status"
              className="input py-1.5 text-sm"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="ALL">All Statuses</option>
              <option value="ACTIVE">Active</option>
              <option value="INACTIVE">Inactive</option>
            </select>
            <button type="button" onClick={loadAccounts} disabled={loading}
              className={`${buttonClass} border border-slate-300 bg-white text-slate-700 hover:bg-slate-50`}>
              {loading ? 'Loading...' : 'Refresh'}
            </button>
          </div>
        </div>

        {loading ? <p className="p-6 text-sm text-slate-500">Loading accounts...</p> :
          filteredAccounts.length === 0 ? <p className="p-6 text-sm text-slate-500">No accounts found.</p> : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[780px] text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-5 py-3">Account</th>
                    <th className="px-5 py-3">Role</th>
                    <th className="px-5 py-3">Status</th>
                    <th className="px-5 py-3">Last Login</th>
                    <th className="px-5 py-3">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredAccounts.map(account => (
                    <tr key={account.id} className="hover:bg-slate-50/70">
                      <td className="px-5 py-4">
                        <div className="font-semibold text-slate-800">{account.full_name}</div>
                        <div className="text-xs text-slate-500">{account.username}</div>
                      </td>
                      <td className="px-5 py-4"><span className="rounded-md bg-slate-100 px-2 py-1 text-xs font-semibold text-slate-700">{account.role}</span></td>
                      <td className="px-5 py-4">
                        <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${account.is_active ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'}`}>
                          {account.is_active ? 'Active' : 'Inactive'}
                        </span>
                      </td>
                      <td className="px-5 py-4 text-xs text-slate-500">{formatDate(account.last_login_at)}</td>
                      <td className="px-5 py-4">
                        <div className="flex flex-wrap gap-2">
                          <button type="button" onClick={() => startEdit(account)}
                            className="rounded-md border border-slate-300 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100">Edit</button>
                          <button type="button" onClick={() => { setResetTarget(account); setNewPassword('') }}
                            className="rounded-md border border-blue-200 px-2.5 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-50">Reset Password</button>
                          <button type="button" onClick={() => toggleStatus(account)}
                            className={`rounded-md border px-2.5 py-1.5 text-xs font-semibold ${account.is_active ? 'border-red-200 text-red-700 hover:bg-red-50' : 'border-green-200 text-green-700 hover:bg-green-50'}`}>
                            {account.is_active ? 'Deactivate' : 'Activate'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </div>

      <p className="text-xs text-slate-500">Account deletion is disabled to preserve audit history. Passwords are never displayed. Account role cannot be changed from this page.</p>
    </section>
  )
}
