import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtDur, useAuth, useLive, usePoll } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import StreamImg from '../StreamImg.jsx'
import LiveZoneOverlay from '../components/LiveZoneOverlay.jsx'
import {
  Activity,
  BarChart3,
  BellRing,
  BrainCircuit,
  CalendarDays,
  Camera,
  ChartNoAxesCombined,
  Droplets,
  Factory,
  FileSpreadsheet,
  Gauge,
  ImagePlus,
  Layers,
  Package,
  Radio,
  RcplTankIcon,
  ScanEye,
  Timer,
  Video,
  X,
} from '../assets/icons/index.js'
import { CAMERA_SLOTS } from '../assets/camera/index.js'
import { ZONE_DEFINITIONS } from '../assets/zones/index.js'

const DATE_PRESETS = [
  { id: 'today', label: 'Today' },
  { id: '7d', label: '7 Days' },
  { id: '30d', label: '30 Days' },
  { id: 'custom', label: 'Custom' },
]

const ALL_MONITORING_ZONES = ZONE_DEFINITIONS
const WATER_MONITORED_ZONE_IDS = ['Z1', 'Z4', 'Z5', 'Z6', 'Z7']

function SectionHeaderBlock({ title, subtitle, right, icon: Icon = Layers, compact = false }) {
  return (
    <div
      className="rcpl-section-header-box flex w-full flex-wrap items-center justify-between gap-2 px-4 py-3.5"
      style={{
        backgroundColor: '#171717',
        borderLeft: '4px solid #F47700',
        borderRadius: '12px',
        boxSizing: 'border-box',
      }}
    >
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-white/10 text-[#F47700]">
          <Icon size={compact ? 13 : 14} />
        </span>
        <div className="min-w-0">
          <h2
            className="rcpl-section-header-title truncate text-xs tracking-tight"
            style={{ color: '#FFFFFF', fontWeight: 600 }}
          >
            {title}
          </h2>
          {subtitle && (
            <p
              className="rcpl-section-header-subtitle truncate text-[11px]"
              style={{ color: '#FFFFFF', fontWeight: 400 }}
            >
              {subtitle}
            </p>
          )}
        </div>
      </div>
      {right && <div className="shrink-0 text-[11px]">{right}</div>}
    </div>
  )
}

function SectionCard({ title, subtitle, right, icon: Icon = Layers, children, className = '' }) {
  return (
    <section className={`space-y-2 rounded-lg border border-[#D6DEE8] bg-white p-2 shadow-sm ${className}`}>
      <SectionHeaderBlock title={title} subtitle={subtitle} right={right} icon={Icon} />
      <div className="bg-white">
        {children}
      </div>
    </section>
  )
}

function ProductionMetricTile({ icon: Icon, title, value, sub, delta, to, bg, iconBg, iconColor, progressPct }) {
  return (
    <Link
      to={to || '/'}
      className="group flex h-full flex-col justify-between rounded-lg border border-[#E5E7EB] p-2.5 shadow-sm transition hover:border-[#F47700]"
      style={{ backgroundColor: bg }}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[11px] font-bold text-[#202124]">{title}</span>
        <span
          className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md shadow-sm"
          style={{ backgroundColor: iconBg, color: iconColor }}
        >
          <Icon size={14} />
        </span>
      </div>
      <div className="mt-1.5">
        <div className="text-lg font-extrabold leading-tight tracking-tight text-[#171717]">{value}</div>
        {progressPct != null && (
          <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-white/80">
            <div className="h-full rounded-full bg-[#F47700]" style={{ width: `${Math.min(100, Math.max(0, progressPct))}%` }} />
          </div>
        )}
        <div className="mt-1 flex items-center justify-between gap-1 text-[10px] text-[#6B7280]">
          <span className="truncate">{sub}</span>
          {delta != null && (
            <span className={`shrink-0 rounded bg-white px-1.5 py-0.5 font-bold ${delta >= 0 ? 'text-[#16A34A]' : 'text-[#DC2626]'}`}>
              {delta >= 0 ? `+${delta}%` : `${delta}%`}
            </span>
          )}
        </div>
      </div>
    </Link>
  )
}

function normalizeCameraStatus(rawStatus, hasFrame) {
  const s = String(rawStatus || '').toUpperCase()
  if (['CONNECTED', 'ONLINE', 'STREAMING'].includes(s)) return hasFrame ? 'ONLINE' : 'CONNECTING'
  if (s === 'STALE') return 'STALE'
  if (s === 'CONNECTING') return 'CONNECTING'
  if (s === 'NOT_CONFIGURED' || s === 'NOT CONFIGURED') return 'NOT CONFIGURED'
  if (s === 'DISCONNECTED' || s === 'OFFLINE' || s === 'ERROR') return 'OFFLINE'
  return s || 'NOT CONFIGURED'
}

function DashboardCameraTile({ cam, runtimeCam, zones, onFullscreen }) {
  const imgRef = useRef(null)
  const status = normalizeCameraStatus(runtimeCam?.status, Boolean(runtimeCam?.last_frame_at))
  const online = status === 'ONLINE'
  const streamUrl = `/api/global-live/cameras/${encodeURIComponent(cam.camera_id)}/stream`
  const detections = Array.isArray(runtimeCam?.detections) ? runtimeCam.detections : []
  const topDet = detections[0] || null

  return (
    <div className="flex flex-col overflow-hidden rounded-lg border border-[#E5E7EB] bg-white">
      <div className="flex h-10 items-center justify-between border-b border-[#242424] bg-[#171717] px-2.5 text-white">
        <div className="min-w-0">
          <div className="truncate text-xs font-bold">{cam.camera_id}</div>
          <div className="truncate text-[10px] text-slate-300">{cam.zones.join(' / ')}</div>
        </div>
        <span
          className={`inline-flex items-center gap-1 text-[10px] font-bold ${
            online ? 'text-[#16A34A]' : status === 'CONNECTING' ? 'text-[#F47700]' : 'text-[#DC2626]'
          }`}
        >
          <span
            className={`h-2 w-2 rounded-full ${
              online ? 'bg-[#16A34A]' : status === 'CONNECTING' ? 'bg-[#F47700]' : 'bg-[#DC2626]'
            }`}
          />
          {status}
        </span>
      </div>

      <div className="relative aspect-video w-full bg-[#171717]">
        {online ? (
          <>
            <StreamImg ref={imgRef} src={streamUrl} alt={cam.camera_id} className="h-full w-full object-cover" />
            <LiveZoneOverlay imageRef={imgRef} zones={zones} />
          </>
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-1 p-2 text-center text-[11px] text-slate-400">
            <Camera size={16} />
            <span>{status}</span>
          </div>
        )}
      </div>

      <div className="space-y-0.5 border-t border-[#E5E7EB] bg-[#F3F4F6] px-2 py-1.5 text-[10px] text-[#6B7280]">
        <div className="flex items-center justify-between">
          <span className="truncate font-semibold text-[#202124]">
            {topDet ? `${topDet.class_name || 'Basket'} (${Math.round((topDet.confidence || 0) * 100)}%)` : 'NO DETECTION'}
          </span>
          <span>FPS: <strong className="text-[#202124]">{runtimeCam?.camera_fps ?? 'N/A'}</strong></span>
        </div>
        <div className="flex items-center justify-between">
          <span className="truncate">{runtimeCam?.last_frame_at ? String(runtimeCam.last_frame_at) : 'No Frame'}</span>
          <button
            type="button"
            onClick={() => onFullscreen({ ...cam, status, online, streamUrl, runtimeCam })}
            className="font-bold text-[#F47700] hover:text-[#D96500]"
          >
            Fullscreen
          </button>
        </div>
      </div>
    </div>
  )
}

export default function Dashboard() {
  const { user } = useAuth()
  const liveCtx = useLive()
  const connected = Boolean(liveCtx?.connected)
  const [range, setRange] = useState('today')
  const [customFrom, setCustomFrom] = useState('')
  const [customTo, setCustomTo] = useState('')
  const [liveSearch, setLiveSearch] = useState('')
  const [eventSearch, setEventSearch] = useState('')
  const [actionError, setActionError] = useState('')
  const [actionSuccess, setActionSuccess] = useState('')
  const [selectedEvidence, setSelectedEvidence] = useState(null)
  const [fullscreenCam, setFullscreenCam] = useState(null)
  const [alertHistoryOpen, setAlertHistoryOpen] = useState(false)
  const [alertHistory, setAlertHistory] = useState([])

  const query = useMemo(() => {
    const params = new URLSearchParams({ range })
    if (range === 'custom') {
      if (customFrom) params.set('date_from', customFrom)
      if (customTo) params.set('date_to', customTo)
    }
    return params.toString()
  }, [range, customFrom, customTo])

  const [overview, overviewErr, refreshOverview] = usePoll(
    (signal) => api(`/api/master-dashboard/overview?${query}`, { signal }),
    5000,
    [query],
    `master-dashboard:${query}`,
  )

  const [processStatus] = usePoll(
    (signal) => api('/api/global-live/runtime/process/status', { signal }),
    4000,
    [],
    'master-dashboard:process-status',
  )

  const [liveRecords] = usePoll(
    (signal) => api('/api/global-live/runtime/records?page=1&page_size=15', { signal }),
    4000,
    [],
    'master-dashboard:live-records',
  )

  const [runtimeCams] = usePoll(
    (signal) => api('/api/global-live/runtime/cameras', { signal }),
    4000,
    [],
    'master-dashboard:runtime-cams',
  )

  const [zoneOverlays] = usePoll(
    (signal) => api('/api/global-live/overlays', { signal }),
    15000,
    [],
    'master-dashboard:overlays',
  )

  useEffect(() => {
    if (!liveCtx?.subscribe) return undefined
    const unsubs = [
      liveCtx.subscribe('global_live_event', () => {
        refreshOverview()
      }),
      liveCtx.subscribe('anomaly', () => {
        refreshOverview()
      }),
    ]
    return () => unsubs.forEach((fn) => typeof fn === 'function' && fn())
  }, [liveCtx, refreshOverview])

  const kpis = overview?.kpis || {}
  const cameraHealthList = overview?.camera_health || []
  const runtimeCamList = Array.isArray(runtimeCams?.cameras) ? runtimeCams.cameras : (Array.isArray(runtimeCams) ? runtimeCams : [])
  const runtimeCamMap = Object.fromEntries(runtimeCamList.map((c) => [c.camera_id, c]))
  const camHealthMap = Object.fromEntries(cameraHealthList.map((c) => [c.camera_id, c]))
  const overlayMap = zoneOverlays?.cameras || zoneOverlays || {}

  const activeBaskets = Array.isArray(processStatus?.active_baskets) ? processStatus.active_baskets : []
  const currentLive = activeBaskets[0] || null
  const recordRows = Array.isArray(liveRecords?.items) ? liveRecords.items : (Array.isArray(liveRecords?.rows) ? liveRecords.rows : [])
  const overdueRows = recordRows.filter((r) => String(r.process_status || '').toUpperCase() === 'OVERDUE' || r.overdue)

  const filteredLiveRecords = useMemo(() => {
    const term = liveSearch.trim().toLowerCase()
    if (!term) return recordRows
    return recordRows.filter((r) =>
      [r.basket_id, r.batch_id, r.camera_id, r.current_zone, r.process_status, r.tracking_status]
        .some((v) => String(v || '').toLowerCase().includes(term)),
    )
  }, [recordRows, liveSearch])

  const filteredEvents = useMemo(() => {
    const list = overview?.recent_events || []
    const term = eventSearch.trim().toLowerCase()
    if (!term) return list
    return list.filter((ev) =>
      [ev.basket_id, ev.batch_id, ev.zone_id, ev.camera_id, ev.event].some((v) => String(v || '').toLowerCase().includes(term)),
    )
  }, [overview?.recent_events, eventSearch])

  const waterCareTanks = WATER_MONITORED_ZONE_IDS.map((zid) => {
    const occ = (overview?.tank_occupancy || []).find((t) => t.zone_id === zid)
    const water = (overview?.tank_water_care || []).find((w) => w.zone_id === zid)
    return {
      zone_id: zid,
      name: water?.tank_name || occ?.name || zid,
      occupancy: occ?.occupancy ?? null,
      capacity: occ?.capacity ?? null,
      pct: occ?.pct ?? 0,
      cleaning_status: occ?.cleaning_status || 'Not Configured',
      sensor_configured: Boolean(water?.sensor_configured),
      water_state: water?.state || 'Not Configured',
    }
  })

  const activeSession = overview?.active_session
  const visitedCoreSet = new Set(currentLive?.visited_zones || activeSession?.visited_zones || [])
  const currentCoreZone = currentLive?.current_zone || activeSession?.current_zone || null
  const movementZones = ALL_MONITORING_ZONES.map((z) => {
    const occ = (overview?.tank_occupancy || []).find((t) => t.zone_id === z.id)
    return { id: z.id, name: occ?.name || z.name }
  })

  async function handleAlertAction(alertItem, action) {
    setActionError('')
    setActionSuccess('')
    try {
      await api('/api/master-dashboard/alerts/action', {
        method: 'POST',
        body: {
          alert_key: alertItem.alert_key,
          alert_type: alertItem.alert_type,
          severity: alertItem.severity,
          zone_id: alertItem.zone_id,
          basket_id: alertItem.basket_id,
          message: alertItem.message,
          action,
          assigned_owner: user?.username || 'Operator',
        },
      })
      setActionSuccess(`Alert ${action}d successfully.`)
      refreshOverview()
    } catch (err) {
      setActionError(err.message || 'Failed to update alert lifecycle.')
    }
  }

  async function openAlertHistory() {
    setAlertHistoryOpen(true)
    try {
      const res = await api('/api/master-dashboard/alerts/history?limit=50')
      setAlertHistory(res?.items || [])
    } catch (err) {
      setActionError(err.message || 'Unable to load alert history.')
    }
  }

  return (
    <div className="space-y-3 bg-[#F5F6F8] pb-6 text-[#475569]">
      {/* DASHBOARD INTRODUCTION – RCPL GLOBAL LIVE */}
      <header className="rounded-lg border border-[#E7EAF0] border-l-4 border-l-[#F47700] bg-white px-4 py-3 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <h1 className="text-base font-semibold tracking-tight text-[#171717]">
              RCPL GLOBAL LIVE
            </h1>
            <p className="text-xs font-medium text-[#F47700]">
              Intelligent Impregnation Monitoring &amp; Production Control
            </p>
            <p className="mt-1 text-[11px] text-[#475569]">
              A unified live overview of basket movement, tank operations, AI detection, camera connectivity and production performance across the RCPL impregnation process.
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-2 text-[11px]">
            <span className="inline-flex items-center gap-1.5 rounded border border-[#E7EAF0] bg-[#F5F6F8] px-2.5 py-1 font-semibold text-[#171717]">
              <span className={`h-2 w-2 rounded-full ${connected ? 'bg-[#438F89]' : 'bg-[#DC2626]'}`} />
              {connected ? 'System Online' : 'System Offline'}
            </span>
            <span className="rounded border border-[#E7EAF0] bg-white px-2.5 py-1 text-[#84909E]">
              {overview?.system_status?.server_time || '—'}
            </span>
            <span className="rounded border border-[#E7EAF0] bg-white px-2.5 py-1 font-medium text-[#475569]">
              User: {user?.username || 'Operator'}
            </span>
          </div>
        </div>
      </header>

      {/* 1. OVERALL PRODUCTION OVERVIEW */}
      <SectionCard
        title="Overall Production Overview"
        subtitle="Confirmed batch, basket, cycle duration and tank occupancy metrics"
        icon={Factory}
      >
        <div className="space-y-2.5 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#E5E7EB] bg-[#F3F4F6] px-2.5 py-1.5">
            <div className="flex flex-wrap items-center gap-1.5">
              {DATE_PRESETS.map((btn) => (
                <button
                  key={btn.id}
                  type="button"
                  onClick={() => setRange(btn.id)}
                  className={`rounded px-2.5 py-1 text-[11px] font-semibold transition ${
                    range === btn.id
                      ? 'bg-[#F47700] text-white'
                      : 'border border-[#E5E7EB] bg-white text-[#202124] hover:border-[#F47700]'
                  }`}
                >
                  {btn.label}
                </button>
              ))}
              {range === 'custom' && (
                <div className="ml-1 flex items-center gap-1">
                  <CalendarDays size={13} className="text-[#6B7280]" />
                  <input type="date" value={customFrom} onChange={(e) => setCustomFrom(e.target.value)} className="input py-0.5 text-[11px]" aria-label="From date" />
                  <input type="date" value={customTo} onChange={(e) => setCustomTo(e.target.value)} className="input py-0.5 text-[11px]" aria-label="To date" />
                </div>
              )}
            </div>
            <div className="flex items-center gap-2 text-[11px]">
              <span className="text-[#6B7280]">{overview?.date_from || '—'} → {overview?.date_to || '—'}</span>
              <a
                href={`/api/master-dashboard/export.xlsx?${query}`}
                className="inline-flex items-center gap-1 rounded bg-[#171717] px-2.5 py-1 font-semibold text-white hover:bg-[#D96500]"
              >
                <FileSpreadsheet size={13} /> Export Excel
              </a>
            </div>
          </div>

          {overviewErr && <Banner kind="error">Master Dashboard API error: {overviewErr}</Banner>}
          {actionError && <Banner kind="error">{actionError}</Banner>}
          {actionSuccess && <Banner kind="success">{actionSuccess}</Banner>}

          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
            <ProductionMetricTile
              icon={Layers}
              title="Total Batches"
              value={overview ? (kpis.total_batches ?? 'N/A') : 'N/A'}
              sub="Confirmed batches"
              delta={kpis.total_batches_delta_pct}
              to="/batches"
              bg="#FFF1E5"
              iconBg="#F47700"
              iconColor="#FFFFFF"
            />
            <ProductionMetricTile
              icon={Package}
              title="Total Baskets"
              value={overview ? (kpis.total_baskets ?? 'N/A') : 'N/A'}
              sub="Baskets processed"
              delta={kpis.total_baskets_delta_pct}
              to="/batches"
              bg="#F3F4F6"
              iconBg="#242424"
              iconColor="#FFFFFF"
            />
            <ProductionMetricTile
              icon={Activity}
              title="Active / Completed Baskets"
              value={overview ? `${kpis.active_baskets ?? 0} / ${kpis.completed_baskets ?? 0}` : 'N/A'}
              sub="In process vs done"
              delta={kpis.completed_baskets_delta_pct}
              to="/live"
              bg="#FFFFFF"
              iconBg="#FFF1E5"
              iconColor="#F47700"
            />
            <ProductionMetricTile
              icon={Timer}
              title="Average Duration"
              value={kpis.avg_cycle_time_s != null ? fmtDur(kpis.avg_cycle_time_s) : 'N/A'}
              sub="Cycle duration"
              delta={kpis.avg_cycle_time_delta_pct}
              to="/reports"
              bg="#FFF7E8"
              iconBg="#D96500"
              iconColor="#FFFFFF"
            />
            <ProductionMetricTile
              icon={Gauge}
              title="Current Tank Occupancy"
              value={kpis.overall_occupancy_pct != null ? `${kpis.overall_occupancy_pct}%` : 'N/A'}
              sub={overview ? `${kpis.occupied_capacity ?? 0} / ${kpis.total_capacity ?? 0} slots` : 'Awaiting API'}
              delta={null}
              to="/zones"
              bg="#E9EAEC"
              iconBg="#171717"
              iconColor="#F47700"
              progressPct={kpis.overall_occupancy_pct}
            />
          </div>
        </div>
      </SectionCard>

      {/* 2. ACTIVE SESSION */}
      <SectionCard title="Active Session" subtitle="Current basket in process" icon={Radio}>
        <div className="flex flex-wrap items-center justify-between gap-3 p-3 text-xs">
          {activeSession ? (
            <div className="grid flex-1 grid-cols-2 gap-3 rounded-md border border-[#E5E7EB] bg-[#FFF7E8] p-2.5 sm:grid-cols-3 lg:grid-cols-6">
              <div><div className="text-[10px] text-[#6B7280]">Active Basket</div><div className="font-bold text-[#F47700]">{activeSession.basket_id}</div></div>
              <div><div className="text-[10px] text-[#6B7280]">Batch ID</div><div className="font-bold">{activeSession.batch_id}</div></div>
              <div><div className="text-[10px] text-[#6B7280]">Zone</div><div className="font-semibold">{activeSession.current_zone} – {activeSession.current_zone_name}</div></div>
              <div><div className="text-[10px] text-[#6B7280]">Start Time</div><div className="font-semibold">{activeSession.start_time}</div></div>
              <div><div className="text-[10px] text-[#6B7280]">Duration</div><div className="font-semibold">{fmtDur(activeSession.duration_s)}</div></div>
              <div><div className="text-[10px] text-[#6B7280]">Session Status</div><div className="font-bold text-[#16A34A]">{activeSession.status}</div></div>
            </div>
          ) : (
            <div className="text-[#6B7280]">No active basket session in progress.</div>
          )}
          <Link to="/live" className="rounded-md bg-[#F47700] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#D96500]">
            Open Live Monitoring
          </Link>
        </div>
      </SectionCard>

      {/* 3. AI PROCESS DASHBOARD */}
      <SectionCard
        title="AI Process Dashboard"
        subtitle="Real-time YOLO &amp; ByteTrack basket tracking"
        icon={BrainCircuit}
        right={<Link to="/live" className="font-semibold text-[#F47700] hover:underline">Open Full AI Process Dashboard →</Link>}
      >
        <div className="space-y-3 p-3">
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
            <div className="space-y-2 rounded-lg border border-[#D6DEE8] bg-white p-2 lg:col-span-4">
              <SectionHeaderBlock
                title="Current Live Process"
                subtitle="Latest active basket status"
                icon={Activity}
                compact
                right={
                  <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${currentLive ? 'bg-[#16A34A]/25 text-[#4ADE80]' : 'bg-white/15 text-white'}`}>
                    {currentLive ? 'LIVE' : 'IDLE'}
                  </span>
                }
              />
              <div className="bg-white p-3">
                {currentLive ? (
                  <div className="grid grid-cols-2 gap-y-1.5 text-xs">
                    <span className="text-[#6B7280]">Active Camera</span>
                    <span className="font-bold">{currentLive.current_camera_id || currentLive.camera_id || 'N/A'}</span>
                    <span className="text-[#6B7280]">Basket ID</span>
                    <span className="font-bold text-[#F47700]">{currentLive.basket_id}</span>
                    <span className="text-[#6B7280]">Batch ID</span>
                    <span className="font-bold">{currentLive.batch_id || 'N/A'}</span>
                    <span className="text-[#6B7280]">Current Zone</span>
                    <span className="font-semibold">{currentLive.current_zone || 'N/A'}</span>
                    <span className="text-[#6B7280]">Actual Duration</span>
                    <span className="font-semibold">{currentLive.elapsed_s != null ? fmtDur(currentLive.elapsed_s) : 'N/A'}</span>
                    <span className="text-[#6B7280]">Process Status</span>
                    <span className="font-bold">{currentLive.status || 'ACTIVE'}</span>
                    <span className="text-[#6B7280]">Tracking Status</span>
                    <span className="font-bold">{currentLive.tracking_status || 'ACTIVE'}</span>
                  </div>
                ) : (
                  <div className="py-4 text-center text-xs text-[#6B7280]">No Tracking Data</div>
                )}
              </div>
            </div>

            <div className="space-y-2 rounded-lg border border-[#D6DEE8] bg-white p-2 lg:col-span-8">
              <SectionHeaderBlock
                title="Tracked Basket Records"
                subtitle="Live basket movement records"
                icon={Package}
                compact
                right={
                  <input
                    type="text"
                    value={liveSearch}
                    onChange={(e) => setLiveSearch(e.target.value)}
                    placeholder="Search Basket / Batch..."
                    className="input py-1 text-xs"
                  />
                }
              />
              <div className="overflow-x-auto bg-white p-2.5">
                <table className="w-full text-xs">
                  <thead>
                    <tr>
                      <th>Basket ID</th>
                      <th>Batch ID</th>
                      <th>Camera</th>
                      <th>Zone</th>
                      <th>Entry Time</th>
                      <th>Duration</th>
                      <th>Limit</th>
                      <th>Process</th>
                      <th>Tracking</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredLiveRecords.slice(0, 5).map((r, idx) => (
                      <tr key={`${r.basket_id}-${r.current_zone}-${idx}`}>
                        <td className="font-bold text-[#F47700]">{r.basket_id}</td>
                        <td>{r.batch_id || '—'}</td>
                        <td>{r.camera || r.camera_id || '—'}</td>
                        <td>{r.current_zone || '—'}</td>
                        <td>{r.entry_time || '—'}</td>
                        <td>{r.actual_duration || '—'}</td>
                        <td>{r.duration_limit || '—'}</td>
                        <td className="font-semibold">{r.process_status || '—'}</td>
                        <td>{r.tracking_status || '—'}</td>
                      </tr>
                    ))}
                    {filteredLiveRecords.length === 0 && (
                      <tr><td colSpan={9} className="py-4 text-center text-[#6B7280]">No Tracking Data</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
            <div className="space-y-2 rounded-lg border border-[#D6DEE8] bg-white p-2 lg:col-span-8">
              <SectionHeaderBlock
                title="Live Tank Movement (Z1 → Z2 → Z3 → Z4 → Z5 → Z6 → Z7)"
                subtitle="Configured seven-zone live tank status"
                icon={Layers}
                compact
              />
              <div className="bg-white p-2.5">
                <div className="flex flex-wrap items-center justify-between gap-1">
                  {movementZones.map((z, idx) => {
                    const isCur = currentCoreZone === z.id
                    const isDone = visitedCoreSet.has(z.id) && !isCur
                    return (
                      <div key={z.id} className="flex min-w-[74px] flex-1 items-center gap-1">
                        <div
                          className={`min-w-0 flex-1 rounded-md border px-1.5 py-1.5 text-center text-xs ${
                            isCur
                              ? 'border-[#F47700] bg-[#FFF1E5] font-bold text-[#F47700]'
                              : isDone
                                ? 'border-[#16A34A]/40 bg-[#16A34A]/10 text-[#16A34A]'
                                : 'border-[#E5E7EB] bg-white text-[#6B7280]'
                          }`}
                        >
                          <div className="text-[11px] font-bold">{z.id}</div>
                          <div className="truncate text-[10px]">{z.name}</div>
                        </div>
                        {idx < movementZones.length - 1 && (
                          <span className="shrink-0 text-xs font-bold text-[#F47700]" aria-hidden="true">→</span>
                        )}
                      </div>
                    )
                  })}
                </div>
              </div>
            </div>

            <div className="rounded-lg border border-[#E5E7EB] bg-white p-2.5 lg:col-span-4">
              <div className="mb-1.5 flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-[#202124]">
                <span>Alerts &amp; Overdue</span>
                <span className={`rounded-full px-2 py-0.5 text-[10px] ${overdueRows.length > 0 ? 'bg-rose-100 text-[#DC2626]' : 'bg-emerald-100 text-[#16A34A]'}`}>
                  {overdueRows.length} Overdue
                </span>
              </div>
              {overdueRows.length > 0 ? (
                <div className="space-y-1 text-xs">
                  {overdueRows.slice(0, 3).map((r, i) => (
                    <div key={i} className="flex items-center justify-between rounded bg-rose-50 px-2 py-1">
                      <span className="font-bold text-[#DC2626]">{r.basket_id} ({r.current_zone})</span>
                      <span>{r.actual_duration} / {r.duration_limit}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="py-2 text-center text-xs text-[#6B7280]">No overdue baskets detected.</div>
              )}
            </div>
          </div>
        </div>
      </SectionCard>

      {/* 4. FIVE LIVE CAMERA FEEDS */}
      <SectionCard
        title="Five Live Camera Feeds"
        subtitle="CAM-01 to CAM-05 with Saved Zone Overlays"
        icon={Video}
        right={<Link to="/camera" className="font-semibold text-[#F47700] hover:underline">Camera Management →</Link>}
      >
        <div className="grid grid-cols-1 gap-2.5 p-3 sm:grid-cols-2 lg:grid-cols-5">
          {CAMERA_SLOTS.map((cam) => (
            <DashboardCameraTile
              key={cam.camera_id}
              cam={cam}
              runtimeCam={runtimeCamMap[cam.camera_id] || camHealthMap[cam.camera_id]}
              zones={overlayMap[cam.camera_id]}
              onFullscreen={setFullscreenCam}
            />
          ))}
        </div>
      </SectionCard>

      {/* 5. TANK & WATER CARE (5 Compact Tank-Status Panels: Z1, Z4, Z5, Z6, Z7) */}
      <SectionCard title="Tank &amp; Water Care" subtitle="5 monitored tanks (Z1, Z4, Z5, Z6, Z7)" icon={Droplets}>
        <div className="grid grid-cols-1 gap-2.5 p-3 sm:grid-cols-2 lg:grid-cols-5">
          {waterCareTanks.map((t) => {
            const stateChip =
              t.water_state === 'OVERDUE'
                ? 'bg-rose-100 text-[#DC2626]'
                : t.water_state === 'REPLACEMENT_DUE'
                  ? 'bg-[#FFF1E5] text-[#D96500]'
                  : t.water_state === 'OK'
                    ? 'bg-emerald-100 text-[#16A34A]'
                    : 'bg-[#E9EAEC] text-[#6B7280]'
            return (
              <div key={t.zone_id} className="rounded-lg border border-[#E5E7EB] bg-[#F3F4F6] p-2.5 text-xs">
                <div className="flex items-center justify-between gap-1">
                  <span className="truncate font-bold text-[#171717]">{t.zone_id} – {t.name}</span>
                  <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-bold text-[#202124]">
                    {t.occupancy != null && t.capacity != null ? `${t.occupancy}/${t.capacity}` : 'N/A'}
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-white">
                  <div className="h-full rounded-full bg-[#F47700]" style={{ width: `${t.pct}%` }} />
                </div>
                <div className="mt-2 space-y-1 text-[10px] text-[#6B7280]">
                  <div>Temp / pH / TDS: <strong className="text-[#202124]">{t.sensor_configured ? 'Active' : 'Not Configured'}</strong></div>
                  <div className="flex items-center justify-between">
                    <span>Water:</span>
                    <span className={`rounded px-1.5 py-0.5 font-bold ${stateChip}`}>{t.water_state}</span>
                  </div>
                  <div>Cleaning: <strong className="text-[#202124]">{t.cleaning_status}</strong></div>
                </div>
              </div>
            )
          })}
        </div>
      </SectionCard>

      {/* 6. RECENT DETECTION EVENTS */}
      <SectionCard
        title="Recent Detection Events"
        subtitle="Confirmed zone entry and exit logs"
        icon={ScanEye}
        right={
          <input
            type="text"
            value={eventSearch}
            onChange={(e) => setEventSearch(e.target.value)}
            placeholder="Search Basket / Zone..."
            className="input bg-white py-0.5 text-[11px] text-[#202124]"
          />
        }
      >
        <div className="overflow-x-auto p-2.5">
          <table className="w-full text-xs">
            <thead>
              <tr>
                <th>Time</th>
                <th>Event</th>
                <th>Basket ID</th>
                <th>Camera</th>
                <th>Zone</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {filteredEvents.slice(0, 6).map((ev) => (
                <tr key={ev.id}>
                  <td>{ev.time || '—'}</td>
                  <td className="font-semibold">{ev.event}</td>
                  <td className="font-bold text-[#F47700]">{ev.basket_id}</td>
                  <td>{ev.camera_id}</td>
                  <td>{ev.zone_id}</td>
                  <td>{ev.status}</td>
                </tr>
              ))}
              {filteredEvents.length === 0 && (
                <tr><td colSpan={6} className="py-4 text-center text-[#6B7280]">No Data</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </SectionCard>

      {/* 7. ALERTS & ESCALATIONS + 8. REPORTS & ANALYTICS */}
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
        <SectionCard
          title="Alerts &amp; Escalations"
          subtitle="Acknowledge, Resolve, Assign, Escalate"
          icon={BellRing}
          className="lg:col-span-8"
          right={
            <button type="button" onClick={openAlertHistory} className="font-semibold text-[#F47700] hover:underline">
              View History →
            </button>
          }
        >
          <div className="overflow-x-auto p-2.5">
            <table className="w-full text-xs">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Severity</th>
                  <th>Alert</th>
                  <th>Target</th>
                  <th>Owner</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {(overview?.alerts || []).slice(0, 5).map((a) => (
                  <tr key={a.alert_key}>
                    <td>{a.occurred_at || '—'}</td>
                    <td>
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        a.severity === 'CRITICAL' ? 'bg-rose-100 text-[#DC2626]' : 'bg-[#FFF1E5] text-[#D96500]'
                      }`}>
                        {a.severity}
                      </span>
                    </td>
                    <td className="max-w-[170px] truncate" title={a.message}>{a.message}</td>
                    <td>{a.basket_id || a.zone_id || a.camera_id || '—'}</td>
                    <td>{a.assigned_owner || '—'}</td>
                    <td className="font-semibold">{a.status}</td>
                    <td className="space-x-1">
                      {a.status === 'ACTIVE' && (
                        <button type="button" onClick={() => handleAlertAction(a, 'acknowledge')} className="rounded bg-[#F47700] px-2 py-0.5 text-[10px] font-bold text-white">
                          Acknowledge
                        </button>
                      )}
                      {a.status !== 'RESOLVED' && (
                        <button type="button" onClick={() => handleAlertAction(a, 'resolve')} className="rounded bg-[#16A34A] px-2 py-0.5 text-[10px] font-bold text-white">
                          Resolve
                        </button>
                      )}
                      {a.status !== 'ESCALATED' && a.status !== 'RESOLVED' && (
                        <button type="button" onClick={() => handleAlertAction(a, 'escalate')} className="rounded bg-[#171717] px-2 py-0.5 text-[10px] font-bold text-white">
                          Escalate
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {(overview?.alerts || []).length === 0 && (
                  <tr><td colSpan={7} className="py-4 text-center text-[#6B7280]">No active operational alerts.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </SectionCard>

        <SectionCard title="Reports &amp; Analytics" subtitle="Compact module navigation" icon={ChartNoAxesCombined} className="lg:col-span-4">
          <div className="grid grid-cols-2 gap-2 p-2.5 text-center text-xs">
            {[
              { label: 'Production', to: '/reports', icon: BarChart3, bg: '#FFF1E5', color: '#F47700' },
              { label: 'Traceability', to: '/batches', icon: Package, bg: '#F3F4F6', color: '#242424' },
              { label: 'Tank Water', to: '/live', icon: RcplTankIcon, bg: '#FFF7E8', color: '#D96500' },
              { label: 'Digital Log', to: '/digital-dashboard', icon: FileSpreadsheet, bg: '#E9EAEC', color: '#171717' },
            ].map((item) => {
              const Icon = item.icon
              return (
                <Link
                  key={item.label}
                  to={item.to}
                  className="flex flex-col items-center gap-1.5 rounded-lg border border-[#E5E7EB] p-2.5 font-semibold text-[#202124] hover:border-[#F47700]"
                  style={{ backgroundColor: item.bg }}
                >
                  <Icon size={18} style={{ color: item.color }} />
                  <span>{item.label}</span>
                </Link>
              )
            })}
          </div>
        </SectionCard>
      </div>

      {/* 9. BASKET IMAGE CAPTURE (Below Tank & Water Care) */}
      <SectionCard
        title="Basket Image Capture"
        subtitle="Latest HD evidence frames"
        icon={ImagePlus}
        right={<Link to="/basket-evidence" className="font-semibold text-[#F47700] hover:underline">Open Gallery →</Link>}
      >
        <div className="grid grid-cols-1 gap-2.5 p-3 sm:grid-cols-2 lg:grid-cols-5">
          {(overview?.evidence_strip || []).map((ev) => (
            <div key={ev.id} className="overflow-hidden rounded-lg border border-[#E5E7EB] bg-[#F3F4F6]">
              <div className="relative aspect-video bg-[#171717]">
                {ev.image_url ? (
                  <img src={ev.image_url} alt={ev.basket_id} className="h-full w-full object-cover" loading="lazy" />
                ) : (
                  <div className="flex h-full items-center justify-center text-xs text-slate-400">
                    {ev.capture_status || 'No Evidence'}
                  </div>
                )}
              </div>
              <div className="space-y-0.5 p-2 text-[11px]">
                <div className="font-bold text-[#202124]">Basket ID: {ev.basket_id}</div>
                <div className="text-[#6B7280]">Batch: {ev.batch_id || '—'}</div>
                <div className="text-[#6B7280]">Zone: {ev.zone_id} ({ev.camera_id})</div>
                <div className="text-[#6B7280]">Time: {ev.captured_at || '—'}</div>
                <button
                  type="button"
                  onClick={() => setSelectedEvidence(ev)}
                  className="mt-1 w-full rounded bg-[#171717] py-1 text-center text-[11px] font-bold text-white hover:bg-[#F47700]"
                >
                  Full Image View
                </button>
              </div>
            </div>
          ))}
          {(overview?.evidence_strip || []).length === 0 && (
            <div className="col-span-full py-5 text-center text-xs text-[#6B7280]">
              No HD Basket Image Captures recorded yet.
            </div>
          )}
        </div>
      </SectionCard>

      {selectedEvidence && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4" onClick={() => setSelectedEvidence(null)}>
          <div className="max-h-[90vh] w-full max-w-3xl overflow-auto rounded-2xl bg-white p-5" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between border-b border-[#E5E7EB] pb-2">
              <div className="text-sm font-bold">{selectedEvidence.basket_id} — {selectedEvidence.zone_id} ({selectedEvidence.event_type})</div>
              <button type="button" onClick={() => setSelectedEvidence(null)} className="rounded p-1 text-[#6B7280] hover:bg-[#F3F4F6]"><X size={18} /></button>
            </div>
            {selectedEvidence.image_url ? (
              <img src={selectedEvidence.image_url} alt={selectedEvidence.basket_id} className="max-h-[70vh] w-full rounded-xl bg-[#171717] object-contain" />
            ) : (
              <div className="rounded-xl bg-[#F3F4F6] p-8 text-center text-xs text-[#6B7280]">Image unavailable</div>
            )}
          </div>
        </div>
      )}

      {fullscreenCam && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4" onClick={() => setFullscreenCam(null)}>
          <div className="w-full max-w-4xl overflow-hidden rounded-2xl bg-white" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between bg-[#171717] px-4 py-3 text-white">
              <span className="text-sm font-bold">{fullscreenCam.camera_id} — {fullscreenCam.label}</span>
              <button type="button" onClick={() => setFullscreenCam(null)} className="rounded p-1 text-slate-300 hover:text-white"><X size={18} /></button>
            </div>
            <div className="aspect-video bg-[#171717]">
              {fullscreenCam.online ? (
                <StreamImg src={fullscreenCam.streamUrl} alt={fullscreenCam.camera_id} className="h-full w-full object-contain" />
              ) : (
                <div className="flex h-full items-center justify-center text-sm text-slate-400">Camera is {fullscreenCam.status}</div>
              )}
            </div>
          </div>
        </div>
      )}

      {alertHistoryOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={() => setAlertHistoryOpen(false)}>
          <div className="max-h-[85vh] w-full max-w-3xl overflow-auto rounded-2xl bg-white p-5" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between border-b border-[#E5E7EB] pb-2">
              <h3 className="text-sm font-bold">Alert Lifecycle History</h3>
              <button type="button" onClick={() => setAlertHistoryOpen(false)} className="rounded p-1 text-[#6B7280] hover:bg-[#F3F4F6]"><X size={18} /></button>
            </div>
            <table className="w-full text-xs">
              <thead><tr><th>Alert Key</th><th>Status</th><th>Owner</th><th>Updated</th></tr></thead>
              <tbody>
                {alertHistory.map((h) => (
                  <tr key={h.id}>
                    <td className="font-semibold">{h.alert_key}</td>
                    <td>{h.status}</td>
                    <td>{h.assigned_owner || h.acknowledged_by || h.resolved_by || '—'}</td>
                    <td>{h.updated_at || '—'}</td>
                  </tr>
                ))}
                {alertHistory.length === 0 && (
                  <tr><td colSpan={4} className="py-6 text-center text-[#6B7280]">No alert lifecycle history recorded.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
