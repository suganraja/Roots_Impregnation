import { useEffect, useState } from 'react'
import { api } from '../api.jsx'
import { getISTDateInputValue } from '../time.js'
import { Banner } from '../components/ui.jsx'
import { Empty, Loading, fmtSec, qs, PageHeader } from '../components/common.jsx'
import {
  Activity, AlertTriangle, CalendarDays, CheckCircle2,
  Clock3, Download, FileSpreadsheet, FileText, Filter,
  Layers3, Printer, TrendingUp
} from 'lucide-react'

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

export default function Reports() {
  const today = getISTDateInputValue()
  const fromDate = getISTDateInputValue(new Date(Date.now() - 6 * 864e5))
  const [f, setF] = useState({ date_from: fromDate, date_to: today, granularity: 'day', shift_id: '' })
  const [shifts, setShifts] = useState([])
  const [data, setData] = useState(null)
  const [loadedFilters, setLoadedFilters] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => { api('/api/shifts').then(setShifts).catch(() => setShifts([])) }, [])

  useEffect(() => {
    let alive = true
    setLoading(true)
    api(`/api/reports/summary?${qs(f)}`)
      .then((d) => { if (alive) { setData(d); setLoadedFilters({ ...f }); setError(null) } })
      .catch((e) => { if (alive) setError(e.message) })
      .finally(() => alive && setLoading(false))
    return () => { alive = false }
  }, [f])

  const set = (k) => (e) => setF((old) => ({ ...old, [k]: e.target.value }))
  const displayedFilters = loadedFilters || f
  const series = data?.series || []
  const max = Math.max(1, ...series.map((r) => Number(r.baskets || 0)))
  const t = data?.totals

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / ANALYTICS"
        title="Reports & Analytics"
        subtitle="Production performance, tank dwell time, shift output and anomaly insights from stored records."
      >
        <div className="flex flex-wrap gap-2 print:hidden">
          <a className="inline-flex items-center gap-2 rounded-lg border border-white/20 bg-white/10 px-3 py-2 text-sm font-semibold text-white hover:bg-white/15" href={`/api/reports/export.csv?${qs({ date_from: f.date_from, date_to: f.date_to, shift_id: f.shift_id })}`}><FileSpreadsheet size={16} /> Export CSV</a>
          <a className="inline-flex items-center gap-2 rounded-lg bg-teal-500 px-3 py-2 text-sm font-semibold text-white hover:bg-teal-400" href={`/api/reports/export.pdf?${qs(f)}`}><FileText size={16} /> Export PDF</a>
          <button type="button" className="inline-flex items-center gap-2 rounded-lg border border-white/20 bg-white/10 px-3 py-2 text-sm font-semibold text-white hover:bg-white/15" onClick={() => window.print()}><Printer size={16} /> Print</button>
        </div>
      </PageHeader>

      <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="mb-4 flex items-center gap-3">
          <span className="rounded-xl bg-blue-50 p-2.5 text-blue-700"><Filter size={19} /></span>
          <div>
            <h2 className="font-bold text-slate-900">Report filters</h2>
            <p className="text-xs text-slate-500">Choose a reporting period and production shift</p>
          </div>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500" htmlFor="r-from"><CalendarDays size={14} /> From date</label>
            <input id="r-from" type="date" className="input w-full" value={f.date_from} max={f.date_to} onChange={set('date_from')} />
          </div>
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500" htmlFor="r-to"><CalendarDays size={14} /> To date</label>
            <input id="r-to" type="date" className="input w-full" value={f.date_to} min={f.date_from} onChange={set('date_to')} />
          </div>
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500" htmlFor="r-g"><Activity size={14} /> Group by</label>
            <select id="r-g" className="input w-full" value={f.granularity} onChange={set('granularity')}>
              <option value="day">Daily</option><option value="week">Weekly</option><option value="month">Monthly</option>
            </select>
          </div>
          <div>
            <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500" htmlFor="r-s"><Layers3 size={14} /> Production shift</label>
            <select id="r-s" className="input w-full" value={f.shift_id} onChange={set('shift_id')}>
              <option value="">All shifts</option>{shifts.filter((s) => s.is_active).map((s) => <option key={s.id} value={s.id}>{s.name} ({s.start_time}-{s.end_time})</option>)}
            </select>
          </div>
        </div>
      </section>

      {error && <Banner kind="error">{error}{data && ' Showing previously loaded results.'}</Banner>}
      {loading && !data && <Loading text="Loading report data..." />}

      {data && (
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
              <SummaryCard label="Entered process zone" value={t.reached_final_tank_count ?? 0} note="Entered a configured process tank" icon={DropletsIcon} tone="cyan" />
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
    </div>
  )
}

function PackageIcon(props) {
  return <Layers3 {...props} />
}
function DropletsIcon(props) {
  return <Activity {...props} />
}