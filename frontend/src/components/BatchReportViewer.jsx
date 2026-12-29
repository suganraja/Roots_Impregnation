import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { api, fmtDur } from '../api.jsx'
import { formatDateTime, formatIST } from '../time.js'

function formatLimitDiff(visit) {
  if (visit.limit_s == null) return 'Not Configured'
  const diffS = visit.diff_s != null
    ? Number(visit.diff_s)
    : Math.abs(Number(visit.actual_s || 0) - Number(visit.limit_s || 0))
  if (diffS < 0.5 || visit.visit_status === 'COMPLETED_ON_TIME' || visit.visit_status === 'LIMIT_REACHED') {
    return '00:00'
  }
  if (visit.running) {
    return visit.diff_kind === 'overdue' ? `${fmtDur(diffS)} overdue` : `${fmtDur(diffS)} remaining`
  }
  return visit.diff_kind === 'early' ? `${fmtDur(diffS)} early` : `${fmtDur(diffS)} late`
}

function visitDisplayStatus(visit) {
  if (visit.running) {
    return visit.visit_status === 'OVERDUE' ? 'Delayed (In Tank)' : 'In Tank'
  }
  if (visit.visit_status === 'COMPLETED_LATE' || visit.visit_status === 'OVERDUE') {
    return 'Delayed'
  }
  if (visit.visit_status === 'COMPLETED_ON_TIME' || visit.visit_status === 'EARLY_EXIT' || visit.exit_at) {
    return 'Normal'
  }
  return 'Recorded'
}

export default function BatchReportViewer({ batchId, onClose }) {
  const [report, setReport] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [downloading, setDownloading] = useState('')

  useEffect(() => {
    const oldBody = document.body.style.overflow
    const oldHtml = document.documentElement.style.overflow
    document.body.style.overflow = 'hidden'
    document.documentElement.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = oldBody
      document.documentElement.style.overflow = oldHtml
    }
  }, [])

  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let active = true
    setLoading(true)
    setError('')
    setReport(null)

    api(`/api/batch-reports/${encodeURIComponent(batchId)}`)
      .then((data) => {
        if (active) setReport(data)
      })
      .catch((err) => {
        if (active) setError(err.message || 'Unable to load batch report')
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => { active = false }
  }, [batchId, reloadKey])

  async function download(format) {
    const extension = format === 'xlsx' ? 'xlsx' : format
    setDownloading(format)
    setError('')
    try {
      const response = await api(
        `/api/batch-reports/${encodeURIComponent(batchId)}/${format}`,
      )
      if (!response.ok) throw new Error(`Download failed (${response.status})`)
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `RCPL_Batch_Report_${batchId}.${extension}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    } catch (err) {
      setError(err.message || 'Download failed')
    } finally {
      setDownloading('')
    }
  }

  const summary = report?.summary || {}
  const baskets = report?.baskets || []

  return createPortal(
    <div className="bm-batch-report-overlay" role="dialog" aria-modal="true" aria-label="Individual batch report">
      <section className="bm-batch-report-window">
        <header className="bm-batch-report-header">
          <div className="bm-batch-report-brand">
            <img
              src="/roots-company-logo-removebg-preview.png"
              alt="Roots company logo"
            />
            <div>
              <h2>ROOTS CAST PRIVATE LIMITED</h2>
              <p>COIMBATORE · IMPREGNATION PROCESS MONITORING</p>
            </div>
          </div>
          <div className="bm-batch-report-header-actions">
            <button type="button" onClick={() => download('pdf')} disabled={!!downloading}>
              {downloading === 'pdf' ? 'Preparing...' : 'Export PDF'}
            </button>
            <button type="button" onClick={() => download('xlsx')} disabled={!!downloading}>
              {downloading === 'xlsx' ? 'Preparing...' : 'Export Excel'}
            </button>
            <button type="button" onClick={() => download('csv')} disabled={!!downloading}>
              {downloading === 'csv' ? 'Preparing...' : 'Export CSV'}
            </button>
            <button type="button" className="bm-batch-report-close" onClick={onClose}>
              Close
            </button>
          </div>
        </header>

        <div className="bm-batch-report-scroll">
          {loading && <p className="bm-batch-report-message">Loading batch report...</p>}
          {error && (
            <div role="alert" className="bm-batch-report-error flex flex-wrap items-center justify-between gap-2">
              <span>{error}</span>
              <button
                type="button"
                onClick={() => setReloadKey((k) => k + 1)}
                className="rounded border border-rose-300 px-2.5 py-1 text-xs font-bold"
              >
                Retry
              </button>
            </div>
          )}

          {report && (
            <article className="bm-batch-report-paper">
              <div className="bm-batch-report-title">
                <p>PRODUCTION QUALITY &amp; PROCESS RECORD</p>
                <h1>BATCH PRODUCTION REPORT</h1>
                <strong>{report.batch_id}</strong>
              </div>

              <section className="bm-batch-report-section">
                <h2>REPORT INFORMATION</h2>
                <div className="bm-batch-report-info-grid">
                  <div><span>Batch ID</span><strong>{report.batch_id}</strong></div>
                  <div><span>Report ID</span><strong>{report.report_id || '—'}</strong></div>
                  <div><span>Production Date</span><strong>{report.batch_start_at ? formatDateTime(report.batch_start_at).slice(0, 10) : (report.generated_at ? formatDateTime(report.generated_at).slice(0, 10) : '—')}</strong></div>
                  <div><span>Batch Start Time</span><strong>{report.batch_start_at ? formatDateTime(report.batch_start_at) : '—'}</strong></div>
                  <div><span>Batch Completion Time</span><strong>{report.batch_end_at ? formatDateTime(report.batch_end_at) : 'In Progress'}</strong></div>
                  <div><span>Production Status</span><strong>{report.production_status || '—'}</strong></div>
                </div>
              </section>

              <section className="bm-batch-report-section">
                <h2>PRODUCTION SUMMARY</h2>
                <div className="bm-batch-report-summary">
                  <div><span>Total Baskets</span><strong>{summary.total_baskets ?? 0}</strong></div>
                  <div><span>Completed</span><strong>{summary.completed_baskets ?? 0}</strong></div>
                  <div><span>In Progress</span><strong>{summary.in_progress_baskets ?? 0}</strong></div>
                  <div><span>Total Tank Visits</span><strong>{summary.total_tank_visits ?? 0}</strong></div>
                </div>
              </section>

              <section className="bm-batch-report-section">
                <h2>TANK-WISE BASKET MOVEMENTS</h2>
                {baskets.length === 0 ? (
                  <p className="bm-batch-report-message">No baskets recorded for this batch.</p>
                ) : baskets.map((basket) => (
                  <div key={basket.basket_id} className="mb-4">
                    <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-slate-700">
                      <span>Basket: <strong className="text-[#FC5C02]">{basket.basket_id}</strong></span>
                      <span>Status: {basket.status}</span>
                    </div>
                    <div className="overflow-x-auto">
                      <table>
                        <thead>
                          <tr>
                            <th>Tank / Zone</th>
                            <th>Visit</th>
                            <th>Entry Date &amp; Time</th>
                            <th>Exit Date &amp; Time</th>
                            <th>Actual Duration</th>
                            <th>Configured Limit</th>
                            <th>Time Difference</th>
                            <th>Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(basket.visits || []).length ? basket.visits.map((visit, index) => (
                            <tr key={`${basket.basket_id}-${visit.zone_id}-${visit.visit_no}-${index}`}>
                              <td>{visit.zone_id} – {visit.zone_name || visit.zone_id}</td>
                              <td>{visit.visit_no ?? 1}</td>
                              <td>{visit.entry_at ? formatIST(visit.entry_at) : '—'}</td>
                              <td>{visit.exit_at ? formatIST(visit.exit_at) : 'In Tank'}</td>
                              <td>{visit.actual_s == null ? '—' : fmtDur(visit.actual_s)}</td>
                              <td>{visit.limit_s != null ? fmtDur(visit.limit_s) : 'Not Configured'}</td>
                              <td>{formatLimitDiff(visit)}</td>
                              <td>{visitDisplayStatus(visit)}</td>
                            </tr>
                          )) : (
                            <tr><td colSpan="8">No tank visits recorded for this basket.</td></tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))}
              </section>

              <section className="bm-batch-report-section">
                <h2>EVENT HISTORY</h2>
                {baskets.map((basket) => (
                  <div className="bm-batch-report-events" key={`events-${basket.basket_id}`}>
                    <strong>{basket.basket_id || '—'}</strong>
                    {(basket.events || []).length ? (
                      <ul>
                        {basket.events.map((event, index) => (
                          <li key={`${basket.basket_id}-event-${event.id ?? index}`}>
                            <span>{event.at || event.occurred_at ? formatIST(event.at || event.occurred_at) : '—'}</span>
                            <b>{event.type || event.event_type || 'Event'}</b>
                            <span>{event.zone_id || ''}</span>
                            <span>{event.detail || ''}</span>
                          </li>
                        ))}
                      </ul>
                    ) : <p>No event history recorded.</p>}
                  </div>
                ))}
              </section>
            </article>
          )}
        </div>
      </section>
    </div>,
    document.body,
  )
}
