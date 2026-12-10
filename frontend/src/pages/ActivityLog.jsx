import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.jsx'
import { PageHeader } from '../components/common.jsx'

function formatDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString()
}

export default function ActivityLog({ endpoint, title, description, accessLabel }) {
  const [logs, setLogs] = useState([])
  const [hasLoaded, setHasLoaded] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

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
            <p className="text-xs text-slate-500">{logs.length} event(s) returned</p>
          </div>
          <button type="button" onClick={loadLogs} disabled={loading}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
            {loading ? 'Loading...' : 'Refresh'}
          </button>
        </div>

        {error && <div role="alert" className="m-5 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
        {!hasLoaded
          ? loading && <p className="p-6 text-sm text-slate-500">Loading activity...</p>
          : logs.length === 0 ? <p className="p-6 text-sm text-slate-500">No recorded activity found.</p> : (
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
                  {logs.map(log => (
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
