/* Unified Notification Center: Process Alerts, Anomalies, Review Items & System Events in one place. */
import { useEffect, useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { api, useLive, usePoll } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { Empty, Loading, PageHeader, Pill, SEVERITY_CLASS, qs, useToast } from '../components/common.jsx'
import { formatIST } from '../time.js'

const CATEGORY_OPTIONS = [
  { value: '', label: 'All' },
  { value: 'PROCESS_ALERT', label: 'Process Alert' },
  { value: 'ANOMALY', label: 'Anomaly' },
  { value: 'REVIEW', label: 'Review' },
  { value: 'SYSTEM', label: 'System' },
]

const CATEGORY_LABEL = {
  PROCESS_ALERT: 'Process Alert',
  ANOMALY: 'Anomaly',
  REVIEW: 'Review',
  SYSTEM: 'System',
}

export default function Notifications() {
  const [toast, show] = useToast()
  const [searchParams] = useSearchParams()
  const location = useLocation()
  const liveCtx = useLive()
  const initialSeverity = searchParams.get('severity') || location.state?.severity || ''
  const initialCategory = searchParams.get('category') || ''
  const selectedAlertId = searchParams.get('alertId') || location.state?.selectedAlertKey || ''

  const [tab, setTab] = useState('all')
  const [severity, setSeverity] = useState(initialSeverity)
  const [category, setCategory] = useState(initialCategory)
  const [search, setSearch] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')

  useEffect(() => {
    const nextSev = searchParams.get('severity') || location.state?.severity || ''
    const nextCat = searchParams.get('category') || ''
    setSeverity(nextSev)
    if (nextCat) setCategory(nextCat)
  }, [searchParams, location.state])

  const notificationQuery = qs({
    status: tab,
    severity,
    category,
    q: search.trim(),
    date_from: dateFrom,
    date_to: dateTo,
    limit: 100,
  })
  const [data, error, refreshNotifications] = usePoll(
    (signal) => api(`/api/notifications?${notificationQuery}`, { signal }),
    15000,
    [notificationQuery],
    `notifications:list:${notificationQuery}`,
  )

  useEffect(() => {
    if (!liveCtx?.subscribe) return undefined
    const unsubs = [
      liveCtx.subscribe('global_live_event', () => refreshNotifications()),
      liveCtx.subscribe('anomaly', () => refreshNotifications()),
    ]
    return () => unsubs.forEach((fn) => typeof fn === 'function' && fn())
  }, [liveCtx, refreshNotifications])

  const markRead = async (id) => {
    try {
      await api(`/api/notifications/${id}/read`, { method: 'POST' })
      refreshNotifications()
    } catch (e) {
      show('error', e.message)
    }
  }

  const markUnread = async (id) => {
    try {
      await api(`/api/notifications/${id}/unread`, { method: 'POST' })
      refreshNotifications()
    } catch (e) {
      show('error', e.message)
    }
  }

  const markAll = async () => {
    try {
      const r = await api('/api/notifications/read-all', { method: 'POST' })
      show('ok', `${r.marked} acknowledged for this user`)
      refreshNotifications()
    } catch (e) {
      show('error', e.message)
    }
  }

  const totalCount = data?.total ?? 0
  const unreadCount = data?.unread_count ?? 0
  const criticalCount = data?.critical_count ?? 0
  const warningCount = data?.warning_count ?? 0

  return (
    <div className="space-y-5">
      {toast}
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / NOTIFICATIONS"
        title="Notification Center"
        subtitle="All important process alerts, anomalies, review items and system events in one place."
      >
        <button
          type="button"
          className="btn btn-primary"
          onClick={markAll}
          disabled={!unreadCount}
        >
          Acknowledge All
        </button>
      </PageHeader>

      {error && (
        <Banner kind="error">
          {error}
          {!data && (
            <>
              {' '}
              <button type="button" className="btn btn-ghost !py-1" onClick={refreshNotifications}>
                Retry
              </button>
            </>
          )}
        </Banner>
      )}

      {/* KPI SUMMARY CARDS */}
      <section className="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-label="Notification summary">
        <div className="card p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Total notifications</div>
          <div className="mt-1 text-2xl font-bold text-[#171717]">{data ? totalCount : '—'}</div>
        </div>
        <div className="card p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Unread notifications</div>
          <div className="mt-1 text-2xl font-bold text-[#FC5C02]">{data ? unreadCount : '—'}</div>
        </div>
        <div className="card p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Critical notifications</div>
          <div className="mt-1 text-2xl font-bold text-rose-600">{data ? criticalCount : '—'}</div>
        </div>
        <div className="card p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Warning notifications</div>
          <div className="mt-1 text-2xl font-bold text-amber-600">{data ? warningCount : '—'}</div>
        </div>
      </section>

      {/* UNIFIED FILTERS */}
      <section className="card grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 lg:grid-cols-6">
        <div className="flex flex-wrap items-end gap-1 sm:col-span-2 lg:col-span-2" role="tablist" aria-label="Read status">
          {['all', 'unread', 'read'].map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={tab === t}
              className={`btn ${tab === t ? 'btn-primary' : 'btn-ghost'} capitalize`}
              onClick={() => setTab(t)}
            >
              {t}{t === 'unread' && data ? ` (${unreadCount})` : ''}
            </button>
          ))}
        </div>
        <div>
          <label className="label" htmlFor="n-sev">Severity</label>
          <select id="n-sev" className="input w-full" value={severity} onChange={(e) => setSeverity(e.target.value)}>
            <option value="">All</option>
            <option value="CRITICAL">Critical</option>
            <option value="WARNING">Warning</option>
            <option value="INFO">Info</option>
          </select>
        </div>
        <div>
          <label className="label" htmlFor="n-cat">Category</label>
          <select id="n-cat" className="input w-full" value={category} onChange={(e) => setCategory(e.target.value)}>
            {CATEGORY_OPTIONS.map((opt) => (
              <option key={opt.value || 'all'} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="n-from">From Date</label>
          <input id="n-from" type="date" className="input w-full" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="n-to">To Date</label>
          <input id="n-to" type="date" className="input w-full" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
        </div>
        <div className="sm:col-span-2 lg:col-span-6">
          <label className="label" htmlFor="n-search">Search</label>
          <input
            id="n-search"
            type="search"
            className="input w-full"
            placeholder="Search title, description, Basket ID, Camera ID or source..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
      </section>

      {/* UNIFIED NOTIFICATION FEED */}
      <section className="card overflow-hidden">
        {!data ? (
          error ? <Empty text="Notifications could not be loaded." /> : <Loading />
        ) : (() => {
          const term = search.trim().toLowerCase()
          const items = term
            ? data.items.filter((n) => [n.title, n.message, n.category, n.source, n.severity].some((v) => String(v || '').toLowerCase().includes(term)))
            : data.items
          return items.length === 0 ? (
            <Empty text="No notifications match the selected filters." />
          ) : (
            <ul className="divide-y">
              {items.map((n) => {
                const isSelected = Boolean(selectedAlertId) && (
                  String(n.id) === String(selectedAlertId)
                  || String(n.title || '').includes(selectedAlertId)
                  || String(n.message || '').includes(selectedAlertId)
                )
                return (
                  <li
                    key={n.id}
                    className={`flex flex-wrap items-start gap-3 p-4 ${
                      isSelected ? 'bg-[#FFF1E5] ring-2 ring-inset ring-[#F47700]' : n.read ? 'opacity-70' : 'bg-blue-50/40'
                    }`}
                  >
                    <Pill cls={SEVERITY_CLASS[n.severity]}>{n.severity}</Pill>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-[#171717]">{n.title}</span>
                        <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
                          {CATEGORY_LABEL[n.category] || n.category}
                        </span>
                        {n.source && (
                          <span className="text-[11px] text-slate-500">Source: {n.source}</span>
                        )}
                      </div>
                      {n.message && <div className="mt-1 text-sm text-slate-600">{n.message}</div>}
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                        <span>{formatIST(n.created_at)}</span>
                        <span>•</span>
                        <span>{n.read ? 'Read / Acknowledged' : 'Unread'}</span>
                        {n.link && (
                          <>
                            <span>•</span>
                            <Link className="font-semibold text-[#FC5C02] hover:underline" to={n.link}>
                              Open Related Record
                            </Link>
                          </>
                        )}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      {!n.read ? (
                        <button type="button" className="btn btn-ghost !py-1 text-xs" onClick={() => markRead(n.id)}>
                          Acknowledge
                        </button>
                      ) : (
                        <button type="button" className="btn btn-ghost !py-1 text-xs" onClick={() => markUnread(n.id)}>
                          Mark as Unread
                        </button>
                      )}
                    </div>
                  </li>
                )
              })}
            </ul>
          )
        })()}
      </section>
    </div>
  )
}
