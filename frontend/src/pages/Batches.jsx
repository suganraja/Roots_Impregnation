import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { Package, Download } from 'lucide-react'
import { api, fmtDur, usePoll, ZONE_NAMES } from '../api.jsx'
import { ZONE_DEFINITIONS } from '../assets/zones/index.js'
import { formatDateTime, formatIST, parseTimestamp } from '../time.js'
import { Banner, StatusBadge } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import BatchReportViewer from '../components/BatchReportViewer.jsx'
import EvidenceLightbox from '../components/EvidenceLightbox.jsx'
import './Batches.css'

const VISIT_STATUS_STYLE = {
  IN_PROGRESS: 'border-sky-200 bg-sky-50 text-sky-700',
  LIMIT_REACHED: 'border-orange-200 bg-orange-50 text-[#FC5C02]',
  OVERDUE: 'border-rose-200 bg-rose-50 text-rose-700',
  COMPLETED_ON_TIME: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  EARLY_EXIT: 'border-blue-200 bg-blue-50 text-blue-700',
  COMPLETED_LATE: 'border-amber-200 bg-amber-50 text-amber-700',
  NOT_CONFIGURED: 'border-slate-200 bg-slate-100 text-slate-600',
}

function formatVisitTimeDifference(row) {
  if (row.status === 'NOT_CONFIGURED' || row.limit_s == null) return 'Not Configured'
  const diffS = row.diff_s != null ? Number(row.diff_s) : Math.abs(Number(row.actual_s || 0) - Number(row.limit_s || 0))
  if (diffS < 0.5 || row.status === 'COMPLETED_ON_TIME' || row.status === 'LIMIT_REACHED') return '00:00'
  if (row.is_active) {
    return row.diff_kind === 'overdue' ? `${fmtDur(diffS)} overdue` : `${fmtDur(diffS)} remaining`
  }
  return row.diff_kind === 'early' ? `${fmtDur(diffS)} early` : `${fmtDur(diffS)} late`
}

function computeTransitDurations(rows) {
  const byBasket = new Map()
  for (const row of rows) {
    if (!row?.basket_id) continue
    if (!byBasket.has(row.basket_id)) byBasket.set(row.basket_id, [])
    byBasket.get(row.basket_id).push(row)
  }
  const transitById = new Map()
  for (const visits of byBasket.values()) {
    visits.sort((a, b) => String(a.entry_at_iso || '').localeCompare(String(b.entry_at_iso || '')))
    for (let i = 1; i < visits.length; i += 1) {
      const prevExit = visits[i - 1]?.exit_at_iso ? parseTimestamp(visits[i - 1].exit_at_iso) : null
      const curEntry = visits[i]?.entry_at_iso ? parseTimestamp(visits[i].entry_at_iso) : null
      if (prevExit && curEntry) {
        const diffS = Math.max(0, Math.round((curEntry.getTime() - prevExit.getTime()) / 1000))
        transitById.set(visits[i].id, diffS)
      }
    }
  }
  return transitById
}

export default function Batches() {
  const [f, setF] = useState({ q: '', zone: '', status: '', date_from: '', date_to: '' })
  const [sortDir, setSortDir] = useState('desc')
  const [page, setPage] = useState(1)
  const [open, setOpen] = useState(null)
  const [reportBatchId, setReportBatchId] = useState(null)

  const queryParams = useMemo(() => {
    const p = new URLSearchParams()
    if (f.q.trim()) p.set('q', f.q.trim())
    if (f.zone) p.set('zone', f.zone)
    if (f.status) p.set('status', f.status)
    if (f.date_from) p.set('date_from', f.date_from)
    if (f.date_to) p.set('date_to', f.date_to)
    p.set('sort_by', 'entry_time')
    p.set('sort_dir', sortDir)
    p.set('page', String(page))
    p.set('page_size', '15')
    return p.toString()
  }, [f, sortDir, page])

  const exportParams = useMemo(() => {
    const p = new URLSearchParams()
    if (f.q.trim()) p.set('q', f.q.trim())
    if (f.zone) p.set('zone', f.zone)
    if (f.status) p.set('status', f.status)
    if (f.date_from) p.set('date_from', f.date_from)
    if (f.date_to) p.set('date_to', f.date_to)
    p.set('sort_by', 'entry_time')
    p.set('sort_dir', sortDir)
    return p.toString()
  }, [f, sortDir])

  const [data, err] = usePoll(
    (signal) => api(`/api/master-dashboard/tank-duration-monitoring?${queryParams}`, { signal }),
    5000,
    [queryParams],
    `batches:consolidated:${queryParams}`,
  )

  const setField = (k) => (e) => {
    setF((prev) => ({ ...prev, [k]: e.target.value }))
    setPage(1)
  }

  const summary = data?.summary
  const items = data?.items || []
  const transitById = useMemo(() => computeTransitDurations(items), [items])
  const totalVisits = data?.total ?? summary?.filtered_visits ?? 0
  const totalPages = data?.pages ?? 1
  const exportHref = `/api/master-dashboard/tank-duration-monitoring/export?${exportParams}`

  return (
    <div className="batch-management-page space-y-4">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / PRODUCTION"
        title="Batch Management"
        subtitle="Create, manage and review production batches."
      >
        <a
          href={exportHref}
          className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#FC5C02] px-3 text-xs font-bold text-white transition hover:bg-[#e05202]"
        >
          <Download size={14} aria-hidden="true" />
          Download Excel
        </a>
      </PageHeader>

      <section
        aria-label="Production Batches Report"
        className="overflow-hidden rounded-xl border border-[#F2DDCE] bg-white shadow-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#171717] bg-[#171717] px-4 py-3 text-white">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-[#FC5C02]/50 bg-white/10 text-[#FC5C02]">
              <Package size={16} aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <h2 className="truncate text-sm font-bold tracking-tight text-white">
                Production Batches
              </h2>
              <p className="truncate text-xs text-neutral-300">
                Consolidated batch and confirmed tank visit production report.
              </p>
            </div>
          </div>
          <a
            href={exportHref}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#FC5C02] px-3 text-xs font-bold text-white transition hover:bg-[#e05202]"
          >
            <Download size={14} aria-hidden="true" />
            Download Excel
          </a>
        </div>

        <div className="space-y-4 p-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <article className="rounded-xl border border-[#F2DDCE] bg-[#FFFAF6] p-3.5">
              <span className="block text-xs font-semibold text-[#777777]">Total Batches</span>
              <strong className="mt-1 block text-2xl font-bold text-[#171717]">
                {summary ? summary.total_batches ?? 0 : '—'}
              </strong>
            </article>
            <article className="rounded-xl border border-[#F2DDCE] bg-[#FFFAF6] p-3.5">
              <span className="block text-xs font-semibold text-[#777777]">Unique Baskets</span>
              <strong className="mt-1 block text-2xl font-bold text-[#FC5C02]">
                {summary ? summary.unique_baskets ?? 0 : '—'}
              </strong>
            </article>
            <article className="rounded-xl border border-[#F2DDCE] bg-[#FFFAF6] p-3.5">
              <span className="block text-xs font-semibold text-[#777777]">Total Tank Visits</span>
              <strong className="mt-1 block text-2xl font-bold text-[#171717]">
                {data ? totalVisits : '—'}
              </strong>
            </article>
            <article className="rounded-xl border border-[#F2DDCE] bg-[#FFFAF6] p-3.5">
              <span className="block text-xs font-semibold text-[#777777]">Tank Zones Recorded</span>
              <strong className="mt-1 block text-2xl font-bold text-[#16A34A]">
                {summary ? summary.zones_recorded ?? 0 : '—'}
              </strong>
            </article>
          </div>

          <div className="grid grid-cols-1 gap-2.5 rounded-lg border border-[#F2DDCE] bg-[#FFF7F0] p-3 sm:grid-cols-2 lg:grid-cols-6">
            <div>
              <label htmlFor="batches-search" className="label">Batch ID / Basket ID</label>
              <input
                id="batches-search"
                className="input w-full"
                value={f.q}
                onChange={setField('q')}
                placeholder="Search Batch or Basket..."
              />
            </div>
            <div>
              <label htmlFor="batches-zone" className="label">Tank / Zone</label>
              <select
                id="batches-zone"
                className="input w-full"
                value={f.zone}
                onChange={setField('zone')}
              >
                <option value="">All Tanks (Z1–Z7)</option>
                {ZONE_DEFINITIONS.map((z) => (
                  <option key={z.id} value={z.id}>{z.id} – {z.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="batches-status" className="label">Status</label>
              <select
                id="batches-status"
                className="input w-full"
                value={f.status}
                onChange={setField('status')}
              >
                <option value="">All Statuses</option>
                <option value="IN_PROGRESS">IN_PROGRESS</option>
                <option value="LIMIT_REACHED">LIMIT_REACHED</option>
                <option value="OVERDUE">OVERDUE</option>
                <option value="COMPLETED_ON_TIME">COMPLETED_ON_TIME</option>
                <option value="EARLY_EXIT">EARLY_EXIT</option>
                <option value="COMPLETED_LATE">COMPLETED_LATE</option>
                <option value="NOT_CONFIGURED">NOT_CONFIGURED</option>
              </select>
            </div>
            <div>
              <label htmlFor="batches-from" className="label">From Date</label>
              <input
                id="batches-from"
                type="date"
                className="input w-full"
                value={f.date_from}
                onChange={setField('date_from')}
              />
            </div>
            <div>
              <label htmlFor="batches-to" className="label">To Date</label>
              <input
                id="batches-to"
                type="date"
                className="input w-full"
                value={f.date_to}
                onChange={setField('date_to')}
              />
            </div>
            <div className="flex flex-col justify-end">
              <span className="label">Sort by Entry Date &amp; Time</span>
              <button
                type="button"
                onClick={() => {
                  setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'))
                  setPage(1)
                }}
                className="btn h-[38px] w-full border-[#FC5C02] bg-[#FC5C02] text-xs font-bold text-white hover:bg-[#e05202]"
              >
                {sortDir === 'desc' ? 'Descending' : 'Ascending'}
              </button>
            </div>
          </div>

          {err && <Banner kind="error">{err}</Banner>}

          <div className="overflow-x-auto rounded-xl border border-[#F2DDCE]">
            <table className="w-full text-left text-xs">
              <thead className="bg-[#FFFAF6]">
                <tr>
                  <th>Batch ID</th>
                  <th>Basket ID</th>
                  <th>Tank / Zone</th>
                  <th>Entry Date &amp; Time</th>
                  <th>Exit Date &amp; Time</th>
                  <th>Actual Duration</th>
                  <th>Transit Duration</th>
                  <th>Configured Time Limit</th>
                  <th>Time Difference</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {items.map((row) => {
                  const hasBatch = Boolean(row.batch_id && row.batch_id !== '—')
                  const badgeClass = VISIT_STATUS_STYLE[row.status] || VISIT_STATUS_STYLE.NOT_CONFIGURED
                  return (
                    <tr key={row.id} className="border-t border-[#F2DDCE]/60 hover:bg-[#FFFAF6]">
                      <td>
                        {hasBatch ? (
                          <button
                            type="button"
                            className="font-semibold text-[#171717] hover:text-[#FC5C02] hover:underline"
                            onClick={() => setReportBatchId(row.batch_id)}
                            title="Open individual batch production report"
                          >
                            {row.batch_id}
                          </button>
                        ) : (
                          <span className="font-medium text-neutral-500">Unassigned</span>
                        )}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="font-bold text-[#FC5C02] hover:underline"
                          onClick={() => setOpen(row.basket_id)}
                          title="View basket visit history"
                        >
                          {row.basket_id}
                        </button>
                      </td>
                      <td className="font-semibold text-[#383838]">
                        {row.zone_id} – {row.tank_name}
                      </td>
                      <td className="font-mono">{row.entry_at || '—'}</td>
                      <td className="font-mono">
                        {row.exit_at ? row.exit_at : <span className="font-semibold text-[#FC5C02]">In Tank</span>}
                      </td>
                      <td className="font-mono font-semibold">{fmtDur(row.actual_s)}</td>
                      <td className="font-mono text-neutral-600">{transitById.has(row.id) ? fmtDur(transitById.get(row.id)) : '—'}</td>
                      <td className="font-mono">
                        {row.limit_s != null ? fmtDur(row.limit_s) : 'Not Configured'}
                      </td>
                      <td className="font-semibold">{formatVisitTimeDifference(row)}</td>
                      <td>
                        <span className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-bold ${badgeClass}`}>
                          {row.status}
                        </span>
                      </td>
                    </tr>
                  )
                })}
                {items.length === 0 && (
                  <tr>
                    <td colSpan={10} className="py-8 text-center text-sm text-neutral-500">
                      {err ? 'Unable to load production visit records.' : 'No confirmed tank visit records match the selected filters.'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-neutral-600">
            <span>
              Showing {items.length} of {totalVisits} confirmed visits
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="rounded-md border border-[#F2DDCE] bg-white px-3 py-1.5 font-semibold text-[#171717] hover:border-[#FC5C02] disabled:opacity-40"
              >
                Previous
              </button>
              <span className="font-semibold">
                Page {page} of {totalPages}
              </span>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="rounded-md border border-[#F2DDCE] bg-white px-3 py-1.5 font-semibold text-[#171717] hover:border-[#FC5C02] disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        </div>
      </section>

      {open && <Detail id={open} onClose={() => setOpen(null)} />}
      {reportBatchId && (
        <BatchReportViewer
          batchId={reportBatchId}
          onClose={() => setReportBatchId(null)}
        />
      )}
    </div>
  )
}

export function BasketDetailsModal({ id, onClose }) {
  const [b, setB] = useState(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(true)
  const [reloadNonce, setReloadNonce] = useState(0)
  const [lightboxIndex, setLightboxIndex] = useState(null)

  useEffect(() => {
    const oldBody = document.body.style.overflow
    const oldHtml = document.documentElement.style.overflow
    document.body.style.overflow = 'hidden'
    document.documentElement.style.overflow = 'hidden'
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose?.()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => {
      document.body.style.overflow = oldBody
      document.documentElement.style.overflow = oldHtml
      window.removeEventListener('keydown', onKeyDown)
    }
  }, [onClose])

  useEffect(() => {
    let active = true
    const controller = new AbortController()
    setB(null)
    setErr('')
    setLoading(true)

    api(`/api/baskets/${encodeURIComponent(id)}`, { signal: controller.signal })
      .then((res) => {
        if (!active) return
        setB(res)
        setErr('')
      })
      .catch((error) => {
        if (!active || error?.name === 'AbortError') return
        setErr(error?.message || 'Unable to load basket details')
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [id, reloadNonce])

  const formatDiff = (v) => {
    if (v.limit_s == null || v.visit_status === 'NOT_CONFIGURED') return 'Not Configured'
    const diffS = v.diff_s != null ? Number(v.diff_s) : Math.abs(Number(v.actual_s || 0) - Number(v.limit_s || 0))
    if (diffS < 0.5 || v.visit_status === 'COMPLETED_ON_TIME' || v.visit_status === 'LIMIT_REACHED') return '00:00'
    if (v.running) return v.diff_kind === 'overdue' ? `${fmtDur(diffS)} overdue` : `${fmtDur(diffS)} remaining`
    return v.diff_kind === 'early' ? `${fmtDur(diffS)} early` : `${fmtDur(diffS)} late`
  }

  const visitStatusLabel = (v) => {
    if (v.running) return v.visit_status === 'OVERDUE' ? 'Delayed (In Tank)' : 'In Tank'
    if (v.visit_status === 'NOT_CONFIGURED' || v.limit_s == null) return 'Not Configured'
    if (v.visit_status === 'COMPLETED_LATE' || v.visit_status === 'OVERDUE') return 'Delayed'
    if (v.exit_at) return 'Normal'
    return v.visit_status || 'Recorded'
  }

  const assignments = b?.batch_assignments || []
  const visits = b?.visits || []
  const evidence = b?.evidence || []

  const modalNode = (
    <div className="bm-detail-backdrop" role="dialog" aria-modal="true" aria-label={`Basket details ${id}`} onClick={onClose}>
      <div className="bm-detail-panel space-y-4" onClick={(e) => e.stopPropagation()}>
        <div className="bm-detail-header">
          <div>
            <span className="text-[11px] font-bold uppercase tracking-wider text-[#FC5C02]">Basket Details</span>
            <h2 className="bm-detail-title">{id}</h2>
          </div>
          <button type="button" className="bm-close-button" onClick={onClose}>Close</button>
        </div>

        {loading && !b && (
          <div className="rounded-lg border border-[#F2DDCE] bg-[#FFF7F0] p-4 text-sm font-medium text-[#555555]">
            Loading basket details...
          </div>
        )}

        {err && (
          <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
            <span>{err}</span>
            <button
              type="button"
              onClick={() => setReloadNonce((n) => n + 1)}
              className="rounded border border-rose-300 bg-white px-2.5 py-1 text-xs font-bold text-rose-700 hover:bg-rose-100"
            >
              Retry
            </button>
          </div>
        )}

        {b && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={b.status} />
              <span className="text-xs text-slate-500">
                Total Duration: <strong className="font-mono text-[#171717]">{fmtDur(b.total_duration_s)}</strong>
              </span>
            </div>

            <div className="bm-detail-meta">
              <div><span className="label">Basket ID</span><b>{b.basket_id || id}</b></div>
              <div><span className="label">Current Batch ID</span><b>{b.batch_id || 'Unassigned'}</b></div>
              <div><span className="label">Current Status</span><b>{b.status || '—'}</b></div>
              <div><span className="label">Current Tank / Zone</span><b>{b.current_zone ? `${b.current_zone} – ${b.current_zone_name || ''}` : '—'}</b></div>
              <div><span className="label">Assigned Camera</span><b>{b.camera_id || '—'}</b></div>
              <div><span className="label">First Recorded Entry</span><b>{b.first_entry_at ? formatDateTime(b.first_entry_at) : '—'}</b></div>
              <div><span className="label">Latest Confirmed Movement</span><b>{b.latest_movement_at ? formatDateTime(b.latest_movement_at) : '—'}</b></div>
              <div><span className="label">Total Confirmed Tank Visits</span><b>{b.total_visits ?? visits.length}</b></div>
            </div>

            <div>
              <h3 className="mb-1.5 text-xs font-bold uppercase tracking-wider text-[#171717]">Batch Assignment History</h3>
              {assignments.length === 0 ? (
                <p className="rounded-lg border border-dashed border-[#F2DDCE] bg-[#FFFAF6] px-3 py-2 text-xs text-neutral-500">
                  No batch assignments recorded.
                </p>
              ) : (
                <div className="overflow-x-auto rounded-lg border border-[#F2DDCE]">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr>
                        <th>Batch ID</th>
                        <th>Slot</th>
                        <th>Assignment Date &amp; Time</th>
                        <th>Batch Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {assignments.map((a, idx) => (
                        <tr key={`${a.batch_id}-${idx}`}>
                          <td className="font-mono font-semibold">{a.batch_id}</td>
                          <td>{a.slot ?? '—'}</td>
                          <td className="font-mono">{a.assigned_at ? formatDateTime(a.assigned_at) : '—'}</td>
                          <td>{a.batch_status || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div>
              <h3 className="mb-1.5 text-xs font-bold uppercase tracking-wider text-[#171717]">Complete Tank Movement History</h3>
              <div className="overflow-x-auto rounded-lg border border-[#F2DDCE]">
                <table className="bm-journey-table w-full text-left text-xs">
                  <thead>
                    <tr>
                      <th>Visit No.</th>
                      <th>Batch ID</th>
                      <th>Basket ID</th>
                      <th>Tank / Zone</th>
                      <th>Entry Date &amp; Time</th>
                      <th>Exit Date &amp; Time</th>
                      <th>Actual Duration</th>
                      <th>Configured Time Limit</th>
                      <th>Time Difference</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visits.length === 0 ? (
                      <tr><td colSpan={10} className="py-4 text-center text-neutral-500">No confirmed tank visits recorded.</td></tr>
                    ) : visits.map((v, idx) => (
                      <tr key={`${v.zone_id}-${v.visit_no}-${idx}`}>
                        <td>{v.visit_no ?? idx + 1}</td>
                        <td className="font-mono">{v.batch_id || b.batch_id || 'Unassigned'}</td>
                        <td className="font-mono font-semibold text-[#FC5C02]">{v.basket_id || b.basket_id || id}</td>
                        <td>{v.zone_id ? `${v.zone_id} – ${v.zone_name || v.zone_id}` : v.zone_name || '—'}</td>
                        <td className="font-mono">{v.entry_at ? formatIST(v.entry_at) : '—'}</td>
                        <td className="font-mono">{v.exit_at ? formatIST(v.exit_at) : <span className="font-semibold text-[#FC5C02]">In Tank</span>}</td>
                        <td className="font-mono font-semibold">{fmtDur(v.actual_s)}</td>
                        <td className="font-mono">{v.limit_s != null ? fmtDur(v.limit_s) : 'Not Configured'}</td>
                        <td>{formatDiff(v)}</td>
                        <td className="font-semibold">{visitStatusLabel(v)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div>
              <h3 className="mb-1.5 text-xs font-bold uppercase tracking-wider text-[#171717]">Evidence</h3>
              {evidence.length === 0 ? (
                <p className="rounded-lg border border-dashed border-[#F2DDCE] bg-[#FFFAF6] px-3 py-2 text-xs text-neutral-500">
                  No Evidence Available
                </p>
              ) : (() => {
                const indexed = evidence.map((ev, idx) => ({ ev, idx }))
                const isEntry = (t) => ['ZONE_ENTER', 'ENTRY'].includes(String(t || '').toUpperCase())
                const isExit = (t) => ['ZONE_EXIT', 'EXIT'].includes(String(t || '').toUpperCase())
                const groups = [
                  { title: 'ENTRY Evidence', items: indexed.filter(({ ev }) => isEntry(ev.event_type)) },
                  { title: 'EXIT Evidence', items: indexed.filter(({ ev }) => isExit(ev.event_type)) },
                  { title: 'Other Available Evidence', items: indexed.filter(({ ev }) => !isEntry(ev.event_type) && !isExit(ev.event_type)) },
                ].filter((g) => g.items.length > 0)

                return (
                  <div className="space-y-3">
                    {groups.map((group) => (
                      <div key={group.title}>
                        <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-[#FC5C02]">
                          {group.title}
                        </div>
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          {group.items.map(({ ev, idx }) => {
                            const typeBadge = isEntry(ev.event_type) ? 'ENTRY' : isExit(ev.event_type) ? 'EXIT' : (ev.event_type || 'EVIDENCE')
                            return (
                              <button
                                key={ev.id ?? idx}
                                type="button"
                                onClick={() => setLightboxIndex(idx)}
                                className="flex w-full items-center gap-3 rounded-lg border border-[#F2DDCE] bg-[#FFFAF6] p-2 text-left text-xs transition hover:border-[#FC5C02] hover:bg-[#FFF0E5]"
                              >
                                {ev.image_url ? (
                                  <img
                                    src={ev.image_url}
                                    alt={`${typeBadge} ${ev.zone_id || ''}`}
                                    loading="lazy"
                                    className="h-14 w-20 shrink-0 rounded object-cover"
                                  />
                                ) : (
                                  <div className="flex h-14 w-20 shrink-0 items-center justify-center rounded bg-slate-200 text-[10px] font-semibold text-slate-600">
                                    {ev.capture_status || 'UNAVAILABLE'}
                                  </div>
                                )}
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-center gap-1.5">
                                    <span className="rounded bg-[#171717] px-1.5 py-0.5 text-[10px] font-bold text-white">{typeBadge}</span>
                                    <span className="truncate font-bold text-[#171717]">
                                      {ev.zone_id ? `${ev.zone_id}${ev.zone_name ? ` – ${ev.zone_name}` : ''}` : 'Not Available'}
                                    </span>
                                  </div>
                                  <div className="mt-1 truncate text-neutral-600">{ev.captured_at || 'Not Available'}</div>
                                  <div className="text-[11px] font-semibold text-[#FC5C02]">Click to preview</div>
                                </div>
                              </button>
                            )
                          })}
                        </div>
                      </div>
                    ))}
                  </div>
                )
              })()}
            </div>
          </>
        )}
      </div>
      {lightboxIndex !== null && (
        <EvidenceLightbox
          items={evidence}
          initialIndex={lightboxIndex}
          basketId={b?.basket_id || id}
          batchId={b?.batch_id}
          onClose={() => setLightboxIndex(null)}
        />
      )}
    </div>
  )
  return typeof document !== 'undefined' ? createPortal(modalNode, document.body) : modalNode
}

function Detail({ id, onClose }) {
  return <BasketDetailsModal id={id} onClose={onClose} />
}


