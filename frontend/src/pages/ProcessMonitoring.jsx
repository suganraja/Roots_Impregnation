import { useEffect, useMemo, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  BellRing,
  Camera,
  CheckCircle,
  ChevronDown,
  ChevronRight,
  Clock,
  Cylinder,
  Download,
  Droplets,
  Eye,
  History,
  Layers,
  Package,
  PackageCheck,
  PackageSearch,
  RadioTower,
  RefreshCw,
  Route,
  Search,
  ShieldAlert,
} from 'lucide-react'
import { api, fmtDur, useLive, usePoll, ZONE_NAMES } from '../api.jsx'
import { ZONE_DEFINITIONS } from '../assets/zones/index.js'
import { formatIST, parseTimestamp } from '../time.js'
import { Banner, StatusBadge } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import TankWaterMonitoring from '../components/TankWaterMonitoring.jsx'
import { BasketDetailsModal } from './Batches.jsx'

function calcElapsedSeconds(startIso, endIso = null, nowMs = Date.now()) {
  const start = startIso ? parseTimestamp(startIso) : null
  if (!start) return null
  const end = endIso ? parseTimestamp(endIso) : new Date(nowMs)
  if (!end) return null
  return Math.max(0, Math.round((end.getTime() - start.getTime()) / 1000))
}

function downloadTimelineCsv(rows) {
  const headers = [
    'Basket ID',
    'Batch ID',
    'Tank',
    'Entry',
    'Exit',
    'Actual Dwell Duration',
    'Transit Duration',
    'Event',
    'Process Status',
  ]
  const escapeCell = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`
  const csvLines = [
    headers.map(escapeCell).join(','),
    ...rows.map((r) => [
      r.basket_id || '—',
      r.batch_id && r.batch_id !== '—' ? r.batch_id : 'Unassigned',
      r.tank_name || r.zone_id,
      r.entry_at || '—',
      r.exit_at || 'In Progress',
      r.actual_s != null ? fmtDur(r.actual_s) : '—',
      r.transit_s != null ? fmtDur(r.transit_s) : '—',
      r.is_active ? 'ZONE_ENTER' : 'ZONE_EXIT',
      r.status || '—',
    ].map(escapeCell).join(',')),
  ]
  const blob = new Blob([csvLines.join('\r\n')], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `RCPL_Process_History_${new Date().toISOString().slice(0, 10)}.csv`
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

function combinedBasketStatus(basket) {
  if (basket.review_required || basket.tracking_status === 'IDENTITY_HOLD') return 'IDENTITY_HOLD'
  if (basket.tracking_status === 'LIFO_HOLD') return 'LIFO_HOLD'
  if (basket.tracking_status === 'TRACKING_LOST') return 'TRACKING_LOST'
  if (!basket.current_zone && basket.status === 'ACTIVE') return 'BETWEEN_ZONES'
  return basket.status || 'ACTIVE'
}

function normalizeAlertSeverity(severity) {
  const s = String(severity || '').toUpperCase()
  if (s === 'CRITICAL' || s === 'ERROR') return 'CRITICAL'
  if (s === 'WARNING' || s === 'WARN') return 'WARNING'
  return 'WARNING'
}

function BasketStatusPill({ status }) {
  const map = {
    ACTIVE: {
      label: 'ACTIVE',
      cls: 'border-[#16845B]/25 bg-[#16845B]/10 text-[#16845B]',
    },
    IDENTITY_HOLD: {
      label: 'IDENTITY HOLD',
      cls: 'border-[#D99522]/30 bg-[#D99522]/12 text-[#9A6700]',
    },
    LIFO_HOLD: {
      label: 'LIFO HOLD',
      cls: 'border-[#DC4545]/30 bg-[#DC4545]/10 text-[#DC4545]',
    },
    TRACKING_LOST: {
      label: 'TRACKING LOST',
      cls: 'border-[#DC4545]/30 bg-[#DC4545]/10 text-[#DC4545]',
    },
    BETWEEN_ZONES: {
      label: 'BETWEEN ZONES',
      cls: 'border-sky-300/70 bg-sky-50 text-sky-700',
    },
  }
  const style = map[status] || {
    label: String(status || 'UNKNOWN').replaceAll('_', ' '),
    cls: 'border-[#E2E8F0] bg-slate-100 text-[#64748B]',
  }
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold tracking-wide ${style.cls}`}>
      {style.label}
    </span>
  )
}

function AlertSeverityBadge({ severity }) {
  const norm = normalizeAlertSeverity(severity)
  if (norm === 'CRITICAL') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-[#DC4545]/30 bg-[#DC4545]/10 px-2.5 py-0.5 text-[11px] font-semibold text-[#DC4545]">
        <AlertTriangle size={12} strokeWidth={2} />
        CRITICAL
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-[#D99522]/30 bg-[#D99522]/12 px-2.5 py-0.5 text-[11px] font-semibold text-[#9A6700]">
      <AlertTriangle size={12} strokeWidth={2} />
      WARNING
    </span>
  )
}

const TANK_STATE_STYLES = {
  Available: {
    badge: 'border-[#16845B]/25 bg-[#16845B]/10 text-[#16845B]',
    bar: 'bg-[#16845B]',
    cardTint: 'border-[#E2E8F0] bg-[#FFFFFF]',
  },
  Occupied: {
    badge: 'border-sky-300/70 bg-sky-50 text-sky-700',
    bar: 'bg-sky-600',
    cardTint: 'border-sky-200/80 bg-[#FFFFFF]',
  },
  Full: {
    badge: 'border-[#E87924]/30 bg-[#E87924]/10 text-[#C25E12]',
    bar: 'bg-[#E87924]',
    cardTint: 'border-[#E87924]/35 bg-[#FFFFFF]',
  },
  Offline: {
    badge: 'border-[#DC4545]/30 bg-[#DC4545]/10 text-[#DC4545]',
    bar: 'bg-[#DC4545]',
    cardTint: 'border-[#DC4545]/30 bg-[#FFFFFF]',
  },
  'Data Unavailable': {
    badge: 'border-[#E2E8F0] bg-slate-100 text-[#64748B]',
    bar: 'bg-slate-400',
    cardTint: 'border-[#E2E8F0] bg-[#FFFFFF]',
  },
}

export default function ProcessMonitoring() {
  const { connected } = useLive()
  const [nowMs, setNowMs] = useState(() => Date.now())
  const [refreshing, setRefreshing] = useState(false)
  const [lastUpdatedMs, setLastUpdatedMs] = useState(() => Date.now())
  const [selectedBasketId, setSelectedBasketId] = useState(null)
  const [expandedTankId, setExpandedTankId] = useState(null)
  const [basketSearch, setBasketSearch] = useState('')
  const [showAllAlerts, setShowAllAlerts] = useState(false)

  // Collapsible secondary sections (collapsed by default)
  const [waterExpanded, setWaterExpanded] = useState(false)
  const [historyExpanded, setHistoryExpanded] = useState(false)
  const [sequenceExpanded, setSequenceExpanded] = useState(false)

  // History filters (used when Process History is expanded)
  const [tlSearch, setTlSearch] = useState('')
  const [tlZone, setTlZone] = useState('')
  const [tlStatus, setTlStatus] = useState('')

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])

  const [globalStatus, globalStatusError, refreshStatus] = usePoll(
    (signal) => api('/api/global-live/runtime/process/status', { signal }),
    4000,
    [],
    'process:global-status',
  )
  const [globalBaskets, globalBasketsError, refreshBaskets] = usePoll(
    (signal) => api('/api/global-live/runtime/baskets', { signal }),
    4000,
    [],
    'process:global-baskets',
  )
  const [runtimeCams, runtimeCamsError, refreshCams] = usePoll(
    (signal) => api('/api/global-live/runtime/cameras', { signal }),
    5000,
    [],
    'process:runtime-cams',
  )
  const [alertsPayload, alertsError, refreshAlerts] = usePoll(
    (signal) => api('/api/global-live/runtime/alerts?limit=100', { signal }),
    5000,
    [],
    'process:alerts',
  )
  const [waterStatusPayload] = usePoll(
    (signal) => api('/api/global-live/water/status', { signal }),
    15000,
    [],
    'process:water-status-summary',
  )

  // Lazy-loaded secondary data (only polled when expanded)
  const [waterHistoryPayload] = usePoll(
    (signal) => (waterExpanded ? api('/api/global-live/water/history?limit=20', { signal }) : Promise.resolve(null)),
    15000,
    [waterExpanded],
    `process:water-history:${waterExpanded}`,
  )
  const [durationPayload, durationError, refreshDuration] = usePoll(
    (signal) => (historyExpanded
      ? api('/api/master-dashboard/tank-duration-monitoring?page=1&page_size=200&sort_by=entry_time&sort_dir=asc', { signal })
      : api('/api/master-dashboard/tank-duration-monitoring?page=1&page_size=1&sort_by=entry_time&sort_dir=desc', { signal })),
    10000,
    [historyExpanded],
    `process:duration:${historyExpanded}`,
  )
  const [globalCameras] = usePoll(
    (signal) => (sequenceExpanded ? api('/api/global-live/cameras', { signal }) : Promise.resolve(null)),
    30000,
    [sequenceExpanded],
    `process:global-cameras:${sequenceExpanded}`,
  )

  useEffect(() => {
    if (globalStatus || globalBaskets || alertsPayload) {
      setLastUpdatedMs(Date.now())
    }
  }, [globalStatus, globalBaskets, alertsPayload])

  const refreshAll = async () => {
    setRefreshing(true)
    try {
      await Promise.allSettled([
        Promise.resolve(refreshStatus?.()),
        Promise.resolve(refreshBaskets?.()),
        Promise.resolve(refreshCams?.()),
        Promise.resolve(refreshAlerts?.()),
        historyExpanded ? Promise.resolve(refreshDuration?.()) : Promise.resolve(),
      ])
      setLastUpdatedMs(Date.now())
    } finally {
      setTimeout(() => setRefreshing(false), 300)
    }
  }

  const camStatusById = useMemo(() => {
    const list = Array.isArray(runtimeCams) ? runtimeCams : (runtimeCams?.cameras || [])
    return Object.fromEntries(list.map((c) => [c.camera_id, c.status || c.connection_status || 'UNKNOWN']))
  }, [runtimeCams])

  // Section C: Active Basket Monitoring
  const activeBaskets = useMemo(() => {
    const list = Array.isArray(globalBaskets) ? globalBaskets : []
    const term = basketSearch.trim().toLowerCase()
    return list
      .filter((b) => b.status !== 'COMPLETED')
      .filter((b) => !term || [b.basket_id, b.batch_id, b.current_zone].some((v) => String(v || '').toLowerCase().includes(term)))
  }, [globalBaskets, basketSearch])

  // Section D: Alerts Summary & Unresolved Exceptions (backed by consistent backend aggregation when present)
  const allAlerts = useMemo(
    () => (Array.isArray(alertsPayload) ? alertsPayload : (alertsPayload?.items || [])),
    [alertsPayload],
  )
  const unresolvedAlerts = useMemo(
    () => allAlerts.filter((a) => !a.resolved && !a.is_historical && !['RESOLVED', 'HISTORICAL'].includes(String(a.status || '').toUpperCase())),
    [allAlerts],
  )
  const alertSummary = useMemo(() => {
    if (alertsPayload && !Array.isArray(alertsPayload) && alertsPayload.summary) {
      return {
        critical: Number(alertsPayload.summary.critical || 0),
        warning: Number(alertsPayload.summary.warning || 0),
        active: Number(alertsPayload.summary.active ?? unresolvedAlerts.length),
      }
    }
    const critical = unresolvedAlerts.filter((a) => normalizeAlertSeverity(a.severity) === 'CRITICAL').length
    const warning = unresolvedAlerts.filter((a) => normalizeAlertSeverity(a.severity) === 'WARNING').length
    return { critical, warning, active: unresolvedAlerts.length }
  }, [alertsPayload, unresolvedAlerts])

  const visibleAlerts = showAllAlerts ? allAlerts : unresolvedAlerts.slice(0, 5)

  // Secondary A: Water summary (distinguishes Not Configured from Verified Normal)
  const waterItems = useMemo(
    () => (waterStatusPayload?.items || []).filter((r) => ['Z1', 'Z4', 'Z5', 'Z6', 'Z7'].includes(r.zone_id)),
    [waterStatusPayload],
  )
  const waterConfiguredCount = useMemo(
    () => waterItems.filter((w) => w.replacement_duration_s != null && Number(w.replacement_duration_s) > 0).length,
    [waterItems],
  )
  const waterOverdueCount = useMemo(
    () => waterItems.filter(
      (w) => w.replacement_duration_s != null && String(w.state || w.status || '').toUpperCase() === 'OVERDUE',
    ).length,
    [waterItems],
  )
  const waterOverallStatus = useMemo(() => {
    if (waterOverdueCount > 0) return { label: 'Attention Required', tone: 'text-[#DC4545] bg-[#DC4545]/10 border-[#DC4545]/25' }
    if (waterItems.length === 0 || waterConfiguredCount === 0) {
      return { label: 'Not Configured', tone: 'text-[#64748B] bg-slate-100 border-[#E2E8F0]' }
    }
    if (waterConfiguredCount < waterItems.length) {
      return { label: 'Partially Configured', tone: 'text-[#9A6700] bg-[#D99522]/12 border-[#D99522]/30' }
    }
    return { label: 'Verified Normal', tone: 'text-[#16845B] bg-[#16845B]/10 border-[#16845B]/25' }
  }, [waterOverdueCount, waterItems.length, waterConfiguredCount])

  const waterHistory = waterHistoryPayload?.items || (Array.isArray(waterHistoryPayload) ? waterHistoryPayload : [])

  // Secondary B: Process History (with Transit Duration)
  const historyRows = useMemo(() => {
    if (!historyExpanded) return []
    const raw = durationPayload?.items || []
    const byBasket = new Map()
    for (const r of raw) {
      if (!byBasket.has(r.basket_id)) byBasket.set(r.basket_id, [])
      byBasket.get(r.basket_id).push(r)
    }
    const enriched = []
    for (const visits of byBasket.values()) {
      visits.sort((a, b) => String(a.entry_at_iso || '').localeCompare(String(b.entry_at_iso || '')))
      for (let i = 0; i < visits.length; i += 1) {
        const cur = visits[i]
        const prev = i > 0 ? visits[i - 1] : null
        const transitS = prev?.exit_at_iso && cur.entry_at_iso
          ? calcElapsedSeconds(prev.exit_at_iso, cur.entry_at_iso, nowMs)
          : null
        enriched.push({ ...cur, transit_s: transitS })
      }
    }
    enriched.sort((a, b) => String(b.entry_at_iso || '').localeCompare(String(a.entry_at_iso || '')))
    const q = tlSearch.trim().toLowerCase()
    return enriched.filter((r) => {
      if (tlZone && r.zone_id !== tlZone) return false
      if (tlStatus && r.status !== tlStatus) return false
      if (q && ![r.basket_id, r.batch_id].some((v) => String(v || '').toLowerCase().includes(q))) return false
      return true
    })
  }, [historyExpanded, durationPayload, tlSearch, tlZone, tlStatus, nowMs])

  const latestHistoryEvent = durationPayload?.items?.[0]
  const totalRecordedVisits = durationPayload?.total ?? durationPayload?.summary?.total_visits ?? 0

  // Secondary C: Sequence
  const configuredZones = useMemo(() => {
    const cams = Array.isArray(globalCameras) ? globalCameras : []
    const byZone = {}
    for (const cam of cams) {
      for (const z of (cam.zones || [])) {
        if (z.assigned) byZone[z.zone_id] = { ...z, camera_id: cam.camera_id || z.camera_id }
      }
    }
    return ZONE_DEFINITIONS.map((zd, idx) => {
      const cfg = byZone[zd.id]
      const occ = (globalStatus?.occupancy || []).find((o) => o.zone_id === zd.id)
      return {
        seq: cfg?.seq ?? idx + 1,
        zone_id: zd.id,
        name: cfg?.name || zd.name,
        process: cfg?.process || zd.process || 'Configured Process Zone',
        camera_id: cfg?.camera_id || zd.camera,
        isActive: Number(occ?.occupancy || 0) > 0,
      }
    })
  }, [globalCameras, globalStatus])

  const systemOnline = !globalStatusError

  const kpiCards = [
    {
      label: 'Active Batches',
      value: globalStatus ? (globalStatus.active_batches_count ?? 0) : '—',
      icon: Layers,
      iconTone: 'bg-slate-100 text-[#171717]',
      valueTone: 'text-[#171717]',
    },
    {
      label: 'Active Baskets',
      value: globalStatus ? (globalStatus.active_baskets_count ?? 0) : '—',
      icon: Package,
      iconTone: 'bg-[#16845B]/10 text-[#16845B]',
      valueTone: 'text-[#171717]',
    },
    {
      label: 'Completed Baskets',
      value: globalStatus ? (globalStatus.completed_baskets_count ?? 0) : '—',
      icon: PackageCheck,
      iconTone: 'bg-[#E87924]/10 text-[#E87924]',
      valueTone: 'text-[#171717]',
    },
    {
      label: 'Baskets on Hold',
      value: globalStatus ? (globalStatus.baskets_on_hold_count ?? globalStatus.active_process_holds_count ?? 0) : '—',
      icon: ShieldAlert,
      iconTone: 'bg-[#DC4545]/10 text-[#DC4545]',
      valueTone: Number(globalStatus?.baskets_on_hold_count ?? 0) > 0 ? 'text-[#DC4545]' : 'text-[#171717]',
    },
  ]

  return (
    <div className="rcpl-process-monitoring -m-2 min-h-full w-auto space-y-5 bg-[#F5F7FA] p-3 text-[#171717] sm:p-4">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / OPERATIONS"
        title="Process Monitoring"
        subtitle="Real-time tank occupancy, active basket progress, and operational exceptions."
      >
        <div className="flex flex-wrap items-center gap-2">
          <span className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-semibold ${
            connected
              ? 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300'
              : 'border-amber-500/35 bg-amber-500/15 text-amber-300'
          }`}>
            <RadioTower size={13} strokeWidth={1.9} />
            {connected ? 'Live WS' : 'Polling'}
          </span>
          <button
            type="button"
            onClick={refreshAll}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#E87924] px-3 text-xs font-semibold text-white transition-colors duration-150 hover:bg-[#d56a1a] motion-reduce:transition-none"
          >
            <RefreshCw size={13} strokeWidth={2} className={refreshing ? 'animate-spin motion-reduce:animate-none' : ''} />
            Refresh
          </button>
        </div>
      </PageHeader>

      {/* SECTION 2 – PREMIUM PAGE HEADER BAR */}
      <header className="rounded-xl border border-[#E2E8F0] bg-[#FFFFFF] px-4 py-3.5 shadow-sm sm:px-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[#E87924]/25 bg-[#E87924]/10 text-[#E87924]">
              <Activity size={20} strokeWidth={1.9} />
            </div>
            <div>
              <h2 className="text-lg font-bold tracking-tight text-[#171717]">Process Monitoring</h2>
              <p className="text-xs text-[#64748B]">Real-time tank occupancy, active basket progress, and operational exceptions.</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${
              systemOnline
                ? 'border-[#16845B]/25 bg-[#16845B]/10 text-[#16845B]'
                : 'border-[#DC4545]/25 bg-[#DC4545]/10 text-[#DC4545]'
            }`}>
              <span className={`h-2 w-2 rounded-full ${systemOnline ? 'bg-[#16845B]' : 'bg-[#DC4545]'}`} />
              {systemOnline ? 'System Online' : 'System Degraded'}
            </span>

            <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${
              connected
                ? 'border-[#16845B]/25 bg-[#16845B]/10 text-[#16845B]'
                : 'border-[#D99522]/30 bg-[#D99522]/12 text-[#9A6700]'
            }`}>
              <RadioTower size={13} strokeWidth={1.9} />
              {connected ? 'Live WebSocket' : 'Polling Mode'}
            </span>

            <span className="inline-flex items-center gap-1.5 rounded-lg border border-[#E2E8F0] bg-[#F5F7FA] px-2.5 py-1 font-mono text-xs text-[#64748B]">
              <Clock size={13} strokeWidth={1.8} />
              Updated {formatIST(new Date(lastUpdatedMs).toISOString())}
            </span>

            <button
              type="button"
              onClick={refreshAll}
              disabled={refreshing}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#E87924] px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition-all duration-150 hover:bg-[#d56a1a] focus:outline-none focus:ring-2 focus:ring-[#E87924]/40 disabled:opacity-70 motion-reduce:transition-none"
            >
              <RefreshCw size={14} strokeWidth={2} className={refreshing ? 'animate-spin motion-reduce:animate-none' : ''} />
              Refresh
            </button>
          </div>
        </div>
      </header>

      {globalStatusError && <Banner kind="error">Process status API: {globalStatusError}</Banner>}
      {globalBasketsError && <Banner kind="error">Basket API: {globalBasketsError}</Banner>}
      {runtimeCamsError && <Banner kind="error">Camera API: {runtimeCamsError}</Banner>}
      {alertsError && <Banner kind="error">Alerts API: {alertsError}</Banner>}

      {/* SECTION A – PRODUCTION OVERVIEW */}
      <section aria-label="Production Overview">
        <div className="mb-2.5 flex items-center justify-between gap-2">
          <h2 className="text-sm font-bold uppercase tracking-wider text-[#171717]">Production Overview</h2>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {kpiCards.map((card) => {
            const Icon = card.icon
            return (
              <div
                key={card.label}
                className="flex h-full flex-col justify-between rounded-xl border border-[#E2E8F0] bg-[#FFFFFF] p-4 shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-md motion-reduce:transition-none motion-reduce:hover:translate-y-0"
              >
                <div className="flex items-center justify-between gap-3">
                  <span className="text-xs font-semibold uppercase tracking-wide text-[#64748B]">{card.label}</span>
                  <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${card.iconTone}`}>
                    <Icon size={19} strokeWidth={1.9} />
                  </span>
                </div>
                <div className={`mt-3 text-3xl font-bold tracking-tight ${card.valueTone}`}>{card.value}</div>
              </div>
            )
          })}
        </div>
      </section>

      {/* SECTION B – SEVEN TANK LIVE STATUS */}
      <section className="overflow-hidden rounded-xl border border-[#E2E8F0] bg-[#FFFFFF] shadow-sm" aria-label="Seven Tank Live Status">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E2E8F0] bg-[#E8EDF4] px-4 py-3">
          <div className="flex items-center gap-2">
            <Cylinder size={18} strokeWidth={1.9} className="text-[#171717]" />
            <h2 className="text-sm font-bold text-[#171717]">Seven Tank Live Status</h2>
          </div>
          <span className="text-xs text-[#64748B]">Click a tank card to view occupying baskets</span>
        </div>

        <div className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
          {ZONE_DEFINITIONS.map((zd) => {
            const zone = (globalStatus?.occupancy || []).find((item) => item.zone_id === zd.id)
            const camStatus = camStatusById[zd.camera] || 'UNKNOWN'
            const camOffline = ['OFFLINE', 'DISCONNECTED', 'ERROR'].includes(String(camStatus).toUpperCase())
            const cap = zone?.capacity_configured ? Number(zone.capacity) : zd.capacity
            const occ = zone ? Number(zone.occupancy || 0) : null
            const pct = occ != null && cap > 0 ? Math.min(100, Math.round((occ / cap) * 100)) : null
            const stateLabel = globalStatusError || !zone
              ? 'Data Unavailable'
              : camOffline
                ? 'Offline'
                : occ >= cap
                  ? 'Full'
                  : occ > 0
                    ? 'Occupied'
                    : 'Available'
            const stateStyle = TANK_STATE_STYLES[stateLabel] || TANK_STATE_STYLES['Data Unavailable']
            const isExpanded = expandedTankId === zd.id

            return (
              <div
                key={zd.id}
                className={`flex flex-col justify-between rounded-xl border p-3.5 transition-all duration-200 hover:shadow-sm motion-reduce:transition-none ${stateStyle.cardTint}`}
              >
                <button
                  type="button"
                  onClick={() => setExpandedTankId(isExpanded ? null : zd.id)}
                  className="w-full text-left focus:outline-none"
                  aria-expanded={isExpanded}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[#F5F7FA] text-[#171717]">
                        <Cylinder size={15} strokeWidth={1.9} />
                      </span>
                      <div>
                        <div className="text-xs font-bold text-[#171717]">{zd.id}</div>
                        <div className="text-[11px] font-medium text-[#64748B]">{zd.name}</div>
                      </div>
                    </div>
                  </div>

                  <div className="mt-3 flex items-baseline justify-between">
                    <span className="text-xl font-bold text-[#171717]">{occ != null ? `${occ}/${cap}` : '—'}</span>
                    <span className="text-xs font-semibold text-[#64748B]">{pct != null ? `${pct}%` : 'N/A'}</span>
                  </div>

                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                    <div
                      className={`h-full rounded-full transition-all duration-300 motion-reduce:transition-none ${stateStyle.bar}`}
                      style={{ width: `${pct ?? 0}%` }}
                    />
                  </div>

                  <div className="mt-3 flex items-center justify-between gap-1.5">
                    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold ${stateStyle.badge}`}>
                      {stateLabel}
                    </span>
                    <span className={`inline-flex items-center gap-1 font-mono text-[10px] ${camOffline ? 'text-[#DC4545]' : 'text-[#64748B]'}`}>
                      <Camera size={11} strokeWidth={1.8} />
                      {zd.camera}
                    </span>
                  </div>
                </button>

                {isExpanded && (
                  <div className="mt-3 border-t border-[#E2E8F0] pt-2.5 text-[11px]">
                    {zone?.basket_ids?.length ? (
                      <div className="flex flex-wrap gap-1.5">
                        {zone.basket_ids.map((bid) => (
                          <button
                            key={bid}
                            type="button"
                            onClick={() => setSelectedBasketId(bid)}
                            className="rounded-md border border-[#E87924]/30 bg-[#E87924]/10 px-2 py-0.5 font-mono font-semibold text-[#C25E12] transition-colors hover:bg-[#E87924]/20"
                          >
                            {bid}
                          </button>
                        ))}
                      </div>
                    ) : (
                      <span className="text-[#64748B]">No baskets present</span>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      </section>

      {/* SECTION C – ACTIVE BASKET MONITORING */}
      <section className="overflow-hidden rounded-xl border border-[#E2E8F0] bg-[#FFFFFF] shadow-sm" aria-label="Active Basket Monitoring">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E2E8F0] bg-[#E8EDF4] px-4 py-3">
          <div className="flex items-center gap-2">
            <PackageSearch size={18} strokeWidth={1.9} className="text-[#171717]" />
            <h2 className="text-sm font-bold text-[#171717]">Active Basket Monitoring</h2>
          </div>
          <div className="relative w-full sm:w-64">
            <Search size={14} strokeWidth={1.9} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[#64748B]" />
            <input
              type="text"
              value={basketSearch}
              onChange={(e) => setBasketSearch(e.target.value)}
              placeholder="Search Basket or Batch ID..."
              aria-label="Search active baskets"
              className="w-full rounded-lg border border-[#E2E8F0] bg-[#FFFFFF] py-1.5 pl-8 pr-3 text-xs text-[#171717] placeholder:text-[#64748B] focus:border-[#E87924] focus:outline-none focus:ring-2 focus:ring-[#E87924]/20"
            />
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-[#E2E8F0] bg-[#F5F7FA] text-[11px] font-bold uppercase tracking-wider text-[#64748B]">
              <tr>
                <th className="px-4 py-2.5">Basket ID</th>
                <th className="px-4 py-2.5">Batch ID</th>
                <th className="px-4 py-2.5">Current Tank</th>
                <th className="px-4 py-2.5">Duration</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5 text-right">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {activeBaskets.map((basket) => {
                const entryAt = basket.current_visit_entry_at || basket.first_seen_at
                const tankDur = basket.current_zone && entryAt ? calcElapsedSeconds(entryAt, null, nowMs) : null
                const status = combinedBasketStatus(basket)
                return (
                  <tr key={basket.basket_id} className="transition-colors hover:bg-[#F5F7FA]/80">
                    <td className="px-4 py-2.5">
                      <button
                        type="button"
                        onClick={() => setSelectedBasketId(basket.basket_id)}
                        className="font-mono font-bold text-[#E87924] hover:underline"
                      >
                        {basket.basket_id}
                      </button>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[#171717]">{basket.batch_id || 'Unassigned'}</td>
                    <td className="px-4 py-2.5 text-[#171717]">
                      {basket.current_zone ? `${basket.current_zone} – ${ZONE_NAMES[basket.current_zone] || basket.current_zone}` : 'Between Zones'}
                    </td>
                    <td className="px-4 py-2.5 font-mono font-semibold text-[#171717]">{tankDur != null ? fmtDur(tankDur) : '—'}</td>
                    <td className="px-4 py-2.5"><BasketStatusPill status={status} /></td>
                    <td className="px-4 py-2.5 text-right">
                      <button
                        type="button"
                        onClick={() => setSelectedBasketId(basket.basket_id)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-[#E2E8F0] bg-[#FFFFFF] px-2.5 py-1 text-xs font-semibold text-[#171717] transition-colors hover:border-[#E87924] hover:text-[#E87924]"
                      >
                        <Eye size={13} strokeWidth={1.9} />
                        Details
                      </button>
                    </td>
                  </tr>
                )
              })}
              {activeBaskets.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-center text-sm text-[#64748B]">
                    No active baskets currently monitored.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* SECTION D – PROCESS ALERTS */}
      <section className="overflow-hidden rounded-xl border border-[#E2E8F0] bg-[#FFFFFF] shadow-sm" aria-label="Process Alerts">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E2E8F0] bg-[#E8EDF4] px-4 py-3">
          <div className="flex flex-wrap items-center gap-2.5">
            <BellRing size={18} strokeWidth={1.9} className="text-[#171717]" />
            <h2 className="text-sm font-bold text-[#171717]">Process Alerts</h2>
            <span className="inline-flex items-center gap-1 rounded-full border border-[#DC4545]/25 bg-[#FFFFFF] px-2.5 py-0.5 text-xs font-semibold text-[#DC4545]">
              <AlertTriangle size={12} strokeWidth={2} />
              Critical: {alertSummary.critical}
            </span>
            <span className="inline-flex items-center gap-1 rounded-full border border-[#D99522]/30 bg-[#FFFFFF] px-2.5 py-0.5 text-xs font-semibold text-[#9A6700]">
              <AlertTriangle size={12} strokeWidth={2} />
              Warning: {alertSummary.warning}
            </span>
            <span className="inline-flex items-center gap-1 rounded-full border border-[#E2E8F0] bg-[#FFFFFF] px-2.5 py-0.5 text-xs font-semibold text-[#171717]">
              <Activity size={12} strokeWidth={2} />
              Active: {alertSummary.active}
            </span>
          </div>
          <button
            type="button"
            onClick={() => setShowAllAlerts((v) => !v)}
            className="rounded-lg border border-[#E2E8F0] bg-[#FFFFFF] px-3 py-1 text-xs font-semibold text-[#171717] transition-colors hover:border-[#E87924] hover:text-[#E87924]"
          >
            {showAllAlerts ? 'Show Active Only' : 'View All'}
          </button>
        </div>

        {visibleAlerts.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#E2E8F0] bg-[#F5F7FA] text-[11px] font-bold uppercase tracking-wider text-[#64748B]">
                <tr>
                  <th className="px-4 py-2.5">Alert</th>
                  <th className="px-4 py-2.5">Basket ID</th>
                  <th className="px-4 py-2.5">Zone</th>
                  <th className="px-4 py-2.5">Timestamp</th>
                  <th className="px-4 py-2.5">Severity</th>
                  <th className="px-4 py-2.5">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {visibleAlerts.map((a, idx) => (
                  <tr key={a.id ?? idx} className="transition-colors hover:bg-[#F5F7FA]/80">
                    <td className="px-4 py-2.5 font-semibold text-[#171717]">
                      {a.category || a.alert_type || a.kind || 'Exception'}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[#171717]">{a.basket_id || '—'}</td>
                    <td className="px-4 py-2.5 text-[#171717]">{a.zone_id || '—'}</td>
                    <td className="px-4 py-2.5 font-mono text-[#64748B]">{a.occurred_at ? formatIST(a.occurred_at) : '—'}</td>
                    <td className="px-4 py-2.5"><AlertSeverityBadge severity={a.severity} /></td>
                    <td className="px-4 py-2.5 font-semibold text-[#64748B]">{a.status || (a.resolved ? 'RESOLVED' : 'OPEN')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="flex items-center gap-2 px-4 py-4 text-xs text-[#64748B]">
            <CheckCircle size={15} strokeWidth={2} className="text-[#16845B]" />
            No active process exceptions.
          </div>
        )}
      </section>

      {/* SECONDARY COLLAPSIBLE SECTIONS */}
      {/* A. WATER MONITORING */}
      <section className="overflow-hidden rounded-xl border border-[#E2E8F0] bg-[#FFFFFF] shadow-sm" aria-label="Water Monitoring">
        <button
          type="button"
          onClick={() => setWaterExpanded((v) => !v)}
          aria-expanded={waterExpanded}
          className="flex w-full flex-wrap items-center justify-between gap-3 bg-[#E8EDF4]/70 px-4 py-3 text-left transition-colors hover:bg-[#E8EDF4]"
        >
          <div className="flex items-center gap-2.5">
            {waterExpanded ? <ChevronDown size={16} className="text-[#64748B]" /> : <ChevronRight size={16} className="text-[#64748B]" />}
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-100 text-sky-700">
              <Droplets size={17} strokeWidth={1.9} />
            </span>
            <span className="text-sm font-bold text-[#171717]">Water Monitoring</span>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs text-[#64748B]">
            <span>Monitored Tanks: <strong className="text-[#171717]">{waterItems.length || 5}</strong></span>
            <span>Overdue Replacements: <strong className="text-[#171717]">{waterOverdueCount}</strong></span>
            <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${waterOverallStatus.tone}`}>
              {waterOverallStatus.label}
            </span>
          </div>
        </button>

        {waterExpanded && (
          <div className="space-y-4 border-t border-[#E2E8F0] p-4">
            <div className="flex justify-end">
              <a
                href="/api/global-live/water/report.csv"
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#E87924] px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-[#d56a1a]"
              >
                <Download size={13} />
                Export Water CSV
              </a>
            </div>
            <TankWaterMonitoring />
            <div className="overflow-x-auto rounded-lg border border-[#E2E8F0]">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-[#E2E8F0] bg-[#F5F7FA] text-[11px] font-bold uppercase tracking-wider text-[#64748B]">
                  <tr>
                    <th className="px-4 py-2.5">Zone</th>
                    <th className="px-4 py-2.5">Camera</th>
                    <th className="px-4 py-2.5">Event</th>
                    <th className="px-4 py-2.5">Occurred At</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {waterHistory.map((wh, idx) => (
                    <tr key={wh.id ?? idx} className="hover:bg-[#F5F7FA]/80">
                      <td className="px-4 py-2.5 font-semibold text-[#171717]">{wh.zone_id} – {ZONE_NAMES[wh.zone_id] || wh.zone_id}</td>
                      <td className="px-4 py-2.5 font-mono text-[#64748B]">{wh.camera_id || '—'}</td>
                      <td className="px-4 py-2.5 text-[#171717]">{wh.event_type || wh.state || '—'}</td>
                      <td className="px-4 py-2.5 font-mono text-[#64748B]">{wh.occurred_at ? formatIST(wh.occurred_at) : '—'}</td>
                    </tr>
                  ))}
                  {waterHistory.length === 0 && (
                    <tr><td colSpan={4} className="px-4 py-4 text-center text-[#64748B]">No water replacement history recorded.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* B. PROCESS HISTORY */}
      <section className="overflow-hidden rounded-xl border border-[#E2E8F0] bg-[#FFFFFF] shadow-sm" aria-label="Process History">
        <button
          type="button"
          onClick={() => setHistoryExpanded((v) => !v)}
          aria-expanded={historyExpanded}
          className="flex w-full flex-wrap items-center justify-between gap-3 bg-[#E8EDF4]/70 px-4 py-3 text-left transition-colors hover:bg-[#E8EDF4]"
        >
          <div className="flex items-center gap-2.5">
            {historyExpanded ? <ChevronDown size={16} className="text-[#64748B]" /> : <ChevronRight size={16} className="text-[#64748B]" />}
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-200/80 text-[#171717]">
              <History size={17} strokeWidth={1.9} />
            </span>
            <span className="text-sm font-bold text-[#171717]">Process History</span>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs text-[#64748B]">
            <span>Total Recorded Visits: <strong className="text-[#171717]">{totalRecordedVisits}</strong></span>
            <span>Latest Basket: <strong className="text-[#171717]">{latestHistoryEvent?.basket_id || 'None'}</strong></span>
            <span>Latest Zone: <strong className="text-[#171717]">{latestHistoryEvent?.zone_id || '—'}</strong></span>
            <span className="rounded-md border border-[#E2E8F0] bg-[#FFFFFF] px-2 py-0.5 text-[11px] font-semibold text-[#171717]">
              {historyExpanded ? 'Hide History' : 'View History'}
            </span>
          </div>
        </button>

        {historyExpanded && (
          <div className="space-y-3 border-t border-[#E2E8F0] p-4">
            {durationError && <Banner kind="error">History API: {durationError}</Banner>}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-2">
                <div className="relative">
                  <Search size={13} strokeWidth={1.9} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[#64748B]" />
                  <input
                    type="text"
                    value={tlSearch}
                    onChange={(e) => setTlSearch(e.target.value)}
                    placeholder="Search Basket or Batch..."
                    className="rounded-lg border border-[#E2E8F0] bg-[#FFFFFF] py-1.5 pl-8 pr-3 text-xs text-[#171717] focus:border-[#E87924] focus:outline-none"
                  />
                </div>
                <select
                  value={tlZone}
                  onChange={(e) => setTlZone(e.target.value)}
                  aria-label="History tank filter"
                  className="rounded-lg border border-[#E2E8F0] bg-[#FFFFFF] px-2.5 py-1.5 text-xs text-[#171717] focus:border-[#E87924] focus:outline-none"
                >
                  <option value="">All Tanks</option>
                  {ZONE_DEFINITIONS.map((z) => <option key={z.id} value={z.id}>{z.id} – {z.name}</option>)}
                </select>
                <select
                  value={tlStatus}
                  onChange={(e) => setTlStatus(e.target.value)}
                  aria-label="History status filter"
                  className="rounded-lg border border-[#E2E8F0] bg-[#FFFFFF] px-2.5 py-1.5 text-xs text-[#171717] focus:border-[#E87924] focus:outline-none"
                >
                  <option value="">All Statuses</option>
                  <option value="IN_PROGRESS">IN_PROGRESS</option>
                  <option value="OVERDUE">OVERDUE</option>
                  <option value="COMPLETED_ON_TIME">COMPLETED_ON_TIME</option>
                  <option value="EARLY_EXIT">EARLY_EXIT</option>
                  <option value="COMPLETED_LATE">COMPLETED_LATE</option>
                </select>
              </div>
              <button
                type="button"
                onClick={() => downloadTimelineCsv(historyRows)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#E87924] px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-[#d56a1a]"
              >
                <Download size={13} />
                Export CSV
              </button>
            </div>

            <div className="overflow-x-auto rounded-lg border border-[#E2E8F0]">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-[#E2E8F0] bg-[#F5F7FA] text-[11px] font-bold uppercase tracking-wider text-[#64748B]">
                  <tr>
                    <th className="px-3 py-2.5">Basket ID</th>
                    <th className="px-3 py-2.5">Batch ID</th>
                    <th className="px-3 py-2.5">Tank</th>
                    <th className="px-3 py-2.5">Entry</th>
                    <th className="px-3 py-2.5">Exit</th>
                    <th className="px-3 py-2.5">Actual Dwell Duration</th>
                    <th className="px-3 py-2.5">Transit Duration</th>
                    <th className="px-3 py-2.5">Event</th>
                    <th className="px-3 py-2.5">Process Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {historyRows.map((r) => (
                    <tr key={r.id} className="hover:bg-[#F5F7FA]/80">
                      <td className="px-3 py-2.5">
                        <button type="button" onClick={() => setSelectedBasketId(r.basket_id)} className="font-mono font-bold text-[#E87924] hover:underline">
                          {r.basket_id}
                        </button>
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[#171717]">{r.batch_id && r.batch_id !== '—' ? r.batch_id : 'Unassigned'}</td>
                      <td className="px-3 py-2.5 text-[#171717]">{r.zone_id} – {r.tank_name}</td>
                      <td className="px-3 py-2.5 font-mono text-[#64748B]">{r.entry_at || '—'}</td>
                      <td className="px-3 py-2.5 font-mono text-[#64748B]">{r.exit_at || 'In Progress'}</td>
                      <td className="px-3 py-2.5 font-mono font-semibold text-[#171717]">{r.actual_s != null ? fmtDur(r.actual_s) : '—'}</td>
                      <td className="px-3 py-2.5 font-mono text-[#64748B]">{r.transit_s != null ? fmtDur(r.transit_s) : '—'}</td>
                      <td className="px-3 py-2.5 text-[#171717]">{r.is_active ? 'ZONE_ENTER' : 'ZONE_EXIT'}</td>
                      <td className="px-3 py-2.5"><StatusBadge status={r.status} /></td>
                    </tr>
                  ))}
                  {historyRows.length === 0 && (
                    <tr><td colSpan={9} className="px-4 py-5 text-center text-[#64748B]">No history records match the selected filters.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* C. CONFIGURED PROCESS SEQUENCE */}
      <section className="overflow-hidden rounded-xl border border-[#E2E8F0] bg-[#FFFFFF] shadow-sm" aria-label="Configured Process Sequence">
        <button
          type="button"
          onClick={() => setSequenceExpanded((v) => !v)}
          aria-expanded={sequenceExpanded}
          className="flex w-full flex-wrap items-center justify-between gap-3 bg-[#E8EDF4]/70 px-4 py-3 text-left transition-colors hover:bg-[#E8EDF4]"
        >
          <div className="flex items-center gap-2.5">
            {sequenceExpanded ? <ChevronDown size={16} className="text-[#64748B]" /> : <ChevronRight size={16} className="text-[#64748B]" />}
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#E87924]/10 text-[#E87924]">
              <Route size={17} strokeWidth={1.9} />
            </span>
            <span className="text-sm font-bold text-[#171717]">Configured Process Sequence</span>
          </div>
          <span className="font-mono text-xs font-semibold text-[#64748B]">Z1 → Z2 → Z3 → Z4 → Z5 → Z6 → Z7</span>
        </button>

        {sequenceExpanded && (
          <div className="border-t border-[#E2E8F0] p-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
              {configuredZones.map((zone, idx) => (
                <div key={zone.zone_id} className="relative flex flex-col justify-between rounded-xl border border-[#E2E8F0] bg-[#F5F7FA]/70 p-3 text-xs">
                  {idx < configuredZones.length - 1 && (
                    <span className="pointer-events-none hidden xl:block absolute -right-2.5 top-1/2 h-0.5 w-2.5 -translate-y-1/2 bg-[#E2E8F0]" />
                  )}
                  <div>
                    <div className="flex items-center justify-between gap-1.5">
                      <span className={`inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] font-bold ${
                        zone.isActive ? 'bg-[#E87924]/15 text-[#E87924]' : 'bg-slate-200/80 text-[#64748B]'
                      }`}>
                        <Cylinder size={11} strokeWidth={1.9} />
                        STEP {zone.seq}
                      </span>
                      <span className="font-mono text-[11px] font-bold text-[#171717]">{zone.zone_id}</span>
                    </div>
                    <div className="mt-2 font-bold text-[#171717]">{zone.name}</div>
                    <div className="mt-1 text-[11px] text-[#64748B]">{zone.process}</div>
                  </div>
                  <div className="mt-2.5 flex items-center gap-1 font-mono text-[11px] text-[#64748B]">
                    <Camera size={11} strokeWidth={1.8} />
                    {zone.camera_id}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {selectedBasketId && (
        <BasketDetailsModal id={selectedBasketId} onClose={() => setSelectedBasketId(null)} />
      )}
    </div>
  )
}
