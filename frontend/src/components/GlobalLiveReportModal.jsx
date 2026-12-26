import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api.jsx'
import { formatDateTime } from '../time.js'
import '../pages/Batches.css'

export function visitOrdinal(visitNo) {
  const n = Number(visitNo) || 1
  if (n % 100 >= 11 && n % 100 <= 13) return `${n}th Entry`
  if (n % 10 === 1) return `${n}st Entry`
  if (n % 10 === 2) return `${n}nd Entry`
  if (n % 10 === 3) return `${n}rd Entry`
  return `${n}th Entry`
}

function fmtDuration(seconds) {
  if (seconds == null || !Number.isFinite(Number(seconds))) return '—'
  const total = Math.max(0, Math.round(Number(seconds)))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  return h > 0 ? `${h}h ${m}m ${s}s` : `${m}m ${s}s`
}

export function GlobalLiveReportContent({
  mode,
  entityId,
  report,
  loading,
  error,
  includeAdvanced,
  onToggleAdvanced,
  downloading,
  onDownload,
  onPrint,
  onClose,
}) {
  const isBatch = mode === 'batch'
  const batch = report?.batch || {}
  const basket = report?.basket || {}
  const summary = report?.summary || {}
  const baskets = report?.baskets || []
  const movements = report?.movement_history || []
  const [evidenceItems, setEvidenceItems] = useState([])
  const [evidenceLoading, setEvidenceLoading] = useState(false)

  useEffect(() => {
    const targetBasketId = !isBatch ? (basket.basket_id || entityId) : null
    if (!targetBasketId) {
      setEvidenceItems([])
      return
    }
    let active = true
    setEvidenceLoading(true)
    api(`/api/global-live/evidence/baskets/${encodeURIComponent(targetBasketId)}`)
      .then((res) => {
        if (active) setEvidenceItems(Array.isArray(res?.items) ? res.items : [])
      })
      .catch(() => {
        if (active) setEvidenceItems([])
      })
      .finally(() => {
        if (active) setEvidenceLoading(false)
      })
    return () => { active = false }
  }, [isBatch, basket.basket_id, entityId])

  return (
    <section className="bm-batch-report-window" data-testid={`global-live-${mode}-report-modal`}>
      <header className="bm-batch-report-header">
        <div className="bm-batch-report-brand">
          <img
            src="/roots-company-logo-removebg-preview.png"
            alt="Roots company logo"
          />
          <div>
            <h2>ROOTS CAST PRIVATE LIMITED</h2>
            <p>COIMBATORE - IMPREGNATION PROCESS MONITORING</p>
          </div>
        </div>
        <div className="bm-batch-report-header-actions">
          <button type="button" onClick={onPrint} disabled={!report}>
            Print
          </button>
          <button type="button" onClick={() => onDownload('pdf')} disabled={!report || !!downloading}>
            {downloading === 'pdf' ? 'Preparing...' : 'Export PDF'}
          </button>
          <button type="button" onClick={() => onDownload('xlsx')} disabled={!report || !!downloading}>
            {downloading === 'xlsx' ? 'Preparing...' : 'Export Excel'}
          </button>
          <button type="button" onClick={() => onDownload('csv')} disabled={!report || !!downloading}>
            {downloading === 'csv' ? 'Preparing...' : 'Export CSV'}
          </button>
          <button type="button" className="bm-batch-report-close" onClick={onClose}>
            Close
          </button>
        </div>
      </header>

      <div className="bm-batch-report-scroll">
        {loading && <p className="bm-batch-report-message">Loading {isBatch ? 'batch' : 'basket'} production report...</p>}
        {error && <p className="bm-batch-report-error" role="alert">{error}</p>}

        {report && (
          <article className="bm-batch-report-paper">
            <div className="bm-batch-report-title">
              <p>PRODUCTION QUALITY &amp; PROCESS RECORD</p>
              <h1>{isBatch ? 'BATCH PRODUCTION REPORT' : 'BASKET PRODUCTION REPORT'}</h1>
              <strong>{entityId}</strong>
            </div>

            <section className="bm-batch-report-section">
              <h2>1. REPORT INFORMATION</h2>
              <div className="bm-batch-report-info-grid">
                <div><span>Report ID</span><strong>{report.report_id || '—'}</strong></div>
                <div><span>Generated At</span><strong>{report.generated_at ? formatDateTime(report.generated_at) : '—'}</strong></div>
                <div><span>{isBatch ? 'Batch ID' : 'Basket ID'}</span><strong>{entityId}</strong></div>
                <div><span>Report Type</span><strong>{report.report_type || (isBatch ? 'BATCH PRODUCTION REPORT' : 'BASKET PRODUCTION REPORT')}</strong></div>
                <div><span>Report Status</span><strong>{isBatch ? (batch.completion_status || batch.status || '—') : (basket.process_status || '—')}</strong></div>
              </div>
            </section>

            {isBatch ? (
              <>
                <section className="bm-batch-report-section">
                  <h2>2. BATCH OVERVIEW</h2>
                  <div className="bm-batch-report-info-grid">
                    <div><span>Batch ID</span><strong>{batch.batch_id || entityId}</strong></div>
                    <div><span>Batch Status</span><strong>{batch.status || '—'}</strong></div>
                    <div><span>Created At</span><strong>{batch.created_at ? formatDateTime(batch.created_at) : '—'}</strong></div>
                    <div><span>Completed At</span><strong>{batch.completed_at ? formatDateTime(batch.completed_at) : 'In Progress'}</strong></div>
                    <div><span>Total Basket Capacity</span><strong>{batch.capacity ?? 2}</strong></div>
                    <div><span>Confirmed Basket Count</span><strong>{batch.confirmed_basket_count ?? baskets.length}</strong></div>
                    <div><span>Pending Slots</span><strong>{batch.pending_basket_slots ?? 0}</strong></div>
                    <div><span>Completion</span><strong>{batch.completion_status || '—'} ({batch.completion_percent ?? 0}%)</strong></div>
                  </div>
                </section>

                <section className="bm-batch-report-section">
                  <h2>3. BASKET-WISE PRODUCTION SUMMARY</h2>
                  <div className="bm-batch-report-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Slot</th>
                          <th>Basket ID</th>
                          <th>Current Zone</th>
                          <th>Completed Stages</th>
                          <th>Pending Stages</th>
                          <th>Total Duration</th>
                          <th>Process Status</th>
                          <th>Tracking Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {baskets.map((item) => (
                          <tr key={`sum-${item.basket_id}`}>
                            <td>{item.slot}</td>
                            <td>{item.basket_id}</td>
                            <td>{item.current_zone || 'Not Entered'}</td>
                            <td>{item.completed_stages?.length ? item.completed_stages.join(', ') : 'None'}</td>
                            <td>{item.pending_stages?.length ? item.pending_stages.join(', ') : 'None'}</td>
                            <td>{fmtDuration(item.total_duration_s)}</td>
                            <td>{item.status || '—'}</td>
                            <td>{item.tracking_status || '—'}</td>
                          </tr>
                        ))}
                        {!baskets.length && (
                          <tr><td colSpan={8}>No baskets recorded in this batch.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="bm-batch-report-section">
                  <h2>4. INDIVIDUAL BASKET DETAILS</h2>
                  {baskets.map((item) => (
                    <div className="bm-batch-report-basket" key={item.basket_id}>
                      <div className="bm-batch-report-basket-heading">
                        <strong>{item.basket_id} (Slot {item.slot})</strong>
                        <span>{item.status || '—'} · {item.current_zone || 'Not Entered'}</span>
                      </div>
                      <div className="bm-batch-report-info-grid">
                        <div><span>Current Camera</span><strong>{item.current_camera || '—'}</strong></div>
                        <div><span>Assignment Status</span><strong>{item.assignment_status || 'CONFIRMED'}</strong></div>
                        <div><span>Completed Stages</span><strong>{item.completed_stages?.length ? item.completed_stages.join(', ') : 'None'}</strong></div>
                        <div><span>Pending Stages</span><strong>{item.pending_stages?.length ? item.pending_stages.join(', ') : 'None'}</strong></div>
                        <div><span>Tracking Status</span><strong>{item.tracking_status || '—'}</strong></div>
                        <div><span>Overdue Visits</span><strong>{item.overdue_visits ?? 0}</strong></div>
                      </div>
                    </div>
                  ))}
                  {!baskets.length && <p>No linked baskets in this batch.</p>}
                </section>

                <section className="bm-batch-report-section">
                  <h2>5. COMPLETE TANK MOVEMENT HISTORY</h2>
                  <div className="bm-batch-report-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Basket ID</th>
                          <th>Slot</th>
                          <th>Visit</th>
                          <th>Zone</th>
                          <th>Camera</th>
                          <th>Entry Time</th>
                          <th>Exit Time</th>
                          <th>Duration</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(report.movement_history || []).map((v, idx) => (
                          <tr key={`mv-${v.basket_id}-${v.zone}-${v.visit_no}-${idx}`}>
                            <td>{v.basket_id}</td>
                            <td>{v.slot}</td>
                            <td>{visitOrdinal(v.visit_no)}{v.visit_no > 1 ? ' (Re-entry)' : ''}</td>
                            <td>{v.zone}</td>
                            <td>{v.camera_id || '—'}</td>
                            <td>{v.entry_at ? formatDateTime(v.entry_at) : '—'}</td>
                            <td>{v.exit_at ? formatDateTime(v.exit_at) : 'In Progress'}</td>
                            <td>{fmtDuration(v.duration_s)}</td>
                            <td>{v.visit_status || (v.exit_at ? 'Completed' : 'In Progress')}</td>
                          </tr>
                        ))}
                        {!(report.movement_history || []).length && (
                          <tr><td colSpan={9}>No confirmed zone movements recorded.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="bm-batch-report-section">
                  <h2>6. BASKET ASSIGNMENT HISTORY</h2>
                  <div className="bm-batch-report-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Slot</th>
                          <th>Basket ID</th>
                          <th>Assignment Status</th>
                          <th>Assigned At</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(report.assignment_history || baskets).map((item) => (
                          <tr key={`assign-${item.slot}-${item.basket_id}`}>
                            <td>{item.slot}</td>
                            <td>{item.basket_id}</td>
                            <td>{item.assignment_status || 'CONFIRMED'}</td>
                            <td>{item.assigned_at ? formatDateTime(item.assigned_at) : '—'}</td>
                          </tr>
                        ))}
                        {!baskets.length && (
                          <tr><td colSpan={4}>No basket assignments recorded.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="bm-batch-report-section">
                  <h2>7. ADVANCED TRACKER &amp; IDENTITY LINK HISTORY</h2>
                  <div className="bm-batch-report-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Basket ID</th>
                          <th>Camera</th>
                          <th>Local Track</th>
                          <th>Link Status</th>
                          <th>Confidence</th>
                          <th>First Seen</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(report.tracker_links || []).map((lnk, idx) => (
                          <tr key={`lnk-${lnk.basket_id}-${idx}`}>
                            <td>{lnk.basket_id}</td>
                            <td>{lnk.camera_id}</td>
                            <td>{lnk.local_track_id}</td>
                            <td>{lnk.link_status || '—'}</td>
                            <td>{lnk.confidence != null ? `${Math.round(lnk.confidence * 100)}%` : '—'}</td>
                            <td>{lnk.first_seen_at ? formatDateTime(lnk.first_seen_at) : '—'}</td>
                          </tr>
                        ))}
                        {!(report.tracker_links || []).length && (
                          <tr><td colSpan={6}>No tracker identity links recorded.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="bm-batch-report-section">
                  <h2>8. COMPLETE AUDIT / EVENT TIMELINE</h2>
                  <div className="bm-batch-report-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Occurred At</th>
                          <th>Basket ID</th>
                          <th>Event Type</th>
                          <th>Camera</th>
                          <th>Zone</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(report.event_timeline || []).map((ev, idx) => (
                          <tr key={`ev-${ev.id || idx}`}>
                            <td>{ev.occurred_at ? formatDateTime(ev.occurred_at) : '—'}</td>
                            <td>{ev.basket_id || '—'}</td>
                            <td>{ev.event_type}</td>
                            <td>{ev.camera_id || '—'}</td>
                            <td>{ev.zone_id || '—'}</td>
                          </tr>
                        ))}
                        {!(report.event_timeline || []).length && (
                          <tr><td colSpan={5}>No audit events recorded.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="bm-batch-report-section">
                  <h2>9. PROCESS EXCEPTIONS &amp; AUTOMATIC RECOVERY DIAGNOSTICS</h2>
                  <div className="bm-batch-report-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Basket ID</th>
                          <th>Camera</th>
                          <th>Zone</th>
                          <th>Status</th>
                          <th>Reason</th>
                          <th>Created At</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(report.recovery_diagnostics || []).map((diag, idx) => (
                          <tr key={`diag-${diag.id || idx}`}>
                            <td>{diag.basket_id || '—'}</td>
                            <td>{diag.camera_id || '—'}</td>
                            <td>{diag.zone_id || '—'}</td>
                            <td>{diag.status}</td>
                            <td>{diag.reason || '—'}</td>
                            <td>{diag.created_at ? formatDateTime(diag.created_at) : '—'}</td>
                          </tr>
                        ))}
                        {!(report.recovery_diagnostics || []).length && (
                          <tr><td colSpan={6}>No process exceptions or recovery diagnostics recorded.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="bm-batch-report-section">
                  <h2>10. FINAL PRODUCTION SUMMARY</h2>
                  <div className="bm-batch-report-summary">
                    <div><span>Total Process Duration</span><strong>{fmtDuration(summary.total_process_duration_s)}</strong></div>
                    <div><span>Completed Baskets</span><strong>{summary.completed_baskets ?? 0}</strong></div>
                    <div><span>Active Baskets</span><strong>{summary.active_baskets ?? 0}</strong></div>
                    <div><span>Pending Slots</span><strong>{summary.pending_baskets ?? 0}</strong></div>
                    <div><span>Overdue Visits</span><strong>{summary.overdue_visits ?? 0}</strong></div>
                    <div><span>Identity / Hold Count</span><strong>{summary.identity_hold_count ?? 0}</strong></div>
                  </div>
                  {summary.alerts?.length > 0 && (
                    <div className="mt-3 text-xs text-red-700">
                      <strong>Alerts &amp; Anomalies:</strong>{' '}
                      {summary.alerts.map((a) => `${a.event_type} (${a.zone_id || '—'} @ ${formatDateTime(a.occurred_at)})`).join(' · ')}
                    </div>
                  )}
                </section>
              </>
            ) : (
              <>
                <section className="bm-batch-report-section">
                  <h2>BASKET OVERVIEW</h2>
                  <div className="bm-batch-report-info-grid">
                    <div><span>Basket ID</span><strong>{basket.basket_id || entityId}</strong></div>
                    <div><span>Linked Batch ID</span><strong>{basket.batch_id || 'Unassigned'}</strong></div>
                    <div><span>Current Production Status</span><strong>{basket.process_status || '—'}</strong></div>
                    <div><span>Current Camera</span><strong>{basket.current_camera || '—'}</strong></div>
                    <div><span>Current Zone</span><strong>{basket.current_zone || 'Not Entered'}</strong></div>
                    <div><span>First Seen</span><strong>{basket.first_seen_at ? formatDateTime(basket.first_seen_at) : '—'}</strong></div>
                    <div><span>Last Seen</span><strong>{basket.last_seen_at ? formatDateTime(basket.last_seen_at) : '—'}</strong></div>
                  </div>
                </section>

                <section className="bm-batch-report-section">
                  <h2>COMPLETE ZONE MOVEMENT HISTORY</h2>
                  <div className="bm-batch-report-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Visit</th>
                          <th>Zone</th>
                          <th>Camera</th>
                          <th>Entry Time</th>
                          <th>Exit Time</th>
                          <th>Duration</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {movements.map((visit, idx) => (
                          <tr key={`${visit.zone_id || visit.zone}-${visit.visit_no}-${idx}`}>
                            <td>{visitOrdinal(visit.visit_no)}</td>
                            <td>{visit.zone}</td>
                            <td>{visit.camera_id || '—'}</td>
                            <td>{visit.entry_at ? formatDateTime(visit.entry_at) : '—'}</td>
                            <td>{visit.exit_at ? formatDateTime(visit.exit_at) : 'In Progress'}</td>
                            <td>{fmtDuration(visit.duration_s)}</td>
                            <td>{visit.visit_status || (visit.exit_at ? 'Completed' : 'In Progress')}</td>
                          </tr>
                        ))}
                        {!movements.length && (
                          <tr><td colSpan={7}>No confirmed zone visits recorded.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="bm-batch-report-section">
                  <h2>BASKET PROCESS SUMMARY</h2>
                  <div className="bm-batch-report-summary">
                    <div><span>Total Confirmed Visits</span><strong>{summary.total_visits ?? movements.length}</strong></div>
                    <div><span>Total Duration</span><strong>{fmtDuration(summary.total_duration_s)}</strong></div>
                    <div><span>Completed Zones</span><strong>{summary.completed_zones?.length ? summary.completed_zones.join(', ') : 'None'}</strong></div>
                    <div><span>Current Zone</span><strong>{summary.current_zone || basket.current_zone || 'Not Entered'}</strong></div>
                    <div><span>Pending Stages</span><strong>{summary.pending_stages?.length ? summary.pending_stages.join(', ') : 'None'}</strong></div>
                    <div><span>Overdue Visits / Duration</span><strong>{summary.overdue_visits ?? 0} ({fmtDuration(summary.overdue_duration_s)})</strong></div>
                    <div><span>Re-entries</span><strong>{summary.reentry_count ?? 0}{summary.reentry_zones?.length ? ` (${summary.reentry_zones.join(', ')})` : ''}</strong></div>
                    <div><span>Tracking / Identity</span><strong>{summary.tracking_status || basket.tracking_status || '—'} · {summary.identity_review_status || 'CONFIRMED'}</strong></div>
                  </div>
                  {summary.alerts?.length > 0 && (
                    <div className="mt-3 text-xs text-red-700">
                      <strong>Alerts &amp; Anomalies:</strong>{' '}
                      {summary.alerts.map((a) => `${a.event_type} (${a.zone_id || '—'} @ ${formatDateTime(a.occurred_at)})`).join(' · ')}
                    </div>
                  )}
                </section>

                <section className="bm-batch-report-section" data-testid="basket-evidence-gallery">
                  <h2>BASKET ENTRY / EXIT IMAGE EVIDENCE</h2>
                  {evidenceLoading ? (
                    <p className="text-xs text-slate-500">Loading image evidence…</p>
                  ) : evidenceItems.length === 0 ? (
                    <p className="text-xs text-slate-500">No entry/exit image evidence recorded for this basket.</p>
                  ) : (
                    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                      {evidenceItems.map((ev) => (
                        <div key={ev.id} className="rounded border border-slate-200 bg-slate-50 p-2 text-xs">
                          <div className="mb-1.5 flex items-center justify-between font-semibold text-slate-800">
                            <span>{ev.event_type} · {ev.zone_id} · v{ev.visit_number ?? ev.visit_no ?? 1}</span>
                            <span className="font-mono text-[11px] text-slate-500">{ev.camera_id}</span>
                          </div>
                          {ev.image_url ? (
                            <img
                              src={ev.image_url}
                              alt={`${ev.basket_id} ${ev.event_type} ${ev.zone_id}`}
                              className="mb-1.5 h-36 w-full rounded border border-slate-200 object-cover bg-slate-900"
                            />
                          ) : (
                            <div className="mb-1.5 flex h-36 w-full items-center justify-center rounded border border-dashed border-slate-300 bg-slate-100 text-slate-500">
                              {ev.capture_status || 'Image unavailable'}
                            </div>
                          )}
                          <div className="flex justify-between text-[11px] text-slate-600">
                            <span>{ev.captured_at || '—'}</span>
                            <span>{(ev.original_width || ev.width) ? `${ev.original_width || ev.width}×${ev.original_height || ev.height} · ` : ''}{ev.capture_status}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              </>
            )}

            <section className="bm-batch-report-section" data-testid="advanced-details-section">
              <h2>ADVANCED DETAILS (OPTIONAL)</h2>
              <label className="flex items-center gap-2 text-sm font-medium text-slate-700">
                <input
                  type="checkbox"
                  checked={includeAdvanced}
                  onChange={e => onToggleAdvanced(e.target.checked)}
                />
                Include Advanced Details in Download
              </label>
              {includeAdvanced && report.advanced && (
                <pre className="mt-3 max-h-64 overflow-auto rounded border border-slate-200 bg-slate-50 p-3 text-xs">
                  {JSON.stringify(report.advanced, null, 2)}
                </pre>
              )}
            </section>
          </article>
        )}
      </div>
    </section>
  )
}

export default function GlobalLiveReportModal({ mode, entityId, onClose }) {
  const [report, setReport] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [includeAdvanced, setIncludeAdvanced] = useState(false)
  const [downloading, setDownloading] = useState('')

  useEffect(() => {
    setIncludeAdvanced(false)
  }, [mode, entityId])

  useEffect(() => {
    if (!entityId) return undefined
    let active = true
    const controller = new AbortController()
    setLoading(true)
    setError('')
    const endpoint = mode === 'batch'
      ? `/api/global-live/runtime/batches/${encodeURIComponent(entityId)}/report?include_advanced=${includeAdvanced}`
      : `/api/global-live/runtime/baskets/${encodeURIComponent(entityId)}/report?include_advanced=${includeAdvanced}`
    api(endpoint, { signal: controller.signal })
      .then(data => {
        if (active) setReport(data)
      })
      .catch(err => {
        if (active && err?.name !== 'AbortError') {
          setError(err?.message || `Unable to load ${mode} production report.`)
          setReport(null)
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
      controller.abort()
    }
  }, [mode, entityId, includeAdvanced])

  async function handleDownload(format) {
    if (!entityId) return
    setDownloading(format)
    try {
      const base = mode === 'batch'
        ? `/api/global-live/runtime/batches/${encodeURIComponent(entityId)}/report.${format}`
        : `/api/global-live/runtime/baskets/${encodeURIComponent(entityId)}/report.${format}`
      const url = format === 'csv' ? base : `${base}?include_advanced=${includeAdvanced}`
      const response = await fetch(url, { credentials: 'include' })
      if (!response.ok) throw new Error(`Download failed (${response.status})`)
      const blob = await response.blob()
      const objectUrl = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = objectUrl
      link.download = `RCPL_${mode === 'batch' ? 'Batch' : 'Basket'}_Report_${entityId}.${format}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(objectUrl)
    } catch (err) {
      setError(err?.message || 'Download failed')
    } finally {
      setDownloading('')
    }
  }

  if (!entityId || typeof document === 'undefined') return null

  return createPortal(
    <div className="bm-batch-report-overlay" role="dialog" aria-modal="true" aria-label={`${mode} production report`}>
      <GlobalLiveReportContent
        mode={mode}
        entityId={entityId}
        report={report}
        loading={loading}
        error={error}
        includeAdvanced={includeAdvanced}
        onToggleAdvanced={setIncludeAdvanced}
        downloading={downloading}
        onDownload={handleDownload}
        onPrint={() => window.print()}
        onClose={onClose}
      />
    </div>,
    document.body,
  )
}
