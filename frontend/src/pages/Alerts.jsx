import { useMemo, useState } from 'react'
import { api, usePoll } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'

export default function Alerts() {
  const [filter, setFilter] = useState('ALL')
  const [search, setSearch] = useState('')
  const [items, error] = usePoll(
    signal => api('/api/anomalies?limit=100', { signal }),
    5000,
    [],
    'alerts:anomalies',
  )

  const anomalies = Array.isArray(items) ? items : (items?.items || [])
  const kinds = [...new Set(anomalies.map((item) => item.kind).filter(Boolean))]

  const filtered = useMemo(() => anomalies.filter((item) => {
    const matchesType = filter === 'ALL' || item.kind === filter
    const term = search.trim().toLowerCase()
    const matchesSearch = !term || [
      item.kind, item.detail, item.camera_id, item.source, String(item.id),
    ].some((value) => String(value || '').toLowerCase().includes(term))
    return matchesType && matchesSearch
  }), [anomalies, filter, search])

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / EXCEPTIONS"
        title="Alerts & Anomalies"
        subtitle="Recorded detection and basket identity exceptions from the backend."
      />

      {error && <Banner kind="error">Anomaly API error: {error}</Banner>}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        <div className="card p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Loaded records</div>
          <div className="mt-1 text-3xl font-bold">{anomalies.length}</div>
        </div>
        <div className="card p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Anomaly types</div>
          <div className="mt-1 text-3xl font-bold">{kinds.length}</div>
        </div>
        <div className="card p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Filtered records</div>
          <div className="mt-1 text-3xl font-bold">{filtered.length}</div>
        </div>
      </div>

      <section className="card space-y-3 p-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="label" htmlFor="anomaly-type">Anomaly type</label>
            <select id="anomaly-type" className="input w-full" value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="ALL">All types</option>
              {kinds.map((kind) => <option key={kind} value={kind}>{kind}</option>)}
            </select>
          </div>
          <div>
            <label className="label" htmlFor="anomaly-search">Search records</label>
            <input id="anomaly-search" className="input w-full" value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search ID, detail, camera or source..." />
          </div>
        </div>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Anomaly history</h2>
          <p className="mt-1 text-xs text-slate-500">
            Read-only records. No alerts are generated or modified by this page.
          </p>
        </div>
        <table className="w-full">
          <thead>
            <tr><th>ID</th><th>Time</th><th>Type</th><th>Details</th><th>Camera</th><th>Source</th></tr>
          </thead>
          <tbody>
            {filtered.map((item) => (
              <tr key={item.id}>
                <td className="font-mono text-xs">{item.id}</td>
                <td className="whitespace-nowrap font-mono text-xs">{item.at || '—'}</td>
                <td><span className="rounded-full bg-amber-100 px-2 py-1 text-xs font-semibold text-amber-800">{item.kind || 'UNKNOWN'}</span></td>
                <td className="min-w-[260px] text-sm">{item.detail || '—'}</td>
                <td className="text-sm">{item.camera_id || '—'}</td>
                <td className="max-w-xs truncate text-xs" title={item.source || ''}>{item.source || '—'}</td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr><td colSpan="6" className="py-6 text-center text-sm text-slate-400">
                {anomalies.length ? 'No anomalies match this filter.' : 'No anomaly records returned by the backend.'}
              </td></tr>
            )}
          </tbody>
        </table>
      </section>
    </div>
  )
}
