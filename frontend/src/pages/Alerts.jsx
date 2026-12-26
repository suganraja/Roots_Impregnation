import { useMemo, useState } from 'react'
import { api, usePoll } from '../api.jsx'
import { formatIST } from '../time.js'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'

export default function Alerts() {
  const [filter, setFilter] = useState('ALL')
  const [search, setSearch] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [acknowledging, setAcknowledging] = useState({})
  const [acknowledgmentError, setAcknowledgmentError] = useState('')
  const [items, error] = usePoll(
    signal => api('/api/anomalies?limit=100', { signal }),
    5000,
    [],
    'alerts:anomalies',
  )
  const [globalTimeline, globalTimelineError] = usePoll(
    signal => api('/api/global-live/runtime/process/timeline?limit=100', { signal }),
    5000,
    [],
    'alerts:global-timeline',
  )
  const [notifications, notificationsError, refreshNotifications] = usePoll(
    signal => api('/api/notifications?status=all&category=ANOMALY&limit=100', { signal }),
    15000,
    [],
    'alerts:notifications',
  )

  const anomalies = Array.isArray(items) ? items : (items?.items || [])
  const kinds = [...new Set(anomalies.map((item) => item.kind).filter(Boolean))]

  const filtered = useMemo(() => anomalies.filter((item) => {
    const matchesType = filter === 'ALL' || item.kind === filter
    const day = String(item.ts || item.created_at || '').slice(0, 10)
    if (dateFrom && day && day < dateFrom) return false
    if (dateTo && day && day > dateTo) return false
    const term = search.trim().toLowerCase()
    const matchesSearch = !term || [
      item.kind, item.detail, item.camera_id, item.source, String(item.id),
    ].some((value) => String(value || '').toLowerCase().includes(term))
    return matchesType && matchesSearch
  }), [anomalies, filter, search, dateFrom, dateTo])

  const acknowledgeNotification = async (notificationId) => {
    setAcknowledging(previous => ({ ...previous, [notificationId]: true }))
    try {
      await api(`/api/notifications/${notificationId}/read`, { method: 'POST' })
      refreshNotifications()
    } catch (requestError) {
      setAcknowledgmentError(requestError.message || 'Unable to acknowledge the alert.')
    } finally {
      setAcknowledging(previous => ({ ...previous, [notificationId]: false }))
    }
  }

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / EXCEPTIONS"
        title="Alerts & Anomalies"
        subtitle="Recorded detection and basket identity exceptions from the backend."
      />

      {error && <Banner kind="error">Anomaly API error: {error}</Banner>}
      {globalTimelineError && <Banner kind="error">Global LIVE timeline API: {globalTimelineError}</Banner>}
      {notificationsError && <Banner kind="error">Alert acknowledgment API: {notificationsError}</Banner>}
      {acknowledgmentError && <Banner kind="error">{acknowledgmentError}</Banner>}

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

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Persisted acknowledgment alerts</h2>
          <p className="mt-1 text-xs text-slate-500">Real anomaly notifications that can be acknowledged for the current user.</p>
        </div>
        <table className="w-full">
          <thead><tr><th>Severity</th><th>Time</th><th>Alert</th><th>Status</th><th>Action</th></tr></thead>
          <tbody>
            {(notifications?.items || []).map(notification => (
              <tr key={notification.id}>
                <td><span className={`rounded-full px-2 py-1 text-xs font-semibold ${
                  notification.severity === 'CRITICAL'
                    ? 'bg-red-100 text-red-800'
                    : notification.severity === 'WARNING'
                      ? 'bg-amber-100 text-amber-800'
                      : 'bg-slate-100 text-slate-700'
                }`}>{notification.severity}</span></td>
                <td className="whitespace-nowrap font-mono text-xs">{formatIST(notification.created_at)}</td>
                <td className="min-w-[260px] text-sm">
                  <strong>{notification.title}</strong>
                  {notification.message && <p className="mt-1 text-xs text-slate-500">{notification.message}</p>}
                </td>
                <td>{notification.read ? 'Read / acknowledged by this user' : 'Unread / pending'}</td>
                <td>
                  {!notification.read && (
                    <button
                      type="button"
                      className="btn btn-ghost"
                      disabled={acknowledging[notification.id]}
                      onClick={() => acknowledgeNotification(notification.id)}
                    >
                      {acknowledging[notification.id] ? 'Acknowledging...' : 'Acknowledge'}
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {(!notifications?.items?.length) && (
              <tr><td colSpan="5" className="py-5 text-center text-sm text-slate-400">No persisted alert notifications.</td></tr>
            )}
          </tbody>
        </table>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Global LIVE process alerts</h2>
          <p className="mt-1 text-xs text-slate-500">Persisted capacity and transition rejection events.</p>
        </div>
        <table className="w-full">
          <thead><tr><th>Time</th><th>Severity</th><th>Basket</th><th>Event</th><th>Camera</th><th>Zone</th><th>Status</th></tr></thead>
          <tbody>
            {(Array.isArray(globalTimeline) ? globalTimeline : [])
              .filter(event => ['CAPACITY_REJECTED', 'TRANSITION_REJECTED', 'IDENTITY_HOLD'].includes(event.event_type))
              .map((event, index) => (
                <tr key={`${event.basket_id}-${event.event_type}-${event.occurred_at}-${index}`}>
                  <td className="font-mono text-xs">{formatIST(event.occurred_at)}</td>
                  <td><span className="rounded-full bg-amber-100 px-2 py-1 text-xs font-semibold text-amber-800">WARNING</span></td>
                  <td className="font-mono text-xs">{event.basket_id || '—'}</td>
                  <td>{event.event_type.replaceAll('_', ' ')}</td>
                  <td>{event.camera_id || '—'}</td>
                  <td>{event.zone_id || '—'}</td>
                  <td>Pending resolution</td>
                </tr>
              ))}
            {(!Array.isArray(globalTimeline) ||
              globalTimeline.filter(event => ['CAPACITY_REJECTED', 'TRANSITION_REJECTED', 'IDENTITY_HOLD'].includes(event.event_type)).length === 0) && (
              <tr><td colSpan="7" className="py-5 text-center text-sm text-slate-400">No persisted Global LIVE process alerts.</td></tr>
            )}
          </tbody>
        </table>
      </section>

      <section className="card space-y-3 p-4">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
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
          <div>
            <label className="label" htmlFor="anomaly-from">From date</label>
            <input id="anomaly-from" type="date" className="input w-full" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
          </div>
          <div>
            <label className="label" htmlFor="anomaly-to">To date</label>
            <input id="anomaly-to" type="date" className="input w-full" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
          </div>
        </div>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Anomaly history</h2>
          <p className="mt-1 text-xs text-slate-500">
            Persisted anomaly records. Alert acknowledgement is handled by the notification acknowledgment section.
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
                <td className="whitespace-nowrap font-mono text-xs">{formatIST(item.at)}</td>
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
