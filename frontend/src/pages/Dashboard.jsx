import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtDur, usePoll, useAuth, useLive } from '../api.jsx'
import ReportTable from '../components/ReportTable.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import {
  Activity, Boxes, CheckCircle2, Clock3, Droplets, Package,
  Radio, Video, Camera, Cpu, BarChart3, Layers3, FileSpreadsheet,
  Gauge, TrendingUp, ArrowUpRight, ShieldCheck, Wifi,
  Database, Factory, CalendarDays, CircleDot, ChevronRight
} from 'lucide-react'

const zones = [
  { id: 'Z1', name: 'VIP Tank', color: '#e85d04' },
  { id: 'Z2', name: 'Drain Tank 1', color: '#f48c06' },
  { id: 'Z3', name: 'Drain Tank 2', color: '#ffba08' },
  { id: 'Z4', name: 'Cold Water 1', color: '#22c55e' },
  { id: 'Z5', name: 'Hot Water 1', color: '#3b82f6' },
  { id: 'Z6', name: 'Cold Water 2', color: '#a855f7' },
  { id: 'Z7', name: 'Hot Water 2', color: '#ec4899' },
]

const navigationCards = [
  { label: 'AI Process Dashboard', path: '/live', icon: Radio, description: 'Global LIVE production dashboard', accent: '#e85d04', soft: '#fff0e5' },
  { label: 'Video Analysis', path: '/video', icon: Video, description: 'Video processing and detection', roles: ['ADMIN', 'SUPER_ADMIN'], accent: '#e85d04', soft: '#fff0e5' },
  { label: 'Camera Management', path: '/camera', icon: Camera, description: 'Camera setup and configuration', accent: '#e85d04', soft: '#fff0e5' },
  { label: 'Machine Connection', path: '/machines', icon: Cpu, description: 'Machine connectivity', roles: ['ADMIN', 'SUPER_ADMIN'], accent: '#e85d04', soft: '#fff0e5' },
  { label: 'Batch Management', path: '/batches', icon: Package, description: 'Production batches and basket records', accent: '#e85d04', soft: '#fff0e5' },
  { label: 'Process Monitoring', path: '/process', icon: Activity, description: 'Production process status', accent: '#e85d04', soft: '#fff0e5' },
  { label: 'Reports & Analytics', path: '/reports', icon: BarChart3, description: 'Production reports and analytics', accent: '#e85d04', soft: '#fff0e5' },
  { label: 'Digital Log Sheet', path: '/digital-dashboard', icon: FileSpreadsheet, description: 'Digital production records', accent: '#e85d04', soft: '#fff0e5' },
]

const statusColors = {
  completed: '#6a994e',
  active: '#e85d04',
  incomplete: '#ffba08',
}

function SectionHeading({ title, note, icon: Icon, action, compact = false }) {
  return (
    <div className={`rd-section-heading ${compact ? "rd-production-summary-heading" : ""}`}>
      <div className="flex min-w-0 items-center gap-3">
        <span className="rd-heading-icon"><Icon size={19} /></span>
        <div className="min-w-0">
          <h2>{title}</h2>
          {note && <p className="rd-section-note">{note}</p>}
        </div>
      </div>
      {action}
    </div>
  )
}

function MetricCard({ label, value, note, icon: Icon, tone, index }) {
  return (
    <article className={`rd-metric rd-tone-${tone}`}>
      <div className="flex items-start justify-between gap-3">
        <span className="rd-metric-icon"><Icon size={20} strokeWidth={1.9} /></span>
        <span className="rd-metric-index">{String(index).padStart(2, '0')}</span>
      </div>
      <div className="mt-5">
        <p className="rd-metric-label">{label}</p>
        <p className="rd-metric-value">{value ?? '—'}</p>
        <p className="rd-metric-note">{note}</p>
      </div>
    </article>
  )
}

function Panel({ title, subtitle, children, className = '' }) {
  return (
    <article className={`rd-panel ${className}`}>
      <div className="rd-panel-heading">
        <div>
          <h3>{title}</h3>
          {subtitle && <p>{subtitle}</p>}
        </div>
      </div>
      {children}
    </article>
  )
}

function EmptyChart({ message = 'No recorded data available for this period.' }) {
  return (
    <div className="rd-empty">
      <BarChart3 size={24} strokeWidth={1.5} />
      <span>{message}</span>
    </div>
  )
}

function StatusChart({ totals }) {
  const items = [
    { key: 'completed', label: 'Completed', value: Number(totals?.completed || 0), color: statusColors.completed },
    { key: 'active', label: 'Active', value: Number(totals?.active || 0), color: statusColors.active },
    { key: 'incomplete', label: 'Incomplete', value: Number(totals?.incomplete || 0), color: statusColors.incomplete },
  ]
  const total = items.reduce((sum, item) => sum + item.value, 0)

  if (!total) return <EmptyChart />

  return (
    <div className="rd-status-content">
      <div className="rd-status-total">
        <div>
          <span>Recorded baskets</span>
          <strong>{total}</strong>
        </div>
        <span className="rd-data-indicator"><CircleDot size={12} /> Period data</span>
      </div>
      <div className="rd-stacked-bar">
        {items.map(item => item.value > 0 && (
          <span key={item.key} style={{ width: `${item.value / total * 100}%`, background: item.color }} />
        ))}
      </div>
      <div className="rd-status-list">
        {items.map(item => (
          <div className="rd-status-row" key={item.key}>
            <span className="rd-status-name">
              <i style={{ background: item.color }} />
              {item.label}
            </span>
            <strong>{item.value}</strong>
            <span>{(item.value / total * 100).toFixed(1)}%</span>
          </div>
        ))}
      </div>
    </div>
  )
}

function TrendChart({ rows }) {
  if (!rows?.length) return <EmptyChart />

  const max = Math.max(1, ...rows.map(row => Number(row.baskets || 0)))

  return (
    <div className="rd-trend">
      <div className="rd-chart-grid">
        {[100, 75, 50, 25, 0].map(value => (
          <div className="rd-grid-line" key={value}>
            <span>{Math.round(max * value / 100)}</span>
            <i />
          </div>
        ))}
      </div>
      <div className="rd-bars">
        {rows.map((row, index) => {
          const baskets = Number(row.baskets || 0)
          const completed = Number(row.completed || 0)
          const height = baskets ? Math.max(4, baskets / max * 100) : 2
          const completedHeight = baskets ? completed / baskets * height : 0
          return (
            <div className="rd-bar-column" key={`${row.period}-${index}`}>
              <strong>{baskets}</strong>
              <div className="rd-bar-track">
                <div className="rd-bar-total" style={{ height: `${height}%` }}>
                  <span className="rd-bar-completed" style={{ height: `${completedHeight}%` }} />
                </div>
              </div>
              <span className="rd-bar-label">{row.period}</span>
            </div>
          )
        })}
      </div>
      <div className="rd-chart-legend">
        <span><i className="rd-legend-total" /> Total baskets</span>
        <span><i className="rd-legend-completed" /> Completed</span>
      </div>
    </div>
  )
}

function TankHistoryChart({ rows }) {
  const values = zones.map(zone => {
    const found = rows?.find(item => item.zone_id === zone.id)
    return { ...zone, visits: Number(found?.visits || 0), dwell: found?.avg_dwell_s }
  })
  const max = Math.max(1, ...values.map(item => item.visits))

  if (!values.some(item => item.visits > 0)) return <EmptyChart />

  return (
    <div className="rd-tank-history">
      {values.map(zone => (
        <div className="rd-tank-history-row" key={zone.id}>
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <span className="rd-zone-dot" style={{ background: zone.color }} />
              <div>
                <strong>{zone.id}</strong>
                <span>{zone.name}</span>
              </div>
            </div>
            <b>{zone.visits}</b>
          </div>
          <div className="rd-progress-track">
            <span style={{ width: `${zone.visits / max * 100}%`, background: zone.color }} />
          </div>
          <p>Average dwell: {zone.dwell == null ? 'Not available' : fmtDur(zone.dwell)}</p>
        </div>
      ))}
    </div>
  )
}

function ShiftChart({ rows }) {
  if (!rows?.length || !rows.some(row => Number(row.baskets || 0) > 0)) return <EmptyChart />

  const max = Math.max(1, ...rows.map(row => Number(row.baskets || 0)))
  const colors = ['#e85d04', '#f48c06', '#ffba08', '#c94b00', '#f48c06']

  return (
    <div className="rd-shift-list">
      {rows.map((row, index) => (
        <div className="rd-shift-row" key={`${row.shift}-${index}`}>
          <div className="flex items-center justify-between gap-3">
            <strong>{row.shift}</strong>
            <span>{row.baskets} baskets · {row.completed} completed</span>
          </div>
          <div className="rd-progress-track">
            <span style={{ width: `${Number(row.baskets || 0) / max * 100}%`, background: colors[index % colors.length] }} />
          </div>
        </div>
      ))}
    </div>
  )
}

export default function Dashboard() {
  const { user } = useAuth()
  const { connected } = useLive()

  const [st, err] = usePoll(signal => api('/api/stats', { signal }), 2000, [], 'dashboard:stats')
  const [rep, repErr] = usePoll(signal => api('/api/report?limit=8', { signal }), 5000, [], 'dashboard:report')
  const [connection, connectionErr] = usePoll(signal => api('/api/connection', { signal }), 5000, [], 'dashboard:connection')
  // Production analytics date filter (kaali-na backend kadaisi 7 naal edukkum)
  const [anFrom, setAnFrom] = useState('')   // From date
  const [anTo, setAnTo] = useState('')       // To date
  // select panna date-a mattum query-la serkkum
  const anQuery = new URLSearchParams({
    ...(anFrom && { date_from: anFrom }),
    ...(anTo && { date_to: anTo }),
  }).toString()
  // date maarina udane pudhu data edukkum
  const [analytics, analyticsErr] = usePoll(signal => api(`/api/reports/summary?${anQuery}`, { signal }), 15000, [anQuery], `dashboard:summary:${anQuery}`)
  const [globalProcess, globalProcessErr] = usePoll(
    signal => api('/api/global-live/runtime/process/status', { signal }),
    5000,
    [],
    'dashboard:global-process',
  )

  const role = user?.role
  const visibleCards = navigationCards.filter(
    item => !item.roles || item.roles.includes(role)
  )

  const byZone = st?.by_zone || {}
  const globalOccupancy = Array.isArray(globalProcess?.occupancy)
    ? globalProcess.occupancy
    : []
  const zoneValues = zones.map(zone => {
    const liveZone = globalOccupancy.find(item => item.zone_id === zone.id)
    return {
      ...zone,
      count: liveZone ? Number(liveZone.occupancy || 0) : Number(byZone[zone.id] || 0),
    }
  })
  const zoneTotal = zoneValues.reduce((sum, zone) => sum + zone.count, 0)
  const maxZone = Math.max(1, ...zoneValues.map(zone => zone.count))

  const cameras = connection?.cameras || []
  const machines = connection?.machines || []
  const onlineCameras = cameras.filter(c =>
    ['ONLINE', 'STREAMING'].includes(String(c.status).toUpperCase())
  ).length
  const onlineMachines = machines.filter(m =>
    String(m.status).toUpperCase() === 'ONLINE'
  ).length

  const totals = analytics?.totals
  const periodLabel = analytics?.date_from && analytics?.date_to
    ? `${analytics.date_from} to ${analytics.date_to}`
    : 'Last 7 days'

  return (
    <div id="rcpl-dashboard-typography" className="rd-dashboard">
      <style>{`
        .rcpl-app .rd-dashboard .rd-production-summary-heading {
          gap: 10px;
          margin-bottom: 14px;
        }
        .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-heading-icon {
          width: 36px !important;
          height: 36px !important;
          flex: 0 0 36px !important;
          border-radius: 11px !important;
        }
        .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-heading-icon svg {
          width: 17px;
          height: 17px;
        }
        .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-eyebrow {
          font-size: 11px !important;
          line-height: 1.3 !important;
        }
        .rcpl-app .rd-dashboard .rd-production-summary-heading h2 {
          font-size: 20px !important;
          line-height: 1.25 !important;
        }
        .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-section-note {
          font-size: 13px !important;
          line-height: 1.4 !important;
        }
        @media (max-width: 640px) {
          .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-heading-icon {
            width: 32px !important;
            height: 32px !important;
            flex-basis: 32px !important;
          }
          .rcpl-app .rd-dashboard .rd-production-summary-heading h2 {
            font-size: 18px !important;
          }
          .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-section-note {
            font-size: 12px !important;
          }
        }

      /* RCPL V11 - Production Summary heading alignment only */
      .rcpl-app .rd-dashboard .rd-production-summary-heading {
        display: flex !important;
        align-items: flex-start !important;
        justify-content: flex-start !important;
        width: 100%;
        gap: 10px !important;
        margin-bottom: 14px;
      }

      .rcpl-app .rd-dashboard .rd-production-summary-heading > div:first-child {
        display: flex !important;
        align-items: flex-start !important;
        justify-content: flex-start !important;
        gap: 11px !important;
        width: 100%;
        min-width: 0;
        text-align: left !important;
      }

      .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-heading-icon {
        flex: 0 0 34px !important;
        width: 34px !important;
        height: 34px !important;
        margin-top: 2px;
      }

      .rcpl-app .rd-dashboard .rd-production-summary-heading > div:first-child > div {
        display: flex !important;
        flex-direction: column !important;
        align-items: flex-start !important;
        justify-content: flex-start !important;
        flex: 1 1 auto;
        min-width: 0;
        text-align: left !important;
      }

      .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-eyebrow {
        width: 100%;
        margin: 0 0 2px 0 !important;
        font-size: 10px !important;
        line-height: 1.3 !important;
        text-align: left !important;
      }

      .rcpl-app .rd-dashboard .rd-production-summary-heading h2 {
        width: 100%;
        margin: 0 !important;
        font-size: 19px !important;
        line-height: 1.25 !important;
        text-align: left !important;
      }

      .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-section-note {
        width: 100%;
        margin: 3px 0 0 0 !important;
        font-size: 13px !important;
        line-height: 1.4 !important;
        text-align: left !important;
      }

      @media (max-width: 640px) {
        .rcpl-app .rd-dashboard .rd-production-summary-heading > div:first-child {
          gap: 9px !important;
        }

        .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-heading-icon {
          flex-basis: 32px !important;
          width: 32px !important;
          height: 32px !important;
        }

        .rcpl-app .rd-dashboard .rd-production-summary-heading h2 {
          font-size: 18px !important;
        }

        .rcpl-app .rd-dashboard .rd-production-summary-heading .rd-section-note {
          font-size: 12px !important;
        }
      }

        /* RCPL V11 - COMPLETE DASHBOARD TYPOGRAPHY REDESIGN */

        .rcpl-app .rd-dashboard,
        .rcpl-app .rd-dashboard * {
          font-family: Arial, sans-serif !important;
        }

        .rcpl-app .rd-dashboard {
          color: #312B1E;
          line-height: 1.5;
          -webkit-font-smoothing: antialiased;
          text-rendering: optimizeLegibility;
        }

        /* Main page header */
        .rcpl-app .rd-dashboard > header {
          padding: 20px 24px !important;
          margin-bottom: 22px !important;
          border-radius: 14px !important;
        }

        .rcpl-app .rd-dashboard > header h1 {
          font-size: 26px !important;
          font-weight: 700 !important;
          line-height: 1.25 !important;
          letter-spacing: -0.35px !important;
        }

        .rcpl-app .rd-dashboard > header p {
          font-size: 14px !important;
          line-height: 1.55 !important;
          margin-top: 6px !important;
        }

        .rcpl-app .rd-dashboard > header span {
          font-size: 12px !important;
          font-weight: 600 !important;
          line-height: 1.4 !important;
        }

        /* Section headings */
        .rcpl-app .rd-dashboard .rd-section-heading {
          display: flex;
          align-items: center !important;
          justify-content: space-between;
          gap: 14px !important;
          margin-bottom: 16px !important;
        }

        .rcpl-app .rd-dashboard .rd-section-heading > div:first-child {
          align-items: center !important;
          gap: 12px !important;
          min-width: 0;
        }

        .rcpl-app .rd-dashboard .rd-heading-icon {
          width: 38px !important;
          height: 38px !important;
          min-width: 38px !important;
          border-radius: 11px !important;
          display: inline-flex;
          align-items: center;
          justify-content: center;
        }

        .rcpl-app .rd-dashboard .rd-heading-icon svg {
          width: 19px;
          height: 19px;
        }

        .rcpl-app .rd-dashboard .rd-eyebrow {
          font-size: 11px !important;
          font-weight: 700 !important;
          line-height: 1.35 !important;
          letter-spacing: 0.055em !important;
          margin: 0 0 3px !important;
        }

        .rcpl-app .rd-dashboard .rd-section-heading h2 {
          font-size: 20px !important;
          font-weight: 700 !important;
          line-height: 1.3 !important;
          letter-spacing: -0.2px !important;
          margin: 0 !important;
          color: #312B1E !important;
        }

        .rcpl-app .rd-dashboard .rd-section-heading .rd-section-note,
        .rcpl-app .rd-dashboard .rd-section-heading p:not(.rd-eyebrow) {
          font-size: 13px !important;
          font-weight: 400 !important;
          line-height: 1.5 !important;
          margin-top: 4px !important;
          color: #6b6256 !important;
        }

        /* Metric cards */
        .rcpl-app .rd-dashboard .rd-metric {
          padding: 17px !important;
          border-radius: 14px !important;
          min-width: 0;
        }

        .rcpl-app .rd-dashboard .rd-metric-icon {
          width: 38px !important;
          height: 38px !important;
          display: inline-flex;
          align-items: center;
          justify-content: center;
        }

        .rcpl-app .rd-dashboard .rd-metric-index {
          font-size: 11px !important;
          font-weight: 700 !important;
        }

        .rcpl-app .rd-dashboard .rd-metric-label {
          font-size: 12px !important;
          font-weight: 700 !important;
          line-height: 1.4 !important;
          color: #62594d !important;
        }

        .rcpl-app .rd-dashboard .rd-metric-value {
          font-size: 29px !important;
          font-weight: 700 !important;
          line-height: 1.2 !important;
          letter-spacing: -0.4px !important;
          margin-top: 5px !important;
          color: #312B1E !important;
        }

        .rcpl-app .rd-dashboard .rd-metric-note {
          font-size: 12px !important;
          font-weight: 400 !important;
          line-height: 1.45 !important;
          margin-top: 5px !important;
          color: #7c7164 !important;
        }

        /* Panels and analytics */
        .rcpl-app .rd-dashboard .rd-panel {
          padding: 18px !important;
          border-radius: 14px !important;
        }

        .rcpl-app .rd-dashboard .rd-panel-heading {
          margin-bottom: 15px !important;
        }

        .rcpl-app .rd-dashboard .rd-panel-heading h3 {
          font-size: 17px !important;
          font-weight: 700 !important;
          line-height: 1.35 !important;
          color: #312B1E !important;
          letter-spacing: -0.1px !important;
        }

        .rcpl-app .rd-dashboard .rd-panel-heading p {
          font-size: 12px !important;
          font-weight: 400 !important;
          line-height: 1.5 !important;
          margin-top: 4px !important;
          color: #7c7164 !important;
        }

        /* Status, charts and tank information */
        .rcpl-app .rd-dashboard .rd-status-content,
        .rcpl-app .rd-dashboard .rd-status-list,
        .rcpl-app .rd-dashboard .rd-status-row,
        .rcpl-app .rd-dashboard .rd-tank-history-row,
        .rcpl-app .rd-dashboard .rd-shift-list,
        .rcpl-app .rd-dashboard .rd-shift-row {
          font-size: 13px !important;
          line-height: 1.5 !important;
        }

        .rcpl-app .rd-dashboard .rd-status-total {
          font-size: 25px !important;
          font-weight: 700 !important;
        }

        .rcpl-app .rd-dashboard .rd-status-name {
          font-size: 13px !important;
          font-weight: 600 !important;
        }

        .rcpl-app .rd-dashboard .rd-data-indicator {
          font-size: 11px !important;
          font-weight: 600 !important;
        }

        .rcpl-app .rd-dashboard .rd-grid-line > span,
        .rcpl-app .rd-dashboard .rd-bar-label,
        .rcpl-app .rd-dashboard .rd-chart-legend {
          font-size: 11px !important;
          line-height: 1.4 !important;
          font-weight: 600 !important;
        }

        .rcpl-app .rd-dashboard .rd-bar-column > strong {
          font-size: 12px !important;
          font-weight: 700 !important;
        }

        .rcpl-app .rd-dashboard .rd-tank-history-row {
          padding-top: 10px !important;
          padding-bottom: 10px !important;
        }

        .rcpl-app .rd-dashboard .rd-shift-row {
          padding-top: 8px !important;
          padding-bottom: 8px !important;
        }

        /* Period summary */
        .rcpl-app .rd-dashboard .rd-period-strip {
          gap: 12px !important;
          margin-top: 16px !important;
          padding: 16px !important;
          border-radius: 13px !important;
        }

        .rcpl-app .rd-dashboard .rd-period-strip span {
          font-size: 12px !important;
          line-height: 1.4 !important;
          font-weight: 600 !important;
        }

        .rcpl-app .rd-dashboard .rd-period-strip strong {
          font-size: 21px !important;
          line-height: 1.3 !important;
          font-weight: 700 !important;
        }

        /* Operational modules and connectivity */
        .rcpl-app .rd-dashboard .rd-module-card,
        .rcpl-app .rd-dashboard .rd-connect-card {
          padding: 15px !important;
          border-radius: 13px !important;
        }

        .rcpl-app .rd-dashboard .rd-module-content strong {
          font-size: 14px !important;
          font-weight: 700 !important;
          line-height: 1.4 !important;
        }

        .rcpl-app .rd-dashboard .rd-module-content small {
          font-size: 12px !important;
          font-weight: 400 !important;
          line-height: 1.5 !important;
          margin-top: 3px !important;
        }

        .rcpl-app .rd-dashboard .rd-connect-card small {
          font-size: 12px !important;
          font-weight: 600 !important;
          line-height: 1.4 !important;
        }

        .rcpl-app .rd-dashboard .rd-connect-card strong {
          font-size: 16px !important;
          font-weight: 700 !important;
          line-height: 1.35 !important;
        }

        .rcpl-app .rd-dashboard .rd-connect-caption {
          font-size: 11px !important;
          line-height: 1.4 !important;
        }

        /* Recent activity ReportTable */
        .rcpl-app .rd-dashboard table {
          font-family: Arial, sans-serif !important;
          min-width: 900px;
        }

        .rcpl-app .rd-dashboard table th {
          font-size: 12px !important;
          font-weight: 700 !important;
          line-height: 1.4 !important;
          padding: 12px 11px !important;
          white-space: nowrap;
        }

        .rcpl-app .rd-dashboard table td {
          font-size: 12px !important;
          font-weight: 500 !important;
          line-height: 1.45 !important;
          padding: 11px !important;
          vertical-align: middle;
        }

        .rcpl-app .rd-dashboard table td button {
          font-size: 12px !important;
        }

        /* Dashboard footer and controls */
        .rcpl-app .rd-dashboard button,
        .rcpl-app .rd-dashboard a {
          font-family: Arial, sans-serif !important;
        }

        .rcpl-app .rd-dashboard .rd-footer {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          justify-content: space-between;
          gap: 10px 18px;
          padding: 14px 2px 4px !important;
        }

        .rcpl-app .rd-dashboard .rd-footer span {
          font-size: 12px !important;
          line-height: 1.45 !important;
          font-weight: 500 !important;
        }

        /* Tablet */
        @media (max-width: 900px) {
          .rcpl-app .rd-dashboard > header {
            padding: 18px !important;
          }

          .rcpl-app .rd-dashboard > header h1 {
            font-size: 23px !important;
          }

          .rcpl-app .rd-dashboard .rd-metric {
            padding: 15px !important;
          }

          .rcpl-app .rd-dashboard .rd-metric-value {
            font-size: 27px !important;
          }
        }

        /* Mobile */
        @media (max-width: 640px) {
          .rcpl-app .rd-dashboard > header {
            padding: 16px !important;
            margin-bottom: 18px !important;
          }

          .rcpl-app .rd-dashboard > header h1 {
            font-size: 21px !important;
          }

          .rcpl-app .rd-dashboard > header p {
            font-size: 13px !important;
          }

          .rcpl-app .rd-dashboard .rd-section-heading {
            align-items: flex-start !important;
            gap: 10px !important;
            margin-bottom: 13px !important;
          }

          .rcpl-app .rd-dashboard .rd-heading-icon {
            width: 34px !important;
            height: 34px !important;
            min-width: 34px !important;
          }

          .rcpl-app .rd-dashboard .rd-section-heading h2 {
            font-size: 18px !important;
          }

          .rcpl-app .rd-dashboard .rd-section-heading .rd-section-note,
          .rcpl-app .rd-dashboard .rd-section-heading p:not(.rd-eyebrow) {
            font-size: 12px !important;
          }

          .rcpl-app .rd-dashboard .rd-metric {
            padding: 13px !important;
          }

          .rcpl-app .rd-dashboard .rd-metric-value {
            font-size: 25px !important;
          }

          .rcpl-app .rd-dashboard .rd-metric-note {
            font-size: 11px !important;
          }

          .rcpl-app .rd-dashboard .rd-panel {
            padding: 14px !important;
          }

          .rcpl-app .rd-dashboard .rd-panel-heading h3 {
            font-size: 16px !important;
          }

          .rcpl-app .rd-dashboard .rd-panel-heading p {
            font-size: 11px !important;
          }

          .rcpl-app .rd-dashboard .rd-period-strip {
            padding: 13px !important;
          }

          .rcpl-app .rd-dashboard .rd-period-strip strong {
            font-size: 18px !important;
          }

          .rcpl-app .rd-dashboard .rd-module-card,
          .rcpl-app .rd-dashboard .rd-connect-card {
            padding: 12px !important;
          }

          .rcpl-app .rd-dashboard .rd-module-content strong {
            font-size: 13px !important;
          }

          .rcpl-app .rd-dashboard .rd-module-content small {
            font-size: 11px !important;
          }

          .rcpl-app .rd-dashboard .rd-footer {
            align-items: flex-start;
            flex-direction: column;
          }
        }

        /* END RCPL V11 COMPLETE DASHBOARD TYPOGRAPHY REDESIGN */

        /* RCPL V11 - DASHBOARD FINAL SPECIFICITY TYPOGRAPHY */
        #rcpl-dashboard-typography,
        #rcpl-dashboard-typography *,
        #rcpl-dashboard-typography *::before,
        #rcpl-dashboard-typography *::after {
          font-family: Arial, sans-serif !important;
          box-sizing: border-box;
        }

        #rcpl-dashboard-typography {
          width: 100%;
          color: #312B1E;
          font-size: 14px !important;
          line-height: 1.5 !important;
          -webkit-font-smoothing: antialiased;
          text-rendering: optimizeLegibility;
        }

        #rcpl-dashboard-typography > header {
          margin-bottom: 24px !important;
          border-radius: 16px !important;
          padding: 20px 24px !important;
        }

        #rcpl-dashboard-typography > header h1 {
          font-size: 25px !important;
          font-weight: 700 !important;
          line-height: 1.25 !important;
          letter-spacing: -0.35px !important;
        }

        #rcpl-dashboard-typography > header p {
          margin-top: 7px !important;
          font-size: 14px !important;
          line-height: 1.55 !important;
        }

        #rcpl-dashboard-typography > .rd-section {
          margin-bottom: 28px !important;
        }

        #rcpl-dashboard-typography .rd-section-heading {
          display: flex !important;
          align-items: center !important;
          justify-content: space-between !important;
          gap: 16px !important;
          margin-bottom: 16px !important;
        }

        #rcpl-dashboard-typography .rd-section-heading h2 {
          color: #312B1E !important;
          font-size: 20px !important;
          font-weight: 700 !important;
          line-height: 1.3 !important;
          letter-spacing: -0.2px !important;
        }

        #rcpl-dashboard-typography .rd-eyebrow {
          color: #7C6B51 !important;
          font-size: 11px !important;
          font-weight: 700 !important;
          line-height: 1.4 !important;
          letter-spacing: 0.08em !important;
        }

        #rcpl-dashboard-typography .rd-section-note {
          margin-top: 4px !important;
          color: #7C6B51 !important;
          font-size: 13px !important;
          line-height: 1.5 !important;
        }

        #rcpl-dashboard-typography .rd-heading-icon {
          display: inline-flex !important;
          width: 38px !important;
          height: 38px !important;
          flex: 0 0 38px !important;
          align-items: center !important;
          justify-content: center !important;
          border-radius: 11px !important;
          background: #FFF0E8 !important;
          color: #FC5C02 !important;
        }

        #rcpl-dashboard-typography .rd-metrics-grid {
          gap: 14px !important;
        }

        #rcpl-dashboard-typography .rd-metric,
        #rcpl-dashboard-typography .rd-panel,
        #rcpl-dashboard-typography .rd-tank-overview,
        #rcpl-dashboard-typography .rd-module-card,
        #rcpl-dashboard-typography .rd-connect-card,
        #rcpl-dashboard-typography .rd-table-panel {
          border-radius: 15px !important;
        }

        #rcpl-dashboard-typography .rd-metric {
          padding: 17px !important;
        }

        #rcpl-dashboard-typography .rd-metric-label {
          font-size: 12px !important;
          font-weight: 600 !important;
          line-height: 1.45 !important;
        }

        #rcpl-dashboard-typography .rd-metric-value {
          font-size: 29px !important;
          font-weight: 700 !important;
          line-height: 1.2 !important;
          letter-spacing: -0.5px !important;
        }

        #rcpl-dashboard-typography .rd-metric-note {
          font-size: 11px !important;
          line-height: 1.45 !important;
        }

        #rcpl-dashboard-typography .rd-tank-overview,
        #rcpl-dashboard-typography .rd-panel,
        #rcpl-dashboard-typography .rd-table-panel {
          padding: 18px !important;
        }

        #rcpl-dashboard-typography .rd-tank-total {
          font-size: 30px !important;
          font-weight: 700 !important;
          line-height: 1.2 !important;
        }

        #rcpl-dashboard-typography .rd-tank-zone,
        #rcpl-dashboard-typography .rd-process-step,
        #rcpl-dashboard-typography .rd-status-row,
        #rcpl-dashboard-typography .rd-shift-row {
          font-size: 13px !important;
          line-height: 1.5 !important;
        }

        #rcpl-dashboard-typography .rd-panel-heading {
          gap: 12px !important;
          margin-bottom: 14px !important;
        }

        #rcpl-dashboard-typography .rd-panel-heading h3 {
          color: #312B1E !important;
          font-size: 16px !important;
          font-weight: 700 !important;
          line-height: 1.35 !important;
        }

        #rcpl-dashboard-typography .rd-panel-heading p {
          margin-top: 4px !important;
          color: #7C6B51 !important;
          font-size: 12px !important;
          line-height: 1.5 !important;
        }

        #rcpl-dashboard-typography .rd-analytics-grid {
          gap: 16px !important;
        }

        #rcpl-dashboard-typography .rd-period-strip {
          gap: 12px !important;
          padding: 14px 16px !important;
        }

        #rcpl-dashboard-typography .rd-period-strip strong {
          font-size: 22px !important;
          font-weight: 700 !important;
          line-height: 1.25 !important;
        }

        #rcpl-dashboard-typography .rd-period-strip span,
        #rcpl-dashboard-typography .rd-period-strip p {
          font-size: 12px !important;
          line-height: 1.45 !important;
        }

        #rcpl-dashboard-typography .rd-module-grid,
        #rcpl-dashboard-typography .rd-connectivity-grid {
          gap: 14px !important;
        }

        #rcpl-dashboard-typography .rd-module-card {
          padding: 16px !important;
        }

        #rcpl-dashboard-typography .rd-module-card h3,
        #rcpl-dashboard-typography .rd-module-content h3 {
          font-size: 14px !important;
          font-weight: 700 !important;
          line-height: 1.4 !important;
        }

        #rcpl-dashboard-typography .rd-module-card p,
        #rcpl-dashboard-typography .rd-module-content p {
          font-size: 12px !important;
          line-height: 1.55 !important;
        }

        #rcpl-dashboard-typography .rd-connect-card {
          padding: 15px !important;
        }

        #rcpl-dashboard-typography .rd-connect-card h3 {
          font-size: 14px !important;
          font-weight: 700 !important;
          line-height: 1.4 !important;
        }

        #rcpl-dashboard-typography .rd-connect-card p,
        #rcpl-dashboard-typography .rd-connect-card span {
          font-size: 12px !important;
          line-height: 1.5 !important;
        }

        #rcpl-dashboard-typography .rd-activity-section {
          margin-top: 26px !important;
        }

        #rcpl-dashboard-typography .rd-table-panel {
          overflow-x: auto !important;
        }

        #rcpl-dashboard-typography .rd-table-panel table {
          min-width: 680px;
          border-collapse: separate !important;
          border-spacing: 0 !important;
        }

        #rcpl-dashboard-typography .rd-table-panel th {
          padding: 12px 13px !important;
          color: #7C6B51 !important;
          font-size: 11px !important;
          font-weight: 700 !important;
          line-height: 1.4 !important;
          letter-spacing: 0.04em !important;
        }

        #rcpl-dashboard-typography .rd-table-panel td {
          padding: 13px !important;
          color: #312B1E !important;
          font-size: 12px !important;
          line-height: 1.5 !important;
        }

        #rcpl-dashboard-typography button,
        #rcpl-dashboard-typography a,
        #rcpl-dashboard-typography input,
        #rcpl-dashboard-typography select {
          font-family: Arial, sans-serif !important;
          line-height: 1.4 !important;
        }

        #rcpl-dashboard-typography .rd-footer {
          margin-top: 22px !important;
          font-size: 11px !important;
          line-height: 1.5 !important;
        }

        @media (max-width: 900px) {
          #rcpl-dashboard-typography > header {
            padding: 18px !important;
          }

          #rcpl-dashboard-typography .rd-section-heading h2 {
            font-size: 19px !important;
          }

          #rcpl-dashboard-typography .rd-metric {
            padding: 14px !important;
          }
        }

        @media (max-width: 640px) {
          #rcpl-dashboard-typography > header {
            margin-bottom: 18px !important;
            padding: 16px !important;
          }

          #rcpl-dashboard-typography > header h1 {
            font-size: 21px !important;
          }

          #rcpl-dashboard-typography > header p {
            font-size: 12px !important;
          }

          #rcpl-dashboard-typography > .rd-section {
            margin-bottom: 22px !important;
          }

          #rcpl-dashboard-typography .rd-section-heading {
            align-items: flex-start !important;
            gap: 10px !important;
          }

          #rcpl-dashboard-typography .rd-section-heading h2 {
            font-size: 18px !important;
          }

          #rcpl-dashboard-typography .rd-section-note {
            font-size: 12px !important;
          }

          #rcpl-dashboard-typography .rd-metric-value {
            font-size: 23px !important;
          }

          #rcpl-dashboard-typography .rd-panel,
          #rcpl-dashboard-typography .rd-tank-overview,
          #rcpl-dashboard-typography .rd-table-panel {
            padding: 14px !important;
          }

          #rcpl-dashboard-typography .rd-panel-heading h3 {
            font-size: 15px !important;
          }

          #rcpl-dashboard-typography .rd-period-strip strong {
            font-size: 19px !important;
          }
        }
        /* END RCPL V11 - DASHBOARD FINAL SPECIFICITY TYPOGRAPHY */
      `}</style>
      <PageHeader

        title="Production Overview"
        subtitle="Monitor impregnation operations, basket movement and production performance."
      >
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="rounded-lg border border-white/15 bg-white/10 px-3 py-2 text-slate-100">
            <CalendarDays size={13} className="mr-1 inline" /> Live operational dashboard
          </span>
          <span className={`rounded-lg border border-white/15 px-3 py-2 ${connected ? 'bg-emerald-500/15 text-emerald-200' : 'bg-amber-500/15 text-amber-200'}`}>
            <i className="mr-1 inline-block h-2 w-2 rounded-full bg-current" />
            {connected ? 'Live connection active' : 'Reconnecting'}
          </span>
          <span className="rounded-lg border border-white/15 bg-white/10 px-3 py-2 text-slate-100">
            Account role · {role || 'Loading'}
          </span>
        </div>
      </PageHeader>

      {err && <Banner kind="error">Production statistics unavailable: {err}</Banner>}
      {globalProcessErr && <Banner kind="error">Global LIVE process data unavailable: {globalProcessErr}</Banner>}

      <section className="rd-section">
        <SectionHeading
          title="Production summary"
          note="All recorded batches and baskets from RCPL production data"
          icon={TrendingUp}
          compact
        />
        <div className="rd-metrics-grid">
          <MetricCard label="Total batches" value={st ? st.batches : '—'} note="Recorded production batches" icon={Boxes} tone="orange" index={1} />
          <MetricCard label="Total baskets" value={st ? st.total : '—'} note="All recorded basket records" icon={Package} tone="teal" index={2} />
          <MetricCard
            label="Active baskets"
            value={globalProcess?.active_baskets_count ?? (st ? st.active : '—')}
            note="Currently in process"
            icon={Activity}
            tone="blue"
            index={3}
          />
          <MetricCard label="Completed baskets" value={st ? st.completed : '—'} note="Completed production records" icon={CheckCircle2} tone="green" index={4} />
          <MetricCard label="Average duration" value={st ? fmtDur(st.avg_duration_s) : '—'} note="Completed records with duration" icon={Clock3} tone="purple" index={5} />
          <MetricCard label="Incomplete baskets" value={st ? st.incomplete : '—'} note="Recorded incomplete status" icon={Gauge} tone="rose" index={6} />
        </div>
      </section>

      <section className="rd-section">
        <SectionHeading
          title="Current tank occupancy"
          note="Current active basket positions from live RCPL statistics"
          icon={Droplets}
        />
        <div className="rd-tank-overview">
          <div className="rd-tank-total">
            <span className="rd-tank-total-icon"><Droplets size={21} /></span>
            <p>Current tank baskets</p>
            <strong>{st ? zoneTotal : '—'}</strong>
            <span>Across 7 process zones</span>
            <div className="rd-tank-total-decoration" />
          </div>
          <div className="rd-tank-zones">
            {zoneValues.map(zone => (
              <div className="rd-tank-zone" key={zone.id}>
                <div className="rd-tank-zone-head">
                  <span><i style={{ background: zone.color }} /> <b>{zone.id}</b> {zone.name}</span>
                  <strong>{st ? zone.count : '—'}</strong>
                </div>
                <div className="rd-progress-track rd-zone-track">
                  <span style={{ width: `${st ? zone.count / maxZone * 100 : 0}%`, background: zone.color }} />
                </div>
              </div>
            ))}
          </div>
          <div className="rd-process-flow">
            {zones.map((zone, index) => (
              <div className="rd-process-step" key={zone.id}>
                <span style={{ background: zone.color }}>{zone.id}</span>
                <small>{zone.name}</small>
                {index < zones.length - 1 && <i />}
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="rd-section">
        <SectionHeading
          title="Production analytics"
          note={`Historical production records · ${periodLabel}`}
          icon={BarChart3}
        />
        {/* Date filter: From / To */}
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 12 }}>
          <label>From <input type="date" value={anFrom} onChange={e => setAnFrom(e.target.value)} /></label>
          <label>To <input type="date" value={anTo} onChange={e => setAnTo(e.target.value)} /></label>
        </div>
        {analyticsErr && <Banner kind="error">Production analytics unavailable: {analyticsErr}</Banner>}
        <div className="rd-analytics-grid">
          <Panel title="Production trend" subtitle="Daily basket count and completed baskets" className="rd-trend-panel">
            <TrendChart rows={analytics?.series || []} />
          </Panel>
          <Panel title="Production status" subtitle="Basket status distribution for selected period" className="rd-status-panel">
            <StatusChart totals={totals} />
          </Panel>
          <Panel title="Tank-wise historical visits" subtitle="Recorded tank visits and average dwell duration">
            <TankHistoryChart rows={analytics?.zones || []} />
          </Panel>
          <Panel title="Shift-wise production" subtitle="Recorded baskets by production shift">
            <ShiftChart rows={analytics?.shifts || []} />
          </Panel>
        </div>
        {totals && (
          <div className="rd-period-strip">
            <div><span>Period baskets</span><strong>{totals.baskets}</strong></div>
            <div><span>Global LIVE active baskets</span><strong>{globalProcess?.active_baskets_count ?? '—'}</strong></div>
            <div><span>Period average duration</span><strong>{fmtDur(totals.avg_duration_s)}</strong></div>
          </div>
        )}
      </section>

      <section className="rd-section">
        <SectionHeading
          title="Operational modules"
          note="Quick access to the main RCPL application areas"
          icon={Layers3}
        />
        <div className="rd-module-grid">
          {visibleCards.map(item => {
            const Icon = item.icon
            return (
              <Link key={item.path} to={item.path} className="rd-module-card" style={{ '--module-accent': item.accent, '--module-soft': item.soft }}>
                <span className="rd-module-icon"><Icon size={21} /></span>
                <span className="rd-module-content">
                  <strong>{item.label}</strong>
                  <small>{item.description}</small>
                </span>
                <span className="rd-module-arrow"><ArrowUpRight size={17} /></span>
              </Link>
            )
          })}
        </div>
      </section>

      {connectionErr && <Banner kind="error">Connection status unavailable: {connectionErr}</Banner>}
      <section className="rd-section">
        <SectionHeading
          title="System connectivity"
          note="Device and service status reported by the connection API"
          icon={Wifi}
        />
        <div className="rd-connectivity-grid">
          <div className="rd-connect-card">
            <span className="rd-connect-icon rd-connect-orange"><Activity size={19} /></span>
            <div><small>Backend API</small><strong>{connection?.backend?.status || '—'}</strong></div>
            <span className="rd-connect-caption">Service status</span>
          </div>
          <div className="rd-connect-card">
            <span className="rd-connect-icon rd-connect-blue"><Database size={19} /></span>
            <div><small>Database</small><strong>{connection?.database?.status || '—'}</strong></div>
            <span className="rd-connect-caption">Storage status</span>
          </div>
          <div className="rd-connect-card">
            <span className="rd-connect-icon rd-connect-teal"><Camera size={19} /></span>
            <div><small>Cameras online</small><strong>{connection ? `${onlineCameras} / ${cameras.length}` : '—'}</strong></div>
            <span className="rd-connect-caption">Connected cameras</span>
          </div>
          <div className="rd-connect-card">
            <span className="rd-connect-icon rd-connect-purple"><Cpu size={19} /></span>
            <div><small>Machines online</small><strong>{connection ? `${onlineMachines} / ${machines.length}` : '—'}</strong></div>
            <span className="rd-connect-caption">Connected machines</span>
          </div>
        </div>
      </section>

      {repErr && <Banner kind="error">Recent activity unavailable: {repErr}</Banner>}
      <section className="rd-section rd-activity-section">
        <SectionHeading
          title="Recent production activity"
          note="Latest recorded basket and tank events"
          icon={Activity}
          action={<span className="rd-record-count">Latest 8 records</span>}
        />
        <div className="rd-table-panel">
          <ReportTable rows={rep?.rows || []} empty="No production records available yet." />
        </div>
      </section>

      <footer className="rd-footer">
        <span><ShieldCheck size={15} /> Production values are loaded from RCPL APIs</span>
        <span><Clock3 size={14} /> Automatic refresh enabled</span>
      </footer>
    </div>
  )
}
