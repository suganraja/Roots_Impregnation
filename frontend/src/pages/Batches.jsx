import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { api, fmtDur, usePoll, ZONE_NAMES } from '../api.jsx'
import { formatDateTime, formatIST } from '../time.js'
import { Banner, StatusBadge } from '../components/ui.jsx'
import ReportTable from '../components/ReportTable.jsx'
import { PageHeader } from '../components/common.jsx'
import './Batches.css'

export default function Batches() {
  const [f, setF] = useState({ q: '', status: '', zone: '', date_from: '', date_to: '' })
  const [globalBatches, globalBatchesError] = usePoll(
    signal => api('/api/global-live/runtime/batches', { signal }),
    5000,
    [],
    'batches:global-live',
  )
  const [open, setOpen] = useState(null)
  const [reportBatchId, setReportBatchId] = useState(null)
  const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString()
  const [rep, err] = usePoll(
    signal => api(`/api/report?${qs}`, { signal }),
    2000,
    [qs],
    `batches:report:${qs}`,
  )
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const batches = rep?.batches || []
  const rows = rep?.rows || []
  const basketCount = new Set(rows.map((r) => r.basket_id).filter(Boolean)).size
  const zoneCount = new Set(rows.map((r) => r.zone_id).filter(Boolean)).size
  return (
    <div className="batch-management-page">
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / PRODUCTION" title="Production Batches">
        <a className="btn btn-primary" href={`/api/export/excel?${new URLSearchParams(Object.entries({ date_from: f.date_from, date_to: f.date_to, status: f.status }).filter(([, v]) => v))}`}>Download Excel</a>
      </PageHeader>
      <section className="bm-overview">
        <div className="bm-overview-heading">
          <div>
            <span className="bm-eyebrow">PRODUCTION OVERVIEW</span>
            <h2>Batch activity summary</h2>
          </div>
          <span className="bm-live-indicator">
            <span className="bm-live-dot" />
            Live updates · 2 sec
          </span>
        </div>
        <div className="bm-stat-grid">
          <article className="bm-stat-card bm-stat-orange">
            <span className="bm-stat-label">Total batches</span>
            <strong className="bm-stat-value">{rep ? batches.length : '—'}</strong>
            <span className="bm-stat-note">Production batch records</span>
          </article>
          <article className="bm-stat-card">
            <span className="bm-stat-label">Unique baskets</span>
            <strong className="bm-stat-value">{rep ? basketCount : '—'}</strong>
            <span className="bm-stat-note">Distinct basket IDs</span>
          </article>
          <article className="bm-stat-card bm-stat-green">
            <span className="bm-stat-label">Tank zones recorded</span>
            <strong className="bm-stat-value">{rep ? zoneCount : '—'}</strong>
            <span className="bm-stat-note">Zones in report records</span>
          </article>
          <article className="bm-stat-card">
            <span className="bm-stat-label">Visit records</span>
            <strong className="bm-stat-value">{rep ? rows.length : '—'}</strong>
            <span className="bm-stat-note">Basket and tank visits</span>
          </article>
        </div>
      </section>
      {globalBatchesError && <Banner kind="error">Global LIVE batch API: {globalBatchesError}</Banner>}
      <section className="bm-overview">
        <div className="bm-overview-heading">
          <div>
            <span className="bm-eyebrow">GLOBAL LIVE</span>
            <h2>Two-basket batch tracking</h2>
          </div>
        </div>
        <div className="overflow-x-auto px-3 pb-3">
          <table className="bm-batch-table">
            <thead><tr><th>Batch ID</th><th>Status</th><th>Confirmed baskets</th><th>Slot 1</th><th>Slot 2</th></tr></thead>
            <tbody>
              {(Array.isArray(globalBatches) ? globalBatches : []).map(batch => {
                const slot1 = batch.baskets?.find(item => item.slot === 1)
                const slot2 = batch.baskets?.find(item => item.slot === 2)
                return (
                  <tr key={batch.batch_id}>
                    <td className="font-mono text-xs">{batch.batch_id}</td>
                    <td><StatusBadge status={batch.status} /></td>
                    <td>{batch.basket_count} / 2</td>
                    <td>{slot1?.basket_id || 'Waiting for basket'}</td>
                    <td>{slot2?.basket_id || 'Waiting for basket'}</td>
                  </tr>
                )
              })}
              {(!Array.isArray(globalBatches) || globalBatches.length === 0) && (
                <tr><td colSpan="5" className="py-5 text-center text-sm text-slate-400">No persisted Global LIVE batches.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
      <div className="bm-filter-panel bm-filter-grid">
        <div><label className="label">Batch / Basket ID</label><input className="input w-full" value={f.q} onChange={set('q')} placeholder="BATCH-… or RCPL-…" /></div>
        <div><label className="label">Status</label><select className="input w-full" value={f.status} onChange={set('status')}><option value="">All</option><option value="ACTIVE_ANY">Active (unfinished)</option><option>COMPLETED</option><option>INCOMPLETE</option></select></div>
        <div><label className="label">Current zone</label><select className="input w-full" value={f.zone} onChange={set('zone')}><option value="">All</option>{Object.entries(ZONE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
        <div><label className="label">From</label><input type="date" className="input w-full" value={f.date_from} onChange={set('date_from')} /></div>
        <div><label className="label">To</label><input type="date" className="input w-full" value={f.date_to} onChange={set('date_to')} /></div>
      </div>
      {err && <Banner kind="error">{err}</Banner>}
      {rep?.batches?.length > 0 && (
        <div className="bm-table-shell">
          <div className="px-3 py-2 border-b font-semibold">Batches <span className="text-xs font-normal text-slate-500">— one Batch ID = the baskets that go through VIP, Drain 1, Drain 2 and Cold Water together</span></div>
          <table className="bm-batch-table"><thead><tr><th>Batch ID</th><th>Baskets</th><th>Start</th><th>End</th><th>Total Duration</th><th>Status</th></tr></thead>
            <tbody>{rep.batches.map((g) => (
              <tr key={g.batch_id}>
                <td>
                  <button
                    type="button"
                    className="bm-batch-id-button"
                    onClick={() => setReportBatchId(g.batch_id)}
                    title="Open individual batch production report"
                  >
                    {g.batch_id}
                  </button>
                </td>
                <td className="font-mono text-xs">{g.baskets}</td>
                <td className="font-mono text-xs">{g.start_at ? formatDateTime(g.start_at) : '—'}</td><td className="font-mono text-xs">{g.end_at ? formatDateTime(g.end_at) : '—'}</td>
                <td className="font-mono">{fmtDur(g.total_s)}</td><td><StatusBadge status={g.status} /></td></tr>
            ))}</tbody></table>
        </div>
      )}
      <div className="bm-report-table bm-report-card">
      <ReportTable rows={rep?.rows || []} onRowClick={(r) => setOpen(r.basket_id)} onBatchIdClick={(r) => r.batch_id && setReportBatchId(r.batch_id)}
        empty="No records match. Records are stored permanently and survive page refreshes." />
      </div>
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

function Detail({ id, onClose }) {
  const [b] = usePoll(
    signal => api(`/api/baskets/${id}`, { signal }),
    2000,
    [id],
    `batches:basket:${id}`,
  )

  useEffect(() => {
    const oldBody = document.body.style.overflow
    const oldHtml = document.documentElement.style.overflow
    document.body.style.overflow = "hidden"
    document.documentElement.style.overflow = "hidden"
    return () => {
      document.body.style.overflow = oldBody
      document.documentElement.style.overflow = oldHtml
    }
  }, [])
  return createPortal(
    <div className="bm-detail-backdrop" onClick={onClose}>
      <div className="bm-detail-panel" onClick={(e) => e.stopPropagation()}>
        <div className="bm-detail-header"><h2 className="bm-detail-title">{id}</h2><button className="bm-close-button" onClick={onClose}>Close</button></div>
        {!b ? 'Loading…' : (<>
          <div className="flex gap-2 items-center"><StatusBadge status={b.status} /><span className="text-sm text-slate-500">Batch <b className="font-mono">{b.batch_id || '—'}</b> · basket {b.basket_no} · {b.source_ref} · {b.camera_id} · {b.tracking} · conf {b.confidence?.toFixed(2)}</span></div>
          <div className="bm-detail-meta">
            <div><span className="label">Process start</span>{b.process_start_at || "?"}</div>
            <div><span className="label">Process end</span>{b.process_end_at || "?"}</div>
            <div><span className="label">First detected</span>{b.first_detected_at || "?"}</div>
            <div><span className="label">Total duration</span><b className="font-mono">{fmtDur(b.total_duration_s)}</b></div>
            <div><span className="label">Last Processed Tank</span><b>{b.last_processed_zone_name || b.last_processed_zone || "?"}</b></div>
            <div><span className="label">Entered configured process zone</span><b>{b.reached_final_tank ? "Yes" : "No"}</b></div>
          </div>
          <table className="bm-journey-table"><thead><tr><th>Zone name</th><th>Entry time</th><th>Exit time</th><th>Actual time</th></tr></thead><tbody>
            {b.visits.map((v) => <tr key={`${v.zone_id}-${v.visit_no}`}><td>{v.zone_name}{v.visit_no > 1 && ` (visit ${v.visit_no})`}</td><td>{v.entry_at ? formatIST(v.entry_at) : '—'}</td><td>{v.exit_at ? formatIST(v.exit_at) : 'In progress'}</td><td className="font-mono">{fmtDur(v.actual_s)}</td></tr>)}
          </tbody></table>
          <div><div className="font-semibold mb-1">Event history</div>
            <ul className="border rounded-md divide-y text-sm">{b.events.map((e) => <li key={e.id} className="px-3 py-1.5"><span className="font-mono text-xs text-slate-500">{e.at}</span> <b>{e.type}</b>{e.zone_id && ` · ${ZONE_NAMES[e.zone_id] || e.zone_id}`} <span className="text-slate-500">— {e.detail}</span></li>)}</ul></div>
        </>)}
      </div>
    </div>,
    document.body
  )
}


function BatchReportViewer({ batchId, onClose }) {
  const [report, setReport] = useState(null)
  const [error, setError] = useState("")
  const [loading, setLoading] = useState(true)
  const [downloading, setDownloading] = useState("")

  useEffect(() => {
    const oldBody = document.body.style.overflow
    const oldHtml = document.documentElement.style.overflow
    document.body.style.overflow = "hidden"
    document.documentElement.style.overflow = "hidden"
    return () => {
      document.body.style.overflow = oldBody
      document.documentElement.style.overflow = oldHtml
    }
  }, [])

  useEffect(() => {
    let active = true
    setLoading(true)
    setError("")
    setReport(null)

    api(`/api/batch-reports/${encodeURIComponent(batchId)}`)
      .then((data) => {
        if (active) setReport(data)
      })
      .catch((err) => {
        if (active) setError(err.message || "Unable to load batch report")
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => { active = false }
  }, [batchId])

  async function download(format) {
    const extension = format === "xlsx" ? "xlsx" : format
    setDownloading(format)
    setError("")
    try {
      const response = await api(
        `/api/batch-reports/${encodeURIComponent(batchId)}/${format}`
      )
      if (!response.ok) throw new Error(`Download failed (${response.status})`)
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const link = document.createElement("a")
      link.href = url
      link.download = `RCPL_Batch_Report_${batchId}.${extension}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    } catch (err) {
      setError(err.message || "Download failed")
    } finally {
      setDownloading("")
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
              <p>COIMBATORE ? IMPREGNATION PROCESS MONITORING</p>
            </div>
          </div>
          <div className="bm-batch-report-header-actions">
            <button type="button" onClick={() => download("pdf")} disabled={!!downloading}>
              {downloading === "pdf" ? "Preparing..." : "Export PDF"}
            </button>
            <button type="button" onClick={() => download("xlsx")} disabled={!!downloading}>
              {downloading === "xlsx" ? "Preparing..." : "Export Excel"}
            </button>
            <button type="button" onClick={() => download("csv")} disabled={!!downloading}>
              {downloading === "csv" ? "Preparing..." : "Export CSV"}
            </button>
            <button type="button" className="bm-batch-report-close" onClick={onClose}>
              Close
            </button>
          </div>
        </header>

        <div className="bm-batch-report-scroll">
          {loading && <p className="bm-batch-report-message">Loading batch report...</p>}
          {error && <p className="bm-batch-report-error">{error}</p>}

          {report && (
            <article className="bm-batch-report-paper">
              <div className="bm-batch-report-title">
                <p>PRODUCTION QUALITY & PROCESS RECORD</p>
                <h1>BATCH PRODUCTION REPORT</h1>
                <strong>{report.batch_id}</strong>
              </div>

              <section className="bm-batch-report-section">
                <h2>REPORT INFORMATION</h2>
                <div className="bm-batch-report-info-grid">
                  <div><span>Batch ID</span><strong>{report.batch_id}</strong></div>
                  <div><span>Report ID</span><strong>{report.report_id || "?"}</strong></div>
                  <div><span>Generated At</span><strong>{report.generated_at ? formatDateTime(report.generated_at) : "—"}</strong></div>
                  <div><span>Report Type</span><strong>{report.report_type || "?"}</strong></div>
                  <div><span>Production Status</span><strong>{report.production_status || "?"}</strong></div>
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
                <h2>BASKET & TANK DETAILS</h2>
                {baskets.map((basket) => (
                  <div className="bm-batch-report-basket" key={basket.basket_id}>
                    <div className="bm-batch-report-basket-heading">
                      <strong>{basket.basket_id || "?"}</strong>
                      <span>{basket.status || "?"}</span>
                    </div>
                    <div className="bm-batch-report-info-grid">
                      <div><span>Basket No.</span><strong>{basket.basket_no ?? "?"}</strong></div>
                      <div><span>Process Start</span><strong>{basket.start_at ? formatDateTime(basket.start_at) : "—"}</strong></div>
                      <div><span>Process End</span><strong>{basket.end_at ? formatDateTime(basket.end_at) : "In progress"}</strong></div>
                      <div><span>Last Processed Tank</span><strong>{basket.last_processed_tank || basket.last_processed_zone_name || "?"}</strong></div>
                      <div><span>Entered configured process zone</span><strong>{basket.reached_final_tank ? "Yes" : "No"}</strong></div>
                    </div>
                    <div className="bm-batch-report-table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Tank ID</th>
                            <th>Tank Name</th>
                            <th>Visit</th>
                            <th>Entry Time</th>
                            <th>Exit Time</th>
                            <th>Duration</th>
                            <th>Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(basket.visits || []).length ? basket.visits.map((visit, index) => (
                            <tr key={`${basket.basket_id}-${visit.zone_id}-${visit.visit_no}-${index}`}>
                              <td>{visit.zone_id || "?"}</td>
                              <td>{visit.zone_name || "?"}</td>
                              <td>{visit.visit_no ?? "?"}</td>
                              <td>{visit.entry_at ? formatIST(visit.entry_at) : "—"}</td>
                              <td>{visit.exit_at ? formatIST(visit.exit_at) : "In progress"}</td>
                              <td>{visit.actual_s == null ? "?" : `${visit.actual_s} sec`}</td>
                              <td>{visit.running ? "In Progress" : visit.exit_at ? "Completed" : "Recorded"}</td>
                            </tr>
                          )) : (
                            <tr><td colSpan="7">No tank visits recorded for this basket.</td></tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))}
              </section>

              <section className="bm-batch-report-section">
                <h2>PROCESS JOURNEY</h2>
                {baskets.map((basket) => (
                  <div className="bm-batch-report-journey" key={`journey-${basket.basket_id}`}>
                    <strong>{basket.basket_id || "?"}</strong>
                    <p>
                      {(basket.visits || []).length
                        ? basket.visits.map((visit) => visit.zone_id || visit.zone_name).join("  ?  ")
                        : "No tank journey recorded"}
                    </p>
                    <span>
                      Last tank: {basket.last_processed_tank || basket.last_processed_zone_name || "?"}
                      {" ? "}Entered process zone: {basket.reached_final_tank ? "Yes" : "No"}
                    </span>
                  </div>
                ))}
              </section>

              <section className="bm-batch-report-section">
                <h2>EVENT HISTORY</h2>
                {baskets.map((basket) => (
                  <div className="bm-batch-report-events" key={`events-${basket.basket_id}`}>
                    <strong>{basket.basket_id || "?"}</strong>
                    {(basket.events || []).length ? (
                      <ul>
                        {basket.events.map((event, index) => (
                          <li key={`${basket.basket_id}-event-${event.id ?? index}`}>
                            <span>{event.at || event.occurred_at ? formatIST(event.at || event.occurred_at) : "—"}</span>
                            <b>{event.type || event.event_type || "Event"}</b>
                            <span>{event.zone_id || ""}</span>
                            <span>{event.detail || ""}</span>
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
    document.body
  )
}

