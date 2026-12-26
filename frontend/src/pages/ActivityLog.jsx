import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api.jsx'
import { formatIST } from '../time.js'
import { PageHeader } from '../components/common.jsx'

function formatDate(value) {
  return formatIST(value)
}

export default function ActivityLog({ endpoint, title, description, accessLabel }) {
  const [logs, setLogs] = useState([])
  const [hasLoaded, setHasLoaded] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const [actionFilter, setActionFilter] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')

  const loadLogs = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const result = await api(endpoint)
      setLogs(result.logs || [])
      setHasLoaded(true)
    } catch (err) {
      setError(err.message || 'Unable to load activity logs')
    } finally {
      setLoading(false)
    }
  }, [endpoint])

  useEffect(() => {
    loadLogs()
  }, [loadLogs])

  const actions = useMemo(() => [...new Set(logs.map((l) => l.action).filter(Boolean))].sort(), [logs])

  const filteredLogs = useMemo(() => {
    const q = query.trim().toLowerCase()
    return logs.filter((log) => {
      if (actionFilter && log.action !== actionFilter) return false
      if (dateFrom && log.created_at && log.created_at.slice(0, 10) < dateFrom) return false
      if (dateTo && log.created_at && log.created_at.slice(0, 10) > dateTo) return false
      if (q) {
        const hay = `${log.actor_username || ''} ${log.action || ''} ${log.resource_type || ''} ${log.resource_id ?? ''} ${JSON.stringify(log.details || {})}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [logs, query, actionFilter, dateFrom, dateTo])

  const exportCsv = () => {
    const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`
    const rows = [
      ['Date & Time', 'Account', 'Action', 'Resource Type', 'Resource ID', 'Details'],
      ...filteredLogs.map((l) => [
        formatDate(l.created_at),
        l.actor_username || `Account #${l.actor_user_id}`,
        l.action,
        l.resource_type || '',
        l.resource_id ?? '',
        JSON.stringify(l.details || {}),
      ]),
    ]
    const csv = rows.map((r) => r.map(esc).join(',')).join('\n')
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${title.toLowerCase().replace(/\s+/g, '_')}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <section className="space-y-6">
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / ACTIVITY LOG" title={title} subtitle={description}>
        <span className="rounded-lg border border-orange-200 bg-orange-50 px-3 py-2 text-xs font-semibold text-orange-800">
          {accessLabel}
        </span>
      </PageHeader>

      <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">Recorded Activity</h2>
            <p className="text-xs text-slate-500">{filteredLogs.length} of {logs.length} event(s) shown</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={exportCsv} disabled={filteredLogs.length === 0}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
              Export CSV
            </button>
            <button type="button" onClick={loadLogs} disabled={loading}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
              {loading ? 'Loading...' : 'Refresh'}
            </button>
          </div>
        </div>

        <div className="grid gap-3 border-b border-slate-100 bg-slate-50/70 px-5 py-3 sm:grid-cols-2 lg:grid-cols-4">
          <input
            type="search"
            aria-label="Search activity logs"
            className="input w-full"
            placeholder="Search account, action, target..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <select aria-label="Filter by action" className="input w-full" value={actionFilter} onChange={(e) => setActionFilter(e.target.value)}>
            <option value="">All Actions</option>
            {actions.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
          <input type="date" aria-label="From date" className="input w-full" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
          <input type="date" aria-label="To date" className="input w-full" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
        </div>

        {error && <div role="alert" className="m-5 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
        {!hasLoaded
          ? loading && <p className="p-6 text-sm text-slate-500">Loading activity...</p>
          : filteredLogs.length === 0 ? <p className="p-6 text-sm text-slate-500">No recorded activity found.</p> : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[850px] text-left text-sm">
                <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="px-5 py-3">Date & Time</th>
                    <th className="px-5 py-3">Account</th>
                    <th className="px-5 py-3">Action</th>
                    <th className="px-5 py-3">Resource</th>
                    <th className="px-5 py-3">Details</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredLogs.map(log => (
                    <tr key={log.id} className="align-top hover:bg-slate-50/70">
                      <td className="whitespace-nowrap px-5 py-4 text-xs text-slate-600">{formatDate(log.created_at)}</td>
                      <td className="px-5 py-4 font-medium text-slate-800">{log.actor_username || `Account #${log.actor_user_id}`}</td>
                      <td className="px-5 py-4">
                        <span className="rounded-md bg-blue-50 px-2 py-1 text-xs font-semibold text-blue-700">{log.action}</span>
                      </td>
                      <td className="px-5 py-4 text-xs text-slate-600">
                        <div>{log.resource_type || '—'}</div>
                        {log.resource_id != null && <div className="text-slate-400">ID: {log.resource_id}</div>}
                      </td>
                      <td className="max-w-sm whitespace-pre-wrap break-words px-5 py-4 text-xs text-slate-600">
                        {JSON.stringify(log.details || {})}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </div>

      <p className="text-xs leading-5 text-slate-500">
        This page displays audit events currently recorded by the application. It does not claim to include every operational action or CCTV/process event.
      </p>
    </section>
  )
}
