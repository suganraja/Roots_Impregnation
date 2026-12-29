import { useEffect, useMemo, useState } from 'react'
import { api, fmtDur } from '../api.jsx'
import { ZONE_DEFINITIONS } from '../assets/zones/index.js'
import { getISTDateInputValue } from '../time.js'
import { Banner } from '../components/ui.jsx'
import { Empty, Loading, fmtSec, qs, PageHeader } from '../components/common.jsx'
import BatchReportViewer from '../components/BatchReportViewer.jsx'
import {
  Activity, AlertTriangle, CalendarDays, CheckCircle2,
  Clock3, Download, FileSpreadsheet, FileText, Filter,
  Layers3, Printer, TrendingUp
} from 'lucide-react'

const REPORT_TABS = [
  { id: 'summary', label: 'Production Summary' },
  { id: 'batches', label: 'Batch-wise Report' },
  { id: 'duration', label: 'Tank Duration & Movement' },
  { id: 'delayed', label: 'Delayed Baskets' },
  { id: 'zones', label: 'Zone & Shift Analytics' },
]

function SummaryCard({ label, value, note, icon: Icon, tone = 'teal' }) {
  const styles = {
    teal: 'bg-teal-50 text-teal-700',
    blue: 'bg-blue-50 text-blue-700',
    green: 'bg-emerald-50 text-emerald-700',
    amber: 'bg-amber-50 text-amber-700',
    navy: 'bg-slate-100 text-slate-700',
    cyan: 'bg-cyan-50 text-cyan-700',
  }
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">{label}</p>
          <p className="mt-2 text-2xl font-bold tracking-tight text-slate-900">{value ?? 0}</p>
          {note && <p className="mt-1 text-xs text-slate-500">{note}</p>}
        </div>
        <span className={`rounded-xl p-2.5 ${styles[tone]}`}><Icon size={20} /></span>
      </div>
    </div>
  )
}

function SectionTitle({ icon: Icon, title, subtitle }) {
  return (
    <div className="flex items-center gap-3">
      <span className="rounded-xl bg-teal-50 p-2.5 text-teal-700"><Icon size={19} /></span>
      <div>
        <h2 className="font-bold text-slate-900">{title}</h2>
        {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
      </div>
    </div>
  )
}

function formatDiff(row) {
  if (row.status === 'NOT_CONFIGURED' || row.limit_s == null) return 'Not Configured'
  const diffS = row.diff_s != null ? Number(row.diff_s) : Math.abs(Number(row.actual_s || 0) - Number(row.limit_s || 0))
  if (diffS < 0.5 || row.status === 'COMPLETED_ON_TIME' || row.status === 'LIMIT_REACHED') return '00:00'
  if (row.is_active) return row.diff_kind === 'overdue' ? `${fmtDur(diffS)} overdue` : `${fmtDur(diffS)} remaining`
  return row.diff_kind === 'early' ? `${fmtDur(diffS)} early` : `${fmtDur(diffS)} late`
}

export default function Reports() {
  const today = getISTDateInputValue()
  const fromDate = getISTDateInputValue(new Date(Date.now() - 6 * 864e5))
  const [tab, setTab] = useState('summary')
  const [f, setF] = useState({ date_from: fromDate, date_to: today, granularity: 'day', shift_id: '', zone: '', status: '', q: '' })
  const [page, setPage] = useState(1)
  const [shifts, setShifts] = useState([])
  const [data, setData] = useState(null)
  const [durationData, setDurationData] = useState(null)
  const [loadedFilters, setLoadedFilters] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)
  const [reportBatchId, setReportBatchId] = useState(null)

  useEffect(() => { api('/api/shifts').then(setShifts).catch(() => setShifts([])) }, [])

  const summaryQs = useMemo(
    () => qs({ date_from: f.date_from, date_to: f.date_to, granularity: f.granularity, shift_id: f.shift_id }),
    [f.date_from, f.date_to, f.granularity, f.shift_id],
  )

  const durationQs = useMemo(() => {
    const effectiveStatus = tab === 'delayed' ? (f.status || 'OVERDUE') : f.status
    return qs({
      date_from: f.date_from,
      date_to: f.date_to,
      zone: f.zone,
      status: effectiveStatus,
      q: f.q.trim(),
      sort_by: 'entry_time',
      sort_dir: 'desc',
      page,
      page_size: 15,
    })
  }, [tab, f.date_from, f.date_to, f.zone, f.status, f.q, page])

  const excelExportHref = useMemo(() => {
    const effectiveStatus = tab === 'delayed' ? (f.status || 'OVERDUE') : f.status
    return `/api/master-dashboard/tank-duration-monitoring/export?${qs({
      date_from: f.date_from,
      date_to: f.date_to,
      zone: f.zone,
      status: effectiveStatus,
      q: f.q.trim(),
      sort_by: 'entry_time',
      sort_dir: 'desc',
    })}`
  }, [tab, f.date_from, f.date_to, f.zone, f.status, f.q])

  const [reloadNonce, setReloadNonce] = useState(0)

  useEffect(() => {
    let alive = true
    setLoading(true)
    Promise.allSettled([
      api(`/api/reports/summary?${summaryQs}`),
      api(`/api/master-dashboard/tank-duration-monitoring?${durationQs}`),
    ])
      .then(([summaryResult, durResult]) => {
        if (!alive) return
        const errors = []
        if (summaryResult.status === 'fulfilled') {
          setData(summaryResult.value)
        } else {
          errors.push(`Summary: ${summaryResult.reason?.message || 'failed'}`)
        }
        if (durResult.status === 'fulfilled') {
          setDurationData(durResult.value)
        } else {
          errors.push(`Duration: ${durResult.reason?.message || 'failed'}`)
        }
        setLoadedFilters({ ...f })
        setError(errors.length ? errors.join(' | ') : null)
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => { alive = false }
  }, [summaryQs, durationQs, reloadNonce])

  const set = (k) => (e) => {
    setF((old) => ({ ...old, [k]: e.target.value }))
    setPage(1)
  }

  const displayedFilters = loadedFilters || f
  const series = data?.series || []
  const max = Math.max(1, ...series.map((r) => Number(r.baskets || 0)))
  const t = data?.totals
  const visitItems = durationData?.items || []
  const totalVisitRows = durationData?.total ?? 0
  const totalVisitPages = durationData?.pages ?? 1

  const batchRows = useMemo(() => {
    const grouped = new Map()
    for (const item of visitItems) {
      const bid = item.batch_id && item.batch_id !== '—' ? item.batch_id : 'Unassigned'
      const cur = grouped.get(bid) || { batch_id: bid, baskets: new Set(), visits: 0, first_entry: item.entry_at, delayed: 0 }
      if (item.basket_id) cur.baskets.add(item.basket_id)
      cur.visits += 1
      if (item.status === 'OVERDUE' || item.status === 'COMPLETED_LATE') cur.delayed += 1
      grouped.set(bid, cur)
    }
    return Array.from(grouped.values())
  }, [visitItems])

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / ANALYTICS"
        title="Reports & Analytics"
        subtitle="Production performance, tank dwell time, shift output and anomaly insights from stored records."
      >
        <div className="flex flex-wrap gap-2 print:hidden">
          <a className="inline-flex items-center gap-2 rounded-lg bg-[#FC5C02] px-3 py-2 text-sm font-semibold text-white hover:bg-[#e05202]" href={excelExportHref}><Download size={16} /> Download Excel</a>
          <a className="inline-flex items-center gap-2 rounded-lg border border-white/20 bg-white/10 px-3 py-2 text-sm font-semibold text-white hover:bg-white/15" href={`/api/reports/export.csv?${qs({ date_from: f.date_from, date_to: f.date_to, shift_id: f.shift_id })}`}><FileSpreadsheet size={16} /> Export CSV</a>
          <a className="inline-flex items-center gap-2 rounded-lg border border-white/20 bg-white/10 px-3 py-2 text-sm font-semibold text-white hover:bg-white/15" href={`/api/reports/export.pdf?${qs({ date_from: f.date_from, date_to: f.date_to, granularity: f.granularity, shift_id: f.shift_id })}`}><FileText size={16} /> Export PDF</a>
          <button type="button" className="inline-flex items-center gap-2 rounded-lg border border-white/20 bg-white/10 px-3 py-2 text-sm font-semibold text-white hover:bg-white/15" onClick={() => window.print()}><Printer size={16} /> Print</button>
        </div>
      </PageHeader>

      <div className="flex flex-wrap gap-2 print:hidden" role="tablist" aria-label="Report categories">
        {REPORT_TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            onClick={() => { setTab(item.id); setPage(1) }}
            className={`rounded-lg px-3.5 py-2 text-xs font-bold transition ${
              tab === item.id
                ? 'bg-[#FC5C02] text-white shadow-sm'
                : 'border border-slate-200 bg-white text-slate-700 hover:border-[#FC5C02]'
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="mb-4 flex items-center gap-3">
          <span className="rounded-xl bg-blue-50 p-2.5 text-blue-700"><Filter size={19} /></span>
          <div>
            <h2 className="font-bold text-slate-900">Report filters</h2>
            <p className="text-xs text-slate-500">Choose reporting period, tank zone, status and search query</p>
          </div>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6">
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500" htmlFor="r-q">Batch / Basket ID</label>
            <input id="r-q" type="text" className="input w-full" value={f.q} onChange={set('q')} placeholder="Search ID..." />
          </div>
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500" htmlFor="r-from"><CalendarDays size={14} /> From date</label>
            <input id="r-from" type="date" className="input w-full" value={f.date_from} max={f.date_to} onChange={set('date_from')} />
          </div>
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500" htmlFor="r-to"><CalendarDays size={14} /> To date</label>
            <input id="r-to" type="date" className="input w-full" value={f.date_to} min={f.date_from} onChange={set('date_to')} />
          </div>
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500" htmlFor="r-zone">Tank / Zone</label>
            <select id="r-zone" className="input w-full" value={f.zone} onChange={set('zone')}>
              <option value="">All Tanks (Z1–Z7)</option>
              {ZONE_DEFINITIONS.map((z) => <option key={z.id} value={z.id}>{z.id} – {z.name}</option>)}
            </select>
          </div>
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500" htmlFor="r-status">Status</label>
            <select id="r-status" className="input w-full" value={f.status} onChange={set('status')}>
              <option value="">All Statuses</option>
              <option value="IN_PROGRESS">IN_PROGRESS</option>
              <option value="OVERDUE">OVERDUE</option>
              <option value="COMPLETED_ON_TIME">COMPLETED_ON_TIME</option>
              <option value="EARLY_EXIT">EARLY_EXIT</option>
              <option value="COMPLETED_LATE">COMPLETED_LATE</option>
              <option value="NOT_CONFIGURED">NOT_CONFIGURED</option>
            </select>
          </div>
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500" htmlFor="r-s"><Layers3 size={14} /> Shift / Group</label>
            <select id="r-s" className="input w-full" value={f.shift_id} onChange={set('shift_id')}>
              <option value="">All shifts</option>{shifts.filter((s) => s.is_active).map((s) => <option key={s.id} value={s.id}>{s.name} ({s.start_time}-{s.end_time})</option>)}
            </select>
          </div>
        </div>
      </section>

      {error && (
        <Banner kind="error">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{error}{data && ' Showing previously loaded results.'}</span>
            <button
              type="button"
              onClick={() => setReloadNonce((n) => n + 1)}
              className="rounded border border-rose-300 bg-white/10 px-2.5 py-1 text-xs font-bold hover:bg-white/20"
            >
              Retry
            </button>
          </div>
        </Banner>
      )}
      {loading && !data && <Loading text="Loading report data..." />}

      {data && tab === 'summary' && (
        <>
          <section>
            <div className="mb-3 flex items-center justify-between gap-3">
              <div>
                <p className="text-xs font-bold uppercase tracking-[0.16em] text-teal-700">Selected period</p>
                <h2 className="mt-1 text-lg font-bold text-slate-900">Production summary</h2>
              </div>
              <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-600">{displayedFilters.date_from} to {displayedFilters.date_to}</span>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <SummaryCard label="Total baskets" value={t.baskets} note="Recorded in selected period" icon={PackageIcon} tone="navy" />
              <SummaryCard label="Total batches" value={t.batches} note="Production batches" icon={Layers3} tone="teal" />
              <SummaryCard label="Completed" value={t.completed} note="Completed baskets" icon={CheckCircle2} tone="green" />
              <SummaryCard label="Incomplete" value={t.incomplete} note="Not completed baskets" icon={AlertTriangle} tone="amber" />
              <SummaryCard label="Entered process zone" value={t.reached_final_tank ?? 0} note="Entered a configured process tank" icon={DropletsIcon} tone="cyan" />
              <SummaryCard label="Average duration" value={fmtSec(t.avg_duration_s)} note="Completed baskets only" icon={Clock3} tone="blue" />
            </div>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
            <div className="mb-5"><SectionTitle icon={TrendingUp} title="Production trend" subtitle="Basket count by selected reporting interval" /></div>
            {series.length === 0 ? <Empty text="No baskets recorded in this period." /> : (
              <div className="space-y-4" role="img" aria-label="Baskets per period">
                {series.map((r) => (
                  <div key={r.period} className="grid grid-cols-[76px_minmax(0,1fr)] items-center gap-3 sm:grid-cols-[100px_minmax(0,1fr)_180px]">
                    <span className="truncate text-xs font-semibold text-slate-600">{r.period}</span>
                    <div className="h-7 overflow-hidden rounded-lg bg-slate-100">
                      <div className="flex h-full min-w-1 items-center rounded-lg bg-gradient-to-r from-teal-700 to-teal-500 px-2 text-[10px] font-bold text-white transition-all" style={{ width: `${Math.max(2, Number(r.baskets || 0) / max * 100)}%` }}>
                        {Number(r.baskets || 0) > 0 ? r.baskets : ''}
                      </div>
                    </div>
                    <span className="col-span-2 text-right text-xs text-slate-500 sm:col-span-1">{r.baskets} baskets <span className="text-slate-300">/</span> {r.completed} completed</span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {tab === 'batches' && (
        <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-100 px-4 py-4 sm:px-5">
            <SectionTitle icon={Layers3} title="Batch-wise Production Report" subtitle="Click any Batch ID to open the full individual Batch Production Report" />
          </div>
          {batchRows.length === 0 ? <div className="p-5"><Empty text="No batches found for the selected filters." /></div> : (
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead><tr><th>Batch ID</th><th>Baskets</th><th>Tank Visits</th><th>First Entry</th><th>Delayed Visits</th><th>Action</th></tr></thead>
                <tbody>
                  {batchRows.map((b) => (
                    <tr key={b.batch_id}>
                      <td className="font-mono font-bold">{b.batch_id}</td>
                      <td>{b.baskets.size}</td>
                      <td>{b.visits}</td>
                      <td className="font-mono">{b.first_entry || '—'}</td>
                      <td>{b.delayed}</td>
                      <td>
                        {b.batch_id !== 'Unassigned' ? (
                          <button type="button" onClick={() => setReportBatchId(b.batch_id)} className="rounded-md bg-[#FC5C02] px-2.5 py-1 text-xs font-bold text-white hover:bg-[#e05202]">
                            View Report
                          </button>
                        ) : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {(tab === 'duration' || tab === 'delayed') && (
        <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-100 px-4 py-4 sm:px-5">
            <SectionTitle
              icon={Clock3}
              title={tab === 'delayed' ? 'Delayed Basket Report' : 'Tank Duration & Basket Movement Report'}
              subtitle="Confirmed tank visits with actual duration, configured time limits, and time difference"
            />
          </div>
          {visitItems.length === 0 ? <div className="p-5"><Empty text="No confirmed tank visit records match the selected filters." /></div> : (
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr>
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
                  {visitItems.map((row) => {
                    const hasBatch = Boolean(row.batch_id && row.batch_id !== '—')
                    return (
                      <tr key={row.id}>
                        <td>
                          {hasBatch ? (
                            <button type="button" className="font-bold text-[#FC5C02] hover:underline" onClick={() => setReportBatchId(row.batch_id)}>
                              {row.batch_id}
                            </button>
                          ) : 'Unassigned'}
                        </td>
                        <td className="font-mono font-semibold">{row.basket_id}</td>
                        <td>{row.zone_id} – {row.tank_name}</td>
                        <td className="font-mono">{row.entry_at || '—'}</td>
                        <td className="font-mono">{row.exit_at || 'In Tank'}</td>
                        <td className="font-mono font-semibold">{fmtDur(row.actual_s)}</td>
                        <td className="font-mono">{row.limit_s != null ? fmtDur(row.limit_s) : 'Not Configured'}</td>
                        <td className="font-semibold">{formatDiff(row)}</td>
                        <td className="font-bold">{row.status}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-3 text-xs text-slate-600">
            <span>Showing {visitItems.length} of {totalVisitRows} confirmed visits</span>
            <div className="flex items-center gap-2">
              <button type="button" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))} className="rounded border px-2.5 py-1 font-semibold disabled:opacity-40">Previous</button>
              <span>Page {page} of {totalVisitPages}</span>
              <button type="button" disabled={page >= totalVisitPages} onClick={() => setPage((p) => Math.min(totalVisitPages, p + 1))} className="rounded border px-2.5 py-1 font-semibold disabled:opacity-40">Next</button>
            </div>
          </div>
        </section>
      )}

      {data && (tab === 'zones' || tab === 'summary') && (
        <>
          <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="border-b border-slate-100 px-4 py-4 sm:px-5">
              <SectionTitle icon={DropletsIcon} title="Tank utilisation & dwell time" subtitle="Only completed visits are counted. Share represents occupied tank time in this period." />
            </div>
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead><tr><th>Tank</th><th>Visits</th><th>Occupied</th><th>Avg dwell</th><th>Min</th><th>Max</th><th>Share</th></tr></thead>
                <tbody>{data.zones.map((z) => (
                  <tr key={z.zone_id}>
                    <td className="font-semibold text-slate-800">{z.zone_name}</td><td>{z.visits}</td><td className="font-mono">{fmtSec(z.occupied_s)}</td><td className="font-mono font-semibold text-teal-700">{fmtSec(z.avg_dwell_s)}</td>
                    <td className="font-mono">{fmtSec(z.min_dwell_s)}</td><td className="font-mono">{fmtSec(z.max_dwell_s)}</td><td>{z.share_of_occupied_pct ?? '-'}{z.share_of_occupied_pct != null && ' %'}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </section>

          <div className="grid gap-5 lg:grid-cols-2">
            <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
              <div className="border-b border-slate-100 px-4 py-4 sm:px-5"><SectionTitle icon={Layers3} title="Shift production" subtitle="Production output by shift" /></div>
              {data.shifts.length === 0 ? <Empty text="No shifts configured yet (Shift Management)." /> : (
                <div className="overflow-x-auto"><table className="w-full"><thead><tr><th>Shift</th><th>Baskets</th><th>Completed</th></tr></thead>
                  <tbody>{data.shifts.map((s) => <tr key={s.shift}><td className="font-semibold">{s.shift}</td><td>{s.baskets}</td><td><span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-bold text-emerald-700">{s.completed}</span></td></tr>)}</tbody></table></div>)}
            </section>
            <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
              <div className="border-b border-slate-100 px-4 py-4 sm:px-5"><SectionTitle icon={AlertTriangle} title="Anomaly report" subtitle="Recorded anomaly observations" /></div>
              {data.anomalies.length === 0 ? <Empty text="No anomalies recorded in this period." /> : (
                <div className="overflow-x-auto"><table className="w-full"><thead><tr><th>Anomaly kind</th><th>Count</th></tr></thead>
                  <tbody>{data.anomalies.map((a) => <tr key={a.kind}><td className="font-semibold text-slate-700">{a.kind}</td><td><span className="rounded-full bg-amber-50 px-2.5 py-1 text-xs font-bold text-amber-800">{a.count}</span></td></tr>)}</tbody></table></div>)}
            </section>
          </div>
        </>
      )}

      {loading && data && <p className="text-right text-xs text-slate-400">Updating report...</p>}
      <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-500 print:hidden">
        <Download size={15} className="text-teal-700" /> Export and print actions use the selected report filters.
      </div>

      {reportBatchId && (
        <BatchReportViewer
          batchId={reportBatchId}
          onClose={() => setReportBatchId(null)}
        />
      )}
    </div>
  )
}

function PackageIcon(props) {
  return <Layers3 {...props} />
}
function DropletsIcon(props) {
  return <Activity {...props} />
}
