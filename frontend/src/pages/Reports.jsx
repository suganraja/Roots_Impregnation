import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.jsx'
import { ZONE_DEFINITIONS } from '../assets/zones/index.js'
import { getISTDateInputValue } from '../time.js'
import { Banner } from '../components/ui.jsx'
import { Empty, Loading, fmtSec, qs, PageHeader } from '../components/common.jsx'
import BatchReportViewer from '../components/BatchReportViewer.jsx'
import {
  Activity, AlertTriangle, ChevronLeft, ChevronRight, Clock3,
  Download, FileSpreadsheet, FileText, Filter, Layers3, Printer,
  RotateCcw, TrendingUp, CheckCircle2, Timer,
} from 'lucide-react'

const PERIODS = [
  { id: 'daily', label: 'DAILY' },
  { id: 'weekly', label: 'WEEKLY' },
  { id: 'monthly', label: 'MONTHLY' },
  { id: 'custom', label: 'CUSTOM' },
]

const REPORT_SECTIONS = [
  { id: 'production', label: 'Production' },
  { id: 'product_batch', label: 'Product & Batch' },
  { id: 'tank_process', label: 'Tank & Process' },
  { id: 'maintenance', label: 'Maintenance' },
  { id: 'quality', label: 'Quality' },
  { id: 'ai_monitoring', label: 'AI Monitoring' },
]

const friendlyReportError = (err) => {
  console.error('[Reports] API error:', err)
  const raw = String(err?.message || err || '')
  if (err?.status === 404 || raw.toLowerCase().includes('not found')) {
    return 'Reports API endpoint (/api/reports/full) was not found on the running backend server. Please restart the backend server and click Retry.'
  }
  if (err?.status === 401) return 'Your login session has expired. Please sign in again.'
  if (err?.status === 403) return 'You do not have permission to view this report.'
  if (err?.status === 0) return 'Unable to reach the backend server. Please verify it is running and click Retry.'
  return raw || 'Unable to load report data.'
}

const STATUS_OPTIONS = [
  'COMPLETED',
  'INCOMPLETE',
  'IN PROGRESS',
  'DELAYED',
  'NEEDS REVIEW',
  'NOT CONFIGURED',
]

function parseISO(iso) {
  const [y, m, d] = String(iso || '').split('-').map(Number)
  if (!Number.isFinite(y) || !Number.isFinite(m) || !Number.isFinite(d)) return new Date()
  return new Date(y, m - 1, d)
}

function toISO(dt) {
  const y = dt.getFullYear()
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function addDays(iso, delta) {
  const dt = parseISO(iso)
  dt.setDate(dt.getDate() + delta)
  return toISO(dt)
}

function weekBounds(iso) {
  const dt = parseISO(iso)
  const day = dt.getDay() // 0=Sun..6=Sat
  const diffToMon = day === 0 ? -6 : 1 - day
  const mon = new Date(dt.getFullYear(), dt.getMonth(), dt.getDate() + diffToMon)
  const sun = new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + 6)
  return { from: toISO(mon), to: toISO(sun) }
}

function monthBounds(ym) {
  const [y, m] = String(ym || '').split('-').map(Number)
  if (!Number.isFinite(y) || !Number.isFinite(m)) {
    const now = new Date()
    return {
      from: toISO(new Date(now.getFullYear(), now.getMonth(), 1)),
      to: toISO(new Date(now.getFullYear(), now.getMonth() + 1, 0)),
    }
  }
  return {
    from: toISO(new Date(y, m - 1, 1)),
    to: toISO(new Date(y, m, 0)),
  }
}

function shiftMonth(ym, delta) {
  const [y, m] = String(ym || '').split('-').map(Number)
  const dt = new Date(y, m - 1 + delta, 1)
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}`
}

const fmtNum = (v) => (v === null || v === undefined || Number.isNaN(Number(v)) ? '—' : String(v))
const fmtHrs = (v) => (v === null || v === undefined || Number.isNaN(Number(v)) ? '—' : `${v} hrs`)

function KpiCard({ label, value, icon: Icon, tone = 'slate' }) {
  const tones = {
    slate: 'bg-slate-100 text-slate-700',
    orange: 'bg-orange-50 text-[#FC5C02]',
    green: 'bg-emerald-50 text-emerald-700',
    amber: 'bg-amber-50 text-amber-700',
    red: 'bg-red-50 text-red-700',
    blue: 'bg-blue-50 text-blue-700',
  }
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-[11px] font-bold uppercase tracking-wide text-slate-500">{label}</div>
          <div className="mt-1.5 text-xl font-bold text-[#171717]">{value}</div>
        </div>
        <span className={`rounded-lg p-2 ${tones[tone]}`}><Icon size={17} /></span>
      </div>
    </div>
  )
}

function SectionHead({ icon: Icon, title, subtitle }) {
  return (
    <div className="flex items-center gap-2.5 border-b border-slate-100 px-4 py-3">
      <span className="rounded-lg bg-orange-50 p-2 text-[#FC5C02]"><Icon size={17} /></span>
      <div>
        <h2 className="text-sm font-bold text-[#171717]">{title}</h2>
        {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
      </div>
    </div>
  )
}

const statusBadgeClass = (st) => {
  if (st === 'DELAYED') return 'bg-red-100 text-red-700'
  if (st === 'WITHIN LIMIT' || st === 'COMPLETED' || st === 'NORMAL') return 'bg-emerald-100 text-emerald-800'
  if (st === 'IN PROGRESS') return 'bg-blue-100 text-blue-800'
  if (st === 'NEEDS REVIEW' || st === 'INCOMPLETE') return 'bg-amber-100 text-amber-800'
  return 'bg-slate-200 text-slate-700'
}

export default function Reports() {
  const today = getISTDateInputValue()
  const [period, setPeriod] = useState('daily')
  const [sectionTab, setSectionTab] = useState('production')
  const [dayDate, setDayDate] = useState(today)
  const [weekAnchor, setWeekAnchor] = useState(today)
  const [monthValue, setMonthValue] = useState(today.slice(0, 7))
  const [customFrom, setCustomFrom] = useState(addDays(today, -6))
  const [customTo, setCustomTo] = useState(today)
  const [customErr, setCustomErr] = useState('')

  // Draft filters (edited by user) vs. Applied filters (sent on Generate Report / Reset Filters)
  const [partQ, setPartQ] = useState('')
  const [batchIdFilter, setBatchIdFilter] = useState('')
  const [basketIdFilter, setBasketIdFilter] = useState('')
  const [zone, setZone] = useState('')
  const [shift, setShift] = useState('')
  const [status, setStatus] = useState('')
  const [applied, setApplied] = useState({
    period: 'daily',
    date_from: today,
    date_to: today,
    part_q: '',
    batch_id: '',
    basket_id: '',
    zone: '',
    shift: '',
    status: '',
  })
  const [prodSort, setProdSort] = useState({ key: 'part_no', dir: 'asc' })

  const [shifts, setShifts] = useState([])
  const [partOptions, setPartOptions] = useState([])
  const [report, setReport] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)
  const [reportBatchId, setReportBatchId] = useState(null)

  useEffect(() => {
    api('/api/shifts').then((d) => setShifts(Array.isArray(d) ? d : [])).catch(() => setShifts([]))
    api('/api/digital-log/products')
      .then((d) => {
        const opts = []
        for (const p of d?.items || []) {
          const list = Array.isArray(p.parts) && p.parts.length > 0 ? p.parts : [{ part_no: p.part_no, part_name: p.part_name }]
          for (const pt of list) {
            if (pt.part_no) opts.push(`${pt.part_no} – ${pt.part_name || ''}`.trim())
          }
        }
        setPartOptions(opts)
      })
      .catch(() => setPartOptions([]))
  }, [])

  const range = useMemo(() => {
    if (period === 'daily') return { from: dayDate, to: dayDate }
    if (period === 'weekly') return weekBounds(weekAnchor)
    if (period === 'monthly') return monthBounds(monthValue)
    return { from: customFrom, to: customTo }
  }, [period, dayDate, weekAnchor, monthValue, customFrom, customTo])

  const appliedQs = useMemo(
    () =>
      qs({
        period: applied.period,
        date_from: applied.date_from,
        date_to: applied.date_to,
        part_q: applied.part_q,
        batch_id: applied.batch_id,
        basket_id: applied.basket_id,
        zone: applied.zone,
        shift: applied.shift,
        status: applied.status,
      }),
    [applied],
  )

  const activeFilterCount = [partQ, batchIdFilter, basketIdFilter, zone, shift, status].filter((x) => String(x).trim() !== '').length

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError('')
    api(`/api/reports/full?${appliedQs}`)
      .then((d) => {
        if (alive) setReport(d)
      })
      .catch((e) => {
        if (alive) setError(friendlyReportError(e))
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => { alive = false }
  }, [appliedQs, reloadKey])

  const generateReport = () => {
    if (!range.from || !range.to) return setCustomErr('Select both From Date and To Date.')
    if (range.from > range.to) return setCustomErr('From Date cannot be later than To Date.')
    setCustomErr('')
    setApplied({
      period,
      date_from: range.from,
      date_to: range.to,
      part_q: partQ.trim(),
      batch_id: batchIdFilter.trim(),
      basket_id: basketIdFilter.trim(),
      zone,
      shift,
      status,
    })
  }

  const resetFilters = () => {
    setPartQ('')
    setBatchIdFilter('')
    setBasketIdFilter('')
    setZone('')
    setShift('')
    setStatus('')
    setCustomErr('')
    setApplied({
      period,
      date_from: range.from,
      date_to: range.to,
      part_q: '',
      batch_id: '',
      basket_id: '',
      zone: '',
      shift: '',
      status: '',
    })
  }

  const sortedProducts = useMemo(() => {
    const rows = [...(report?.product_summary || [])]
    rows.sort((a, b) => {
      const av = a[prodSort.key]
      const bv = b[prodSort.key]
      if (av === bv) return 0
      if (av == null) return 1
      if (bv == null) return -1
      if (typeof av === 'number' && typeof bv === 'number') {
        return prodSort.dir === 'asc' ? av - bv : bv - av
      }
      return prodSort.dir === 'asc'
        ? String(av).localeCompare(String(bv))
        : String(bv).localeCompare(String(av))
    })
    return rows
  }, [report?.product_summary, prodSort])

  const toggleProdSort = (key) => {
    setProdSort((prev) => ({
      key,
      dir: prev.key === key && prev.dir === 'asc' ? 'desc' : 'asc',
    }))
  }

  const k = report?.kpis
  const trend = report?.trend || []
  const maxTrendQty = Math.max(1, ...trend.map((r) => Number(r.production_qty || r.baskets || 0)))

  return (
    <div className="space-y-5">
      <div className="print:hidden">
        <PageHeader
          eyebrow="RCPL INDUSTRIAL MONITOR / REPORTING"
          title="Reports & Analytics"
          subtitle="Daily, Weekly, Monthly and Custom production reports from saved plant records."
        >
          <div className="flex flex-wrap gap-2">
            <a className="inline-flex items-center gap-1.5 rounded-lg bg-[#FC5C02] px-3 py-2 text-xs font-bold text-white hover:bg-[#e05202]" href={`/api/reports/export.xlsx?${appliedQs}`}>
              <Download size={14} /> DOWNLOAD EXCEL
            </a>
            <a className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 bg-white/10 px-3 py-2 text-xs font-bold text-white hover:bg-white/15" href={`/api/reports/export.csv?${appliedQs}`}>
              <FileSpreadsheet size={14} /> EXPORT CSV
            </a>
            <a className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 bg-white/10 px-3 py-2 text-xs font-bold text-white hover:bg-white/15" href={`/api/reports/export.pdf?${appliedQs}`}>
              <FileText size={14} /> EXPORT PDF
            </a>
            <button type="button" className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 bg-white/10 px-3 py-2 text-xs font-bold text-white hover:bg-white/15" onClick={() => window.print()}>
              <Printer size={14} /> PRINT REPORT
            </button>
          </div>
        </PageHeader>
      </div>

      {/* Print-only Official Company Header */}
      <div className="hidden print:block border-b border-slate-400 pb-2 text-center">
        <div className="text-base font-bold">{report?.company || 'ROOTS CAST PRIVATE LTD., COIMBATORE'}</div>
        <div className="text-sm font-semibold">{report?.title || 'IMPREGNATION PRODUCTION REPORT'}</div>
        <div className="text-xs text-slate-600">
          Period: {applied.period.toUpperCase()} ({applied.date_from} to {applied.date_to}) · Generated: {report?.generated_at || '—'}
        </div>
      </div>

      {/* Reporting Period Selector */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3 print:hidden">
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" role="tablist" aria-label="Reporting period">
          {PERIODS.map((p) => (
            <button
              key={p.id}
              type="button"
              role="tab"
              aria-selected={period === p.id}
              onClick={() => { setPeriod(p.id); setCustomErr('') }}
              className={`rounded-lg border px-3 py-2.5 text-xs font-bold transition ${
                period === p.id
                  ? 'border-[#FC5C02] bg-[#FC5C02] text-white shadow-sm'
                  : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-[#FC5C02]'
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-end gap-3 border-t border-slate-100 pt-3">
          {period === 'daily' && (
            <>
              <button type="button" className="btn btn-ghost !px-2.5 !py-2" onClick={() => setDayDate((d) => addDays(d, -1))} title="Previous Day">
                <ChevronLeft size={16} /> Prev Day
              </button>
              <div>
                <label className="label" htmlFor="rep-day">Select Date</label>
                <input id="rep-day" type="date" className="input" value={dayDate} onChange={(e) => setDayDate(e.target.value)} />
              </div>
              <button type="button" className="btn btn-ghost !px-2.5 !py-2" onClick={() => setDayDate((d) => addDays(d, 1))} title="Next Day">
                Next Day <ChevronRight size={16} />
              </button>
            </>
          )}

          {period === 'weekly' && (
            <>
              <button type="button" className="btn btn-ghost !px-2.5 !py-2" onClick={() => setWeekAnchor((d) => addDays(d, -7))}>
                <ChevronLeft size={16} /> Prev Week
              </button>
              <div className="px-2 pb-2 text-xs font-bold text-[#171717]">
                Week (Mon–Sun): <span className="font-mono text-[#FC5C02]">{range.from}</span> to <span className="font-mono text-[#FC5C02]">{range.to}</span>
              </div>
              <button type="button" className="btn btn-ghost !px-2.5 !py-2" onClick={() => setWeekAnchor((d) => addDays(d, 7))}>
                Next Week <ChevronRight size={16} />
              </button>
            </>
          )}

          {period === 'monthly' && (
            <>
              <button type="button" className="btn btn-ghost !px-2.5 !py-2" onClick={() => setMonthValue((m) => shiftMonth(m, -1))}>
                <ChevronLeft size={16} /> Prev Month
              </button>
              <div>
                <label className="label" htmlFor="rep-month">Month &amp; Year</label>
                <input id="rep-month" type="month" className="input" value={monthValue} onChange={(e) => setMonthValue(e.target.value)} />
              </div>
              <button type="button" className="btn btn-ghost !px-2.5 !py-2" onClick={() => setMonthValue((m) => shiftMonth(m, 1))}>
                Next Month <ChevronRight size={16} />
              </button>
            </>
          )}

          {period === 'custom' && (
            <>
              <div>
                <label className="label" htmlFor="rep-cfrom">From Date</label>
                <input id="rep-cfrom" type="date" className="input" value={customFrom} onChange={(e) => setCustomFrom(e.target.value)} />
              </div>
              <div>
                <label className="label" htmlFor="rep-cto">To Date</label>
                <input id="rep-cto" type="date" className="input" value={customTo} onChange={(e) => setCustomTo(e.target.value)} />
              </div>
            </>
          )}

          <div className="ml-auto pb-2 text-xs text-slate-500">
            Applied Range: <b className="font-mono text-[#171717]">{applied.date_from}</b> to <b className="font-mono text-[#171717]">{applied.date_to}</b>
          </div>
        </div>
      </section>

      {/* Filters */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3 print:hidden">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wide text-slate-600">
            <Filter size={14} className="text-[#FC5C02]" /> Filters
            {activeFilterCount > 0 && (
              <span className="rounded-full bg-[#FC5C02] px-2 py-0.5 text-[10px] font-bold text-white">{activeFilterCount} active</span>
            )}
          </div>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <div>
            <label className="label" htmlFor="rf-part">Part Number / Part Name</label>
            <input id="rf-part" list="rf-part-options" className="input w-full" value={partQ} onChange={(e) => setPartQ(e.target.value)} placeholder="Search part..." />
            <datalist id="rf-part-options">
              {partOptions.map((opt) => <option key={opt} value={opt.split(' – ')[0]}>{opt}</option>)}
            </datalist>
          </div>
          <div>
            <label className="label" htmlFor="rf-batch">Batch ID</label>
            <input id="rf-batch" className="input w-full" value={batchIdFilter} onChange={(e) => setBatchIdFilter(e.target.value)} placeholder="Batch ID..." />
          </div>
          <div>
            <label className="label" htmlFor="rf-basket">Basket ID</label>
            <input id="rf-basket" className="input w-full" value={basketIdFilter} onChange={(e) => setBasketIdFilter(e.target.value)} placeholder="Basket ID..." />
          </div>
          <div>
            <label className="label" htmlFor="rf-zone">Tank</label>
            <select id="rf-zone" className="input w-full" value={zone} onChange={(e) => setZone(e.target.value)}>
              <option value="">All Tanks (Z1–Z7)</option>
              {ZONE_DEFINITIONS.map((z) => <option key={z.id} value={z.id}>{z.id} – {z.name}</option>)}
            </select>
          </div>
          <div>
            <label className="label" htmlFor="rf-shift">Shift</label>
            <select id="rf-shift" className="input w-full" value={shift} onChange={(e) => setShift(e.target.value)}>
              <option value="">All Shifts</option>
              {shifts.filter((s) => s.is_active).map((s) => <option key={s.id} value={s.name}>{s.name}</option>)}
              <option value="Unconfigured">Unconfigured</option>
            </select>
          </div>
          <div>
            <label className="label" htmlFor="rf-status">Process Status</label>
            <select id="rf-status" className="input w-full" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All Statuses</option>
              {STATUS_OPTIONS.map((st) => <option key={st} value={st}>{st}</option>)}
            </select>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
          <div className="text-xs text-red-600 font-semibold">{customErr}</div>
          <div className="flex items-center gap-2">
            <button type="button" className="btn btn-ghost !px-3 !py-2 text-xs" disabled={loading} onClick={resetFilters}>
              <RotateCcw size={13} /> Reset Filters
            </button>
            <button type="button" className="btn btn-primary !px-4 !py-2 text-xs font-bold" disabled={loading} onClick={generateReport}>
              {loading ? 'GENERATING...' : 'GENERATE REPORT'}
            </button>
          </div>
        </div>
      </section>

      {error && (
        <Banner kind="error">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{error}</span>
            <button type="button" className="rounded border border-current px-2.5 py-0.5 text-xs font-bold" onClick={() => setReloadKey((n) => n + 1)}>Retry</button>
          </div>
        </Banner>
      )}
      {loading && !report && <Loading text="Generating report from saved records..." />}

      {report && (
        <>
          {(report.is_future || applied.date_from > today) ? (
            <Banner kind="info">Selected date is in the future. No production records are available yet.</Banner>
          ) : !report.has_records ? (
            <Banner kind="info">No production records found for the selected period.</Banner>
          ) : null}

          {/* 8 KPI Summary Cards */}
          <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <KpiCard label="Total Batches" value={fmtNum(k?.total_batches)} icon={Layers3} tone="slate" />
            <KpiCard label="Total Baskets" value={fmtNum(k?.total_baskets)} icon={Activity} tone="orange" />
            <KpiCard label="Total Production Qty" value={fmtNum(k?.total_production_qty)} icon={TrendingUp} tone="blue" />
            <KpiCard label="Completed Baskets" value={fmtNum(k?.completed_baskets)} icon={CheckCircle2} tone="green" />
            <KpiCard label="Incomplete Baskets" value={fmtNum(k?.incomplete_baskets)} icon={AlertTriangle} tone="amber" />
            <KpiCard label="Total Running Time" value={fmtHrs(k?.total_running_time_hrs)} icon={Timer} tone="blue" />
            <KpiCard label="Total Idle Time" value={fmtHrs(k?.total_idle_time_hrs)} icon={Clock3} tone="slate" />
            <KpiCard label="Delayed Baskets" value={fmtNum(k?.delayed_baskets)} icon={AlertTriangle} tone="red" />
          </section>

          {/* 6 Clean Report Category Tabs */}
          <div className="flex flex-wrap gap-2 print:hidden" role="tablist" aria-label="Report sections">
            {REPORT_SECTIONS.map((s) => (
              <button
                key={s.id}
                type="button"
                role="tab"
                aria-selected={sectionTab === s.id}
                onClick={() => setSectionTab(s.id)}
                className={`rounded-lg px-3.5 py-2 text-xs font-bold transition ${
                  sectionTab === s.id
                    ? 'bg-[#171717] text-white shadow-sm'
                    : 'border border-slate-200 bg-white text-slate-700 hover:border-[#FC5C02]'
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>

          {sectionTab === 'production' && (
            <>
              {(k?.completion_pct != null || k?.best_production_day) && (
                <div className="grid gap-3 sm:grid-cols-2">
                  {k?.completion_pct != null && (
                    <div className="rounded-xl border border-slate-200 bg-white p-3.5 text-xs shadow-sm">
                      <span className="font-bold uppercase tracking-wide text-slate-500">Completion Rate: </span>
                      <span className="font-mono text-sm font-bold text-emerald-700">{k.completion_pct}%</span>
                    </div>
                  )}
                  {k?.best_production_day && (
                    <div className="rounded-xl border border-slate-200 bg-white p-3.5 text-xs shadow-sm">
                      <span className="font-bold uppercase tracking-wide text-slate-500">Best Production Day: </span>
                      <span className="font-mono text-sm font-bold text-[#FC5C02]">{k.best_production_day.date} ({k.best_production_day.production_qty} qty)</span>
                    </div>
                  )}
                </div>
              )}

              {/* Production Trend Chart */}
              <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={TrendingUp} title="Production Trend" subtitle="Date-wise production quantity and batch count from persisted records" />
                <div className="p-4">
                  {trend.length === 0 ? <Empty text="No production trend records in this period." /> : (
                    <div className="space-y-3" role="img" aria-label="Production trend chart">
                      {trend.map((r) => {
                        const metric = Number(r.production_qty || r.baskets || 0)
                        return (
                          <div key={r.period} className="grid grid-cols-[95px_minmax(0,1fr)_180px] items-center gap-3 text-xs">
                            <span className="font-mono font-semibold text-slate-700">{r.period}</span>
                            <div className="h-6 overflow-hidden rounded bg-slate-100">
                              <div
                                className="flex h-full items-center rounded bg-[#FC5C02] px-2 text-[10px] font-bold text-white"
                                style={{ width: `${Math.max(metric > 0 ? 4 : 0, (metric / maxTrendQty) * 100)}%` }}
                              >
                                {metric > 0 ? metric : ''}
                              </div>
                            </div>
                            <span className="text-right text-slate-600">
                              {r.production_qty > 0 ? `${r.production_qty} qty · ` : ''}{r.batches} batches · {r.baskets} baskets
                            </span>
                          </div>
                        )
                      })}
                    </div>
                  )}
                </div>
              </section>

              {/* Shift Production Summary */}
              <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={Clock3} title="SHIFT PRODUCTION SUMMARY" subtitle="Based on configured shifts. Unconfigured times are labeled Unconfigured." />
                {(report.shift_summary || []).length === 0 ? <div className="p-4"><Empty text="No shift records found." /></div> : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[#171717]">
                        <tr>
                          <th className="px-3 py-2">Shift</th>
                          <th className="px-3 py-2">Total Batches</th>
                          <th className="px-3 py-2">Total Baskets</th>
                          <th className="px-3 py-2">Planned Qty</th>
                          <th className="px-3 py-2">Production Qty</th>
                          <th className="px-3 py-2">Completed Baskets</th>
                          <th className="px-3 py-2">Incomplete Baskets</th>
                          <th className="px-3 py-2">Running Time</th>
                          <th className="px-3 py-2">Idle Time</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {report.shift_summary.map((s) => (
                          <tr key={s.shift} className="hover:bg-slate-50">
                            <td className="px-3 py-2 font-semibold">{s.shift}</td>
                            <td className="px-3 py-2 font-mono">{s.total_batches}</td>
                            <td className="px-3 py-2 font-mono">{s.total_baskets}</td>
                            <td className="px-3 py-2 font-mono">{fmtNum(s.planned_qty)}</td>
                            <td className="px-3 py-2 font-mono">{fmtNum(s.production_qty)}</td>
                            <td className="px-3 py-2 font-mono">{s.completed_baskets}</td>
                            <td className="px-3 py-2 font-mono">{s.incomplete_baskets}</td>
                            <td className="px-3 py-2 font-mono">{fmtHrs(s.running_time_hrs)}</td>
                            <td className="px-3 py-2 font-mono">{fmtHrs(s.idle_time_hrs)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}

          {sectionTab === 'product_batch' && (
            <>
              <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={Layers3} title="PRODUCT-WISE PRODUCTION SUMMARY" subtitle="Grouped by Part Number and Part Name from saved Digital Log Sheets" />
                {sortedProducts.length === 0 ? <div className="p-4"><Empty text="No product-wise log records in this period." /></div> : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[#171717]">
                        <tr>
                          <th className="px-3 py-2">S.No</th>
                          <th className="cursor-pointer px-3 py-2" onClick={() => toggleProdSort('part_no')}>Part Number</th>
                          <th className="cursor-pointer px-3 py-2" onClick={() => toggleProdSort('part_name')}>Part Name</th>
                          <th className="px-3 py-2">Planned Qty</th>
                          <th className="cursor-pointer px-3 py-2" onClick={() => toggleProdSort('total_production_qty')}>Production Qty</th>
                          <th className="px-3 py-2">Pending Qty</th>
                          <th className="px-3 py-2">Batch Count</th>
                          <th className="px-3 py-2">Production Date</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {sortedProducts.map((p, idx) => (
                          <tr key={`${p.part_no}-${p.part_name}-${idx}`} className="hover:bg-slate-50">
                            <td className="px-3 py-2">{idx + 1}</td>
                            <td className="px-3 py-2 font-mono font-bold">{p.part_no}</td>
                            <td className="px-3 py-2">{p.part_name}</td>
                            <td className="px-3 py-2 font-mono">{fmtNum(p.total_planned_qty)}</td>
                            <td className="px-3 py-2 font-mono font-semibold">{fmtNum(p.total_production_qty)}</td>
                            <td className="px-3 py-2 font-mono">{fmtNum(p.pending_qty)}</td>
                            <td className="px-3 py-2 font-mono">{p.batch_count}</td>
                            <td className="px-3 py-2 font-mono">{p.production_date || '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={Layers3} title="BATCH-WISE REPORT" subtitle="Click a Batch ID to inspect its detailed production report" />
                {(report.batch_report || []).length === 0 ? <div className="p-4"><Empty text="No batch records found in this period." /></div> : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[#171717]">
                        <tr>
                          <th className="px-3 py-2">Batch ID</th>
                          <th className="px-3 py-2">Production Date</th>
                          <th className="px-3 py-2">Shift</th>
                          <th className="px-3 py-2">Part Number</th>
                          <th className="px-3 py-2">Part Name</th>
                          <th className="px-3 py-2">Planned Qty</th>
                          <th className="px-3 py-2">Production Qty</th>
                          <th className="px-3 py-2">Basket Count</th>
                          <th className="px-3 py-2">Process Status</th>
                          <th className="px-3 py-2">Completion Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {report.batch_report.map((b) => (
                          <tr key={`${b.batch_id}-${b.production_date}`} className="hover:bg-slate-50">
                            <td className="px-3 py-2">
                              {b.batch_id !== 'Unassigned' ? (
                                <button type="button" className="font-mono font-bold text-[#FC5C02] hover:underline" onClick={() => setReportBatchId(b.batch_id)}>
                                  {b.batch_id}
                                </button>
                              ) : 'Unassigned'}
                            </td>
                            <td className="px-3 py-2 font-mono">{b.production_date}</td>
                            <td className="px-3 py-2">{b.shift}</td>
                            <td className="px-3 py-2 font-mono">{b.part_no}</td>
                            <td className="px-3 py-2">{b.part_name}</td>
                            <td className="px-3 py-2 font-mono">{fmtNum(b.planned_qty)}</td>
                            <td className="px-3 py-2 font-mono">{fmtNum(b.production_qty)}</td>
                            <td className="px-3 py-2 font-mono">{b.basket_count}</td>
                            <td className="px-3 py-2"><span className={`rounded px-2 py-0.5 text-[10px] font-bold ${statusBadgeClass(b.process_status)}`}>{b.process_status}</span></td>
                            <td className="px-3 py-2"><span className={`rounded px-2 py-0.5 text-[10px] font-bold ${statusBadgeClass(b.completion_status)}`}>{b.completion_status}</span></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}

          {sectionTab === 'tank_process' && (
            <>
              <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={Activity} title="TANK PERFORMANCE REPORT" subtitle="All 7 process zones (Z1–Z7). Incomplete visits excluded from completed dwell-time averages." />
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-[#171717]">
                      <tr>
                        <th className="px-3 py-2">Tank Name</th>
                        <th className="px-3 py-2">Total Visits</th>
                        <th className="px-3 py-2">Completed Visits</th>
                        <th className="px-3 py-2">Incomplete Visits</th>
                        <th className="px-3 py-2">Average Dwell Time</th>
                        <th className="px-3 py-2">Minimum Dwell Time</th>
                        <th className="px-3 py-2">Maximum Dwell Time</th>
                        <th className="px-3 py-2">Total Occupied Time</th>
                        <th className="px-3 py-2">Delayed Visits</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(report.tank_performance || []).map((t) => (
                        <tr key={t.zone_id} className="hover:bg-slate-50">
                          <td className="px-3 py-2 font-semibold">{t.tank_name}</td>
                          <td className="px-3 py-2 font-mono">{t.total_visits}</td>
                          <td className="px-3 py-2 font-mono">{t.completed_visits}</td>
                          <td className="px-3 py-2 font-mono">{t.incomplete_visits}</td>
                          <td className="px-3 py-2 font-mono font-semibold">{fmtSec(t.avg_dwell_s)}</td>
                          <td className="px-3 py-2 font-mono">{fmtSec(t.min_dwell_s)}</td>
                          <td className="px-3 py-2 font-mono">{fmtSec(t.max_dwell_s)}</td>
                          <td className="px-3 py-2 font-mono">{fmtSec(t.total_occupied_s)}</td>
                          <td className="px-3 py-2 font-mono font-bold text-red-700">{t.delayed_visits}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>

              <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={Activity} title="BASKET MOVEMENT HISTORY" subtitle="Entry tank, exit tank, timestamps, duration, and zone sequence" />
                {(report.basket_movement || []).length === 0 ? <div className="p-4"><Empty text="No basket movement records in this period." /></div> : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[#171717]">
                        <tr>
                          <th className="px-3 py-2">Basket ID</th>
                          <th className="px-3 py-2">Batch ID</th>
                          <th className="px-3 py-2">Part Number</th>
                          <th className="px-3 py-2">Entry Tank</th>
                          <th className="px-3 py-2">Exit Tank</th>
                          <th className="px-3 py-2">Entry Time</th>
                          <th className="px-3 py-2">Exit Time</th>
                          <th className="px-3 py-2">Duration</th>
                          <th className="px-3 py-2">Sequence</th>
                          <th className="px-3 py-2">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {report.basket_movement.map((m, i) => (
                          <tr key={`${m.basket_id}-${i}`} className="hover:bg-slate-50">
                            <td className="px-3 py-2 font-mono font-semibold">{m.basket_id}</td>
                            <td className="px-3 py-2 font-mono">{m.batch_id}</td>
                            <td className="px-3 py-2 font-mono">{m.part_no}</td>
                            <td className="px-3 py-2">{m.entry_tank}</td>
                            <td className="px-3 py-2">{m.exit_tank}</td>
                            <td className="px-3 py-2 font-mono">{m.entry_at}</td>
                            <td className="px-3 py-2 font-mono">{m.exit_at}</td>
                            <td className="px-3 py-2 font-mono">{fmtSec(m.duration_s)}</td>
                            <td className="px-3 py-2 font-mono text-[11px]">{m.sequence}</td>
                            <td className="px-3 py-2"><span className={`rounded px-2 py-0.5 text-[10px] font-bold ${statusBadgeClass(m.status)}`}>{m.status}</span></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={AlertTriangle} title="PROCESS CYCLE TIME & DELAY REPORT" subtitle="Unconfigured limits are never treated as delays; ambiguous holds are labeled NEEDS REVIEW." />
                {(report.process_delays || []).length === 0 ? <div className="p-4"><Empty text="No process visits match the selected filters." /></div> : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[#171717]">
                        <tr>
                          <th className="px-3 py-2">Basket ID</th>
                          <th className="px-3 py-2">Batch ID</th>
                          <th className="px-3 py-2">Part Number</th>
                          <th className="px-3 py-2">Tank Name</th>
                          <th className="px-3 py-2">Expected Duration</th>
                          <th className="px-3 py-2">Actual Duration</th>
                          <th className="px-3 py-2">Difference / Delay</th>
                          <th className="px-3 py-2">Status</th>
                          <th className="px-3 py-2">Date</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {report.process_delays.map((r, i) => (
                          <tr key={`${r.basket_id}-${r.zone_id}-${i}`} className="hover:bg-slate-50">
                            <td className="px-3 py-2 font-mono font-semibold">{r.basket_id}</td>
                            <td className="px-3 py-2 font-mono">{r.batch_id}</td>
                            <td className="px-3 py-2 font-mono">{r.part_no}</td>
                            <td className="px-3 py-2">{r.tank_name}</td>
                            <td className="px-3 py-2 font-mono">{r.expected_s != null ? fmtSec(r.expected_s) : 'NOT CONFIGURED'}</td>
                            <td className="px-3 py-2 font-mono">{fmtSec(r.actual_s)}</td>
                            <td className="px-3 py-2 font-mono">{r.delay_s != null ? fmtSec(r.delay_s) : '—'}</td>
                            <td className="px-3 py-2"><span className={`rounded px-2 py-0.5 text-[10px] font-bold ${statusBadgeClass(r.status)}`}>{r.status}</span></td>
                            <td className="px-3 py-2 font-mono">{r.date}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}

          {sectionTab === 'maintenance' && (
            <>
              <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={Timer} title="MACHINE BREAKDOWN REPORT" subtitle="Logged Machine Breakdown 1 & 2 from saved Digital Log Sheets" />
                {(report.maintenance?.breakdowns || []).length === 0 ? <div className="p-4"><Empty text="No machine breakdowns logged in this period." /></div> : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[#171717]">
                        <tr><th className="px-3 py-2">Date</th><th className="px-3 py-2">Shift</th><th className="px-3 py-2">Event</th><th className="px-3 py-2">Start</th><th className="px-3 py-2">End</th><th className="px-3 py-2">Duration (min)</th><th className="px-3 py-2">Reason</th></tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {report.maintenance.breakdowns.map((b, i) => (
                          <tr key={`${b.date}-${b.event}-${i}`}><td className="px-3 py-2 font-mono">{b.date}</td><td className="px-3 py-2">{b.shift}</td><td className="px-3 py-2 font-semibold">{b.event}</td><td className="px-3 py-2 font-mono">{b.start_time}</td><td className="px-3 py-2 font-mono">{b.end_time}</td><td className="px-3 py-2 font-mono">{fmtNum(b.duration_min)}</td><td className="px-3 py-2">{b.reason}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={Clock3} title="IDLE TIME REPORT" subtitle="Recorded idle hours and reasons from saved Digital Log Sheets" />
                {(report.maintenance?.idle_records || []).length === 0 ? <div className="p-4"><Empty text="No idle time records logged in this period." /></div> : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[#171717]">
                        <tr><th className="px-3 py-2">Date</th><th className="px-3 py-2">Shift</th><th className="px-3 py-2">Total Idle Time</th><th className="px-3 py-2">Reason for Idle</th></tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {report.maintenance.idle_records.map((r, i) => (
                          <tr key={`${r.date}-${r.shift}-${i}`}><td className="px-3 py-2 font-mono">{r.date}</td><td className="px-3 py-2">{r.shift}</td><td className="px-3 py-2 font-mono">{fmtHrs(r.idle_time_hrs)}</td><td className="px-3 py-2">{r.reason}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={Activity} title="TANK WATER MAINTENANCE REPORT" subtitle="Cold wash / hot cure water change times and chiller temperature" />
                {(report.maintenance?.water_maintenance || []).length === 0 ? <div className="p-4"><Empty text="No water maintenance records logged in this period." /></div> : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[#171717]">
                        <tr><th className="px-3 py-2">Date</th><th className="px-3 py-2">Shift</th><th className="px-3 py-2">Cold Wash Change</th><th className="px-3 py-2">Hot Cure Change</th><th className="px-3 py-2">Chiller Temp (°C)</th></tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {report.maintenance.water_maintenance.map((w, i) => (
                          <tr key={`${w.date}-${w.shift}-${i}`}><td className="px-3 py-2 font-mono">{w.date}</td><td className="px-3 py-2">{w.shift}</td><td className="px-3 py-2 font-mono">{w.cold_change_from} – {w.cold_change_to}</td><td className="px-3 py-2 font-mono">{w.hot_change_from} – {w.hot_change_to}</td><td className="px-3 py-2 font-mono">{w.chiller_temp}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}

          {sectionTab === 'quality' && (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
                <KpiCard label="Planned Qty" value={fmtNum(report.quality?.summary?.planned_qty)} icon={Layers3} tone="slate" />
                <KpiCard label="Production Qty" value={fmtNum(report.quality?.summary?.production_qty)} icon={TrendingUp} tone="blue" />
                <KpiCard label="Pending Qty" value={fmtNum(report.quality?.summary?.pending_qty)} icon={AlertTriangle} tone="amber" />
                <KpiCard label="Air Cleaning Qty" value={fmtNum(report.quality?.summary?.air_cleaning_qty)} icon={Activity} tone="slate" />
                <KpiCard label="Blue Mark Qty" value={fmtNum(report.quality?.summary?.blue_mark_qty)} icon={CheckCircle2} tone="blue" />
                <KpiCard label="Inspection Qty" value={fmtNum(report.quality?.summary?.inspection_qty)} icon={CheckCircle2} tone="green" />
                <KpiCard label="Rework Qty" value={fmtNum(report.quality?.summary?.rework_qty)} icon={AlertTriangle} tone="red" />
              </div>

              <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <SectionHead icon={CheckCircle2} title="QUALITY & FINAL PRODUCTION REPORT" subtitle="Inspection quantity is reported directly without assuming accepted status." />
                {(report.quality?.rows || []).length === 0 ? <div className="p-4"><Empty text="No quality quantities recorded in this period." /></div> : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-[#171717]">
                        <tr><th className="px-3 py-2">Date</th><th className="px-3 py-2">Shift</th><th className="px-3 py-2">Part Number</th><th className="px-3 py-2">Part Name</th><th className="px-3 py-2">Planned</th><th className="px-3 py-2">Production</th><th className="px-3 py-2">Pending</th><th className="px-3 py-2">Air Cleaning</th><th className="px-3 py-2">Blue Mark</th><th className="px-3 py-2">Inspection</th></tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {report.quality.rows.map((q, i) => (
                          <tr key={`${q.date}-${q.part_no}-${i}`}>
                            <td className="px-3 py-2 font-mono">{q.date}</td><td className="px-3 py-2">{q.shift}</td><td className="px-3 py-2 font-mono font-bold">{q.part_no}</td><td className="px-3 py-2">{q.part_name}</td>
                            <td className="px-3 py-2 font-mono">{fmtNum(q.planned_qty)}</td><td className="px-3 py-2 font-mono">{fmtNum(q.production_qty)}</td><td className="px-3 py-2 font-mono">{fmtNum(q.pending_qty)}</td>
                            <td className="px-3 py-2 font-mono">{fmtNum(q.air_cleaning_qty)}</td><td className="px-3 py-2 font-mono">{fmtNum(q.blue_mark_qty)}</td><td className="px-3 py-2 font-mono">{fmtNum(q.inspection_qty)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          )}

          {sectionTab === 'ai_monitoring' && (
            <>
              <Banner kind="info">AI Monitoring &amp; review events are kept strictly separate from confirmed production totals.</Banner>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <KpiCard label="Identity Hold Baskets" value={fmtNum(report.ai_monitoring?.identity_hold_count)} icon={AlertTriangle} tone="amber" />
                <KpiCard label="LIFO Hold Baskets" value={fmtNum(report.ai_monitoring?.lifo_hold_count)} icon={AlertTriangle} tone="red" />
                <KpiCard label="Review Required" value={fmtNum(report.ai_monitoring?.review_required_count)} icon={Activity} tone="orange" />
              </div>

              <div className="grid gap-4 lg:grid-cols-2">
                <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                  <SectionHead icon={AlertTriangle} title="AMBIGUOUS / IDENTITY HISTORY" subtitle="Recorded identity & hold anomalies" />
                  {(report.ai_monitoring?.ambiguous_history || []).length === 0 ? <div className="p-4"><Empty text="No identity anomalies recorded in this period." /></div> : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50"><tr><th className="px-3 py-2">Kind</th><th className="px-3 py-2">Zone</th><th className="px-3 py-2">Time</th><th className="px-3 py-2">Detail</th></tr></thead>
                        <tbody className="divide-y divide-slate-100">
                          {report.ai_monitoring.ambiguous_history.map((a, i) => (
                            <tr key={i}><td className="px-3 py-2 font-bold">{a.kind}</td><td className="px-3 py-2 font-mono">{a.zone_id}</td><td className="px-3 py-2 font-mono">{a.occurred_at}</td><td className="px-3 py-2">{a.message}</td></tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>

                <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                  <SectionHead icon={Activity} title="CAMERA-WISE DETECTION SUMMARY" subtitle="Confirmed batch detections per camera" />
                  {(report.ai_monitoring?.camera_summary || []).length === 0 ? <div className="p-4"><Empty text="No camera detection records in this period." /></div> : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50"><tr><th className="px-3 py-2">Camera</th><th className="px-3 py-2">Detections</th></tr></thead>
                        <tbody className="divide-y divide-slate-100">
                          {report.ai_monitoring.camera_summary.map((c) => (
                            <tr key={c.camera_id}><td className="px-3 py-2 font-mono font-bold">{c.camera_id}</td><td className="px-3 py-2 font-mono">{c.detections}</td></tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>
              </div>
            </>
          )}
        </>
      )}

      {reportBatchId && (
        <BatchReportViewer batchId={reportBatchId} onClose={() => setReportBatchId(null)} />
      )}
    </div>
  )
}
