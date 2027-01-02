import StreamImg from '../StreamImg.jsx'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtDur, useAuth, useLive } from '../api.jsx'
import { useLiveMonitoringState } from '../liveMonitoringState.jsx'
import LiveZoneOverlay from './LiveZoneOverlay.jsx'
import GlobalLiveReportModal from './GlobalLiveReportModal.jsx'
import EvidenceLightbox from './EvidenceLightbox.jsx'
import { WATER_MONITORED_ZONES } from './TankWaterMonitoring.jsx'
import { formatDateTime, formatIST, parseTimestamp } from '../time.js'
import { PageHeader } from './common.jsx'
import { Banner, StatusBadge, ZoneChip } from './ui.jsx'
import {
  GLOBAL_LIVE_REPORT_COLUMNS,
  normalizeGlobalLiveReport,
} from './globalLiveReport.js'
import {
  Activity, AlertTriangle, Boxes, Camera, CheckCircle2, Clock3,
  Droplets, FileSpreadsheet, Image as ImageIcon, Layers3, Package, Radio, RefreshCw, ShieldAlert,
} from 'lucide-react'

const CAMERA_IDS = ['CAM-01', 'CAM-02', 'CAM-03', 'CAM-04', 'CAM-05']
const REFRESH_INTERVAL_MS = 2000
const REPORT_REFRESH_INTERVAL_MS = 15000
const MAX_RETRY_DELAY_MS = 30000
const RECORDS_REFRESH_EVENTS = new Set([
  'z1_first_basket_waiting',
  'z1_first_basket_relinked',
  'z1_second_basket_hold',
  'basket_created',
  'batch_created',
  'zone_entry',
  'zone_transition',
  'zone_exit',
  'process_completed',
  'batch_completed',
  'basket_completed',
  'identity_review',
  'identity_resolved',
  'basket_route_updated',
  'z1_timeout',
])

export function hasAlternativeRouteConflict(requiredZones = []) {
  // Z6 (Cold) + Z7 (Hot) rendum allowed; alternative conflict illa
  return false
}

function DashboardSectionHeading({ title, note, icon: Icon, action }) {
  return (
    <div className="rd-section-heading">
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

function formatReportValue(column, value) {
  if (value == null || value === '') return '—'
  if (column === 'Entry' || column === 'Exit') return formatIST(value)
  return value
}

export function formatRecordsFetchError(requestError) {
  if (requestError?.status === 401) {
    return 'Authentication required (401) — please sign in again.'
  }
  if (requestError?.status === 403) {
    return 'Permission denied (403) — insufficient role privileges.'
  }
  if (requestError?.status === 404 || requestError?.message === 'Not found') {
    return 'Global LIVE Records unavailable — backend API route may be unavailable.'
  }
  if (requestError?.status >= 500) {
    return `Backend server error (${requestError.status}) while loading Global LIVE Records.`
  }
  return requestError?.message || 'Global LIVE records could not be loaded.'
}

export function formatEndpointError(error) {
  if (error?.status === 401) return 'Authentication required (401) — please sign in again.'
  if (error?.status === 403) return 'Permission denied (403) — insufficient role privileges.'
  if (error?.status === 404 || error?.message === 'Not found') {
    return 'Endpoint unavailable (404) — backend service may need restart.'
  }
  if (error?.status >= 500) return `Backend server error (${error.status}) — check server logs.`
  return error?.message || 'Refresh failed'
}

export async function refreshGlobalLiveData(
  request,
  updateState,
  reportFilters = {},
  { signal, onEndpointStatus, includeReport = true } = {},
) {
  const reportQuery = new URLSearchParams(
    Object.entries(reportFilters).filter(([, value]) => String(value || '').trim()),
  ).toString()
  const reportPath = `/api/global-live/runtime/reports${reportQuery ? `?${reportQuery}` : ''}`
  const requests = [
    ['cameras', '/api/global-live/runtime/cameras'],
    ['zonesByCamera', '/api/global-live/cameras', rows => Object.fromEntries(rows.map(row => [
      row.id || row.camera_id,
      (row.zones || []).filter(zone => zone.is_active && zone.points?.length >= 3),
    ]))],
    ['batches', '/api/global-live/runtime/batches'],
    ['baskets', '/api/global-live/runtime/baskets'],
    ['process', '/api/global-live/runtime/process/status'],
    ['timeline', '/api/global-live/runtime/process/timeline?limit=80'],
    ['waterStatus', '/api/global-live/water/status', res => res?.items || []],
    ['recentEvidence', '/api/global-live/evidence/recent?limit=12'],
    ['alerts', '/api/global-live/runtime/alerts?limit=30'],
    ['report', reportPath, normalizeGlobalLiveReport],
  ]

  const activeRequests = includeReport
    ? requests
    : requests.filter(([key]) => key !== 'report')
  // Bound concurrency to 2 so polling never starves the browser's 6-connection HTTP/1.1 limit
  // while 5 persistent MJPEG camera streams are open simultaneously.
  const failures = []
  let nextIndex = 0
  const workerCount = Math.min(2, activeRequests.length)
  const runWorker = async () => {
    while (nextIndex < activeRequests.length) {
      const idx = nextIndex++
      const [key, path, transform] = activeRequests[idx]
      if (signal?.aborted) return
      onEndpointStatus?.(key, { state: 'loading', error: '' })
      try {
        const data = await request(path, {
          signal,
          timeoutMs: key === 'report' ? 20000 : 12000,
        })
        if (signal?.aborted) return
        updateState(key, transform ? transform(data) : data)
        onEndpointStatus?.(key, {
          state: 'ready',
          error: '',
          lastSuccessAt: new Date().toISOString(),
        })
      } catch (error) {
        if (signal?.aborted || error?.name === 'AbortError') return
        const message = formatEndpointError(error)
        onEndpointStatus?.(key, { state: 'error', error: message })
        failures.push(`${key}: ${message}`)
      }
    }
  }
  await Promise.all(Array.from({ length: workerCount }, () => runWorker()))

  return failures
}

function CameraCard({ camera, zones, zonesStatus }) {
  const imageRef = useRef(null)
  const width = camera.frame_width || 640
  const height = camera.frame_height || 360
  const detections = camera.detections || []
  const lastFrame = parseTimestamp(camera.last_frame_at)
  const streamStatus = camera.camera_stream_status
  const frameIsStale = (streamStatus === 'ONLINE' || camera.status === 'CONNECTED')
    && (!lastFrame || Date.now() - lastFrame.getTime() > 15000)
  const displayStatus = streamStatus === 'STALE' || frameIsStale
    ? 'STALE'
    : streamStatus === 'ONLINE'
      ? 'CONNECTED'
      : streamStatus === 'ERROR'
        ? 'ERROR'
        : streamStatus === 'CONNECTING'
          ? 'CONNECTING'
          : streamStatus === 'RECONNECTING'
            ? 'RECONNECTING'
            : camera.status === 'CONNECTED' && !camera.last_frame_at
              ? 'CONNECTING'
              : camera.status || 'OFFLINE'

  return (
    <article className="rd-panel !p-0 overflow-hidden">
      <header className="rd-panel-heading !mb-0 border-b border-slate-100 px-4 py-3">
        <div>
          <h3>{camera.camera_id}</h3>
          <p>
            {zonesStatus.state === 'error'
              ? 'Zones unavailable'
              : zonesStatus.state !== 'ready'
                ? 'Saved zones pending'
                : zones.map(zone => zone.zone_id).join(', ') || 'No saved zones'}
          </p>
        </div>
        <span className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${
          displayStatus === 'CONNECTED' ? 'bg-emerald-100 text-emerald-800'
            : displayStatus === 'ERROR' ? 'bg-red-100 text-red-800'
              : displayStatus === 'RECONNECTING' ? 'bg-amber-100 text-amber-800'
              : 'bg-amber-100 text-amber-800'
        }`}>{displayStatus}</span>
      </header>
      <div className="relative aspect-video w-full overflow-hidden bg-slate-950">
        <StreamImg
          ref={imageRef}
          src={`/api/global-live/cameras/${camera.camera_id}/stream`}
          alt={`${camera.camera_id} live feed`}
          className="block h-full w-full object-contain"
          onError={event => {
            event.currentTarget.dataset.streamError = 'true'
          }}
          onLoad={event => {
            delete event.currentTarget.dataset.streamError
          }}
        />
        <LiveZoneOverlay imageRef={imageRef} zones={zones} />
        <svg
          viewBox={`0 0 ${width} ${height}`}
          preserveAspectRatio="xMidYMid meet"
          className="pointer-events-none absolute inset-0 z-20 h-full w-full"
          aria-label={`${camera.camera_id} YOLO detections`}
        >
          {(() => {
            const placedLabels = []
            const intersects = (a, b) => (
              a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y
            )
            return detections.map(detection => {
              const bbox = detection?.bbox
              if (!Array.isArray(bbox) || bbox.length < 4) return null
              const [rawX1, rawY1, rawX2, rawY2] = bbox.map(Number)
              if (![rawX1, rawY1, rawX2, rawY2].every(Number.isFinite)) return null
              const x1 = Math.max(0, Math.min(width, rawX1))
              const y1 = Math.max(0, Math.min(height, rawY1))
              const x2 = Math.max(0, Math.min(width, rawX2))
              const y2 = Math.max(0, Math.min(height, rawY2))
              if (x2 <= x1 || y2 <= y1) return null

              const review = detection.identity_status === 'IDENTITY_REVIEW'
                || detection.identity_status === 'IDENTITY_UNCERTAIN'
              const hasId = Boolean(detection.basket_id)
              const loaded = detection.class_name === 'loaded_basket'
              const boxColor = review ? '#DC2626'
                : !hasId ? '#19E112'
                  : loaded ? '#19E112' : '#F59E0B'
              const panelBg = review ? '#FEE2E2'
                : !hasId ? '#19E112'
                  : loaded ? '#19E112' : '#FEF3C7'
              const panelBorder = review ? '#DC2626'
                : !hasId ? '#19E112'
                  : loaded ? '#19E112' : '#D97706'
              const textColor = review ? '#7F1D1D'
                : !hasId ? '#052E16'
                  : loaded ? '#052E16' : '#78350F'
              const classShort = loaded ? 'LOADED' : 'EMPTY'
              const classFull = loaded ? 'LOADED BASKET' : 'UNLOADED BASKET'
              const secondary = detection.zone_id ? `${classShort} | ${detection.zone_id}` : classShort
              const lines = review
                ? [
                  ...(hasId ? [{ text: `BATCH: ${detection.batch_id || 'PENDING'}`, bold: true }] : []),
                  ...(hasId ? [{ text: `BASKET: ${detection.basket_id}`, bold: true }] : []),
                  { text: hasId ? `IDENTITY UNCERTAIN | ${secondary}` : 'IDENTITY UNCERTAIN', bold: !hasId },
                ]
                : hasId
                  ? [
                    { text: `BATCH: ${detection.batch_id || 'PENDING'}`, bold: true },
                    { text: `BASKET: ${detection.basket_id}`, bold: true },
                    { text: secondary, bold: false },
                  ]
                  : [
                    { text: 'IDENTITY PENDING', bold: true },
                    { text: classFull, bold: false },
                  ]

              // Compact sizing: ~11 CSS px primary text, snug panel width, crisp 3 px border
              const u = Math.max(1, width / 560)
              const fontSize = Math.round(11 * u)
              const smallFontSize = Math.round(9.5 * u)
              const lineH = Math.round(13.5 * u)
              const padX = Math.round(6 * u)
              const padY = Math.round(4 * u)
              const cornerR = Math.round(4 * u)
              const gap = Math.round(3 * u)
              const maxChars = Math.max(...lines.map(l => l.text.length))
              const panelW = Math.min(width - 2 * gap, Math.round(maxChars * (fontSize * 0.56) + padX * 2))
              const panelH = lines.length * lineH + padY * 2

              // Candidate positions: above box, below box, inside top of box
              const clampX = Math.max(gap, Math.min(width - panelW - gap, x1))
              const candidatesY = [
                y1 - panelH - gap,
                y2 + gap,
                y1 + gap,
              ].map(y => Math.max(gap, Math.min(height - panelH - gap, y)))

              let panelY = candidatesY[0]
              for (const cy of candidatesY) {
                const cand = { x: clampX, y: cy, w: panelW, h: panelH }
                if (!placedLabels.some(prev => intersects(cand, prev))) {
                  panelY = cy
                  break
                }
              }
              let finalBox = { x: clampX, y: panelY, w: panelW, h: panelH }
              if (placedLabels.some(prev => intersects(finalBox, prev))) {
                const altDown = Math.min(height - panelH - gap, panelY + panelH + gap)
                const altUp = Math.max(gap, panelY - panelH - gap)
                if (!placedLabels.some(prev => intersects({ ...finalBox, y: altDown }, prev))) {
                  panelY = altDown
                } else if (!placedLabels.some(prev => intersects({ ...finalBox, y: altUp }, prev))) {
                  panelY = altUp
                }
                finalBox = { x: clampX, y: panelY, w: panelW, h: panelH }
              }
              placedLabels.push(finalBox)

              return (
                <g key={`${detection.tracker_session}:${detection.tracker_id}`}>
                  <rect
                    x={x1} y={y1} width={x2 - x1} height={y2 - y1}
                    rx={cornerR} ry={cornerR}
                    fill="none" stroke={boxColor} strokeWidth="4"
                    vectorEffect="non-scaling-stroke"
                  />
                  <rect
                    x={clampX} y={panelY} width={panelW} height={panelH}
                    rx={cornerR} ry={cornerR} fill={panelBg} fillOpacity="0.95"
                    stroke={panelBorder} strokeWidth="1.5"
                    vectorEffect="non-scaling-stroke"
                  />
                  {lines.map((line, index) => (
                    <text
                      key={index}
                      x={clampX + padX}
                      y={panelY + padY + (index + 1) * lineH - Math.round(3 * u)}
                      fill={textColor}
                      fontSize={line.bold ? fontSize : smallFontSize}
                      fontWeight={line.bold ? '700' : '600'}
                      fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                    >
                      {line.text}
                    </text>
                  ))}
                </g>
              )
            })
          })()}
        </svg>
      </div>
      <div className="flex flex-wrap justify-between gap-2 border-t border-slate-100 px-4 py-2 text-xs text-slate-500">
        <span>Last frame: {camera.last_frame_at ? formatIST(camera.last_frame_at) : 'Waiting for frame'}</span>
        <span>{detections.length} tracked basket{detections.length === 1 ? '' : 's'}</span>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-slate-100 bg-slate-50/70 px-4 py-1.5 text-[11px] font-mono text-slate-600">
        <span>Cam {camera.camera_fps != null ? `${Number(camera.camera_fps).toFixed(1)} fps` : 'NOT AVAILABLE'}</span>
        <span>AI {camera.inference_fps != null ? `${Number(camera.inference_fps).toFixed(1)} fps` : 'NOT AVAILABLE'}</span>
        <span>{camera.inference_latency_ms != null ? `${Math.round(Number(camera.inference_latency_ms))} ms` : 'NOT AVAILABLE'}</span>
        <span>Lag {camera.ai_lag_s != null ? `${Number(camera.ai_lag_s).toFixed(1)} s` : 'NOT AVAILABLE'}</span>
        <span>AI Skipped {camera.dropped_frames != null ? camera.dropped_frames : 'NOT AVAILABLE'}</span>
        <span>Seq {camera.sequence != null ? camera.sequence : 'NOT AVAILABLE'}</span>
      </div>
    </article>
  )
}

function formatElapsedSeconds(value) {
  const seconds = Number(value)
  if (!Number.isFinite(seconds)) return '—'
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const remaining = total % 60
  return `${hours}h ${minutes}m ${remaining}s`
}

export default function GlobalLiveDashboard({ showCameraPreviews = true } = {}) {
  const { user } = useAuth()
  const { subscribe } = useLive()
  const { globalState, updateGlobalState, globalRefreshInFlight } = useLiveMonitoringState()
  const {
    cameras, zonesByCamera, process, records,
    selectedBatchId, batchDetail, selectedBasketId, basketDetail,
    waterStatus: rawWaterStatus = [], recentEvidence = null, alerts: alertsPayload = null,
  } = globalState
  const waterStatus = (Array.isArray(rawWaterStatus) ? rawWaterStatus : [])
    .filter(item => WATER_MONITORED_ZONES.includes(item.zone_id))
  const [showHistoricalAlerts, setShowHistoricalAlerts] = useState(false)
  const alerts = Array.isArray(alertsPayload) ? alertsPayload : (alertsPayload?.items || [])
  const historicalAlertsCount = Array.isArray(alertsPayload) ? 0 : (alertsPayload?.historical_count || 0)
  const [historicalAlerts, setHistoricalAlerts] = useState([])
  const isAdmin = user?.role === 'ADMIN' || user?.role === 'SUPER_ADMIN'
  const [selectedWaterZone, setSelectedWaterZone] = useState(null)
  const [waterHistory, setWaterHistory] = useState([])
  const [waterLimitHours, setWaterLimitHours] = useState('')
  const [waterSaving, setWaterSaving] = useState(false)
  const [error, setError] = useState('')
  const [recordsError, setRecordsError] = useState('')
  const [recordsLoading, setRecordsLoading] = useState(false)
  const [endpointStatuses, setEndpointStatuses] = useState(() => Object.fromEntries(
    ['cameras', 'zonesByCamera', 'process', 'waterStatus', 'recentEvidence', 'alerts']
      .map(key => [key, { state: 'idle', error: '', lastSuccessAt: null }]),
  ))
  const [busy, setBusy] = useState('')
  const [selectedEvidenceIndex, setSelectedEvidenceIndex] = useState(null)
  const [routeDraft, setRouteDraft] = useState([])
  const [reportFilterDraft, setReportFilterDraft] = useState({
    date_from: '',
    date_to: '',
    q: '',
    search_batch: '',
    search_basket: '',
    camera: '',
    zone: '',
    process_status: '',
    tracking_status: '',
    visit_status: '',
    duration_status: '',
    sort_by: 'entry_time',
    sort_dir: 'desc',
  })
  const [reportFilters, setReportFilters] = useState({})
  const [recordsPage, setRecordsPage] = useState(1)
  const [recordsRefreshTick, setRecordsRefreshTick] = useState(0)
  const [exportScope, setExportScope] = useState('all')
  const refreshTimer = useRef(null)
  const pendingRecordsRefresh = useRef(false)
  const refreshController = useRef(null)
  const canResolve = ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)
  const routeUnavailable = Boolean(routeDraft?.some(zoneId => (
    process?.availability?.some(item => (
      item.zone_id === zoneId
      && ['CLEANING', 'MAINTENANCE', 'UNAVAILABLE', 'UNKNOWN', 'NOT_CONFIGURED'].includes(item.status)
    ))
  )))
  const routeAlternativeInvalid = hasAlternativeRouteConflict(routeDraft)
  const exportParams = {
    ...Object.fromEntries(
      Object.entries(reportFilters).filter(([, value]) => String(value || '').trim()),
    ),
    ...(exportScope === 'page' ? { scope: 'page', page: String(recordsPage), page_size: '50' } : {}),
  }
  const reportQuery = new URLSearchParams(exportParams).toString()
  const reportExportHref = `/api/global-live/runtime/reports/export.csv${reportQuery ? `?${reportQuery}` : ''}`

  useEffect(() => {
    setRouteDraft(basketDetail?.required_process_zones || [])
  }, [basketDetail])

  const updateEndpointStatus = useCallback((key, status) => {
    setEndpointStatuses(previous => ({
      ...previous,
      [key]: { ...previous[key], ...status },
    }))
  }, [])

  const refresh = useCallback(async ({ includeReport = true } = {}) => {
    if (globalRefreshInFlight.current) return
    globalRefreshInFlight.current = true
    const controller = new AbortController()
    refreshController.current = controller
    try {
      const failures = await refreshGlobalLiveData(
        api,
        updateGlobalState,
        reportFilters,
        {
          signal: controller.signal,
          onEndpointStatus: updateEndpointStatus,
          includeReport,
        },
      )
      if (!controller.signal.aborted) setError(failures.join('; '))
      return failures
    } finally {
      if (refreshController.current === controller) {
        refreshController.current = null
        globalRefreshInFlight.current = false
      }
    }
  }, [globalRefreshInFlight, reportFilters, updateEndpointStatus, updateGlobalState])

  useEffect(() => {
    let active = true
    let timer = null
    let failedRounds = 0
    let lastReportRefreshAt = 0
    const poll = async () => {
      const reportDue = Date.now() - lastReportRefreshAt >= REPORT_REFRESH_INTERVAL_MS
      const failures = await refresh({ includeReport: reportDue })
      if (!active) return
      if (failures === null || failures === undefined) {
        timer = setTimeout(poll, REFRESH_INTERVAL_MS)
        return
      }
      if (reportDue) lastReportRefreshAt = Date.now()
      if (failures.length) failedRounds = Math.min(failedRounds + 1, 6)
      else failedRounds = 0
      const delay = failures.length
        ? Math.min(REFRESH_INTERVAL_MS * (2 ** failedRounds), MAX_RETRY_DELAY_MS)
        : REFRESH_INTERVAL_MS
      timer = setTimeout(poll, delay)
    }
    poll()
    return () => {
      active = false
      clearTimeout(timer)
      refreshController.current?.abort()
    }
  }, [refresh])

  useEffect(() => {
    const unsubscribe = subscribe('global_live', message => {
      if (message.event === 'camera_update' || message.event === 'camera_status') {
        updateGlobalState('cameras', previous => previous.map(camera =>
          camera.camera_id === message.camera_id
            ? { ...camera, ...message }
            : camera
        ))
        if (message.event === 'camera_update') return
      }
      if (!message.event || RECORDS_REFRESH_EVENTS.has(message.event)) {
        pendingRecordsRefresh.current = true
      }
      clearTimeout(refreshTimer.current)
      refreshTimer.current = setTimeout(() => {
        refresh({ includeReport: false })
        if (pendingRecordsRefresh.current) {
          pendingRecordsRefresh.current = false
          setRecordsRefreshTick(tick => tick + 1)
        }
      }, 300)
    })
    return () => {
      clearTimeout(refreshTimer.current)
      refreshTimer.current = null
      pendingRecordsRefresh.current = false
      unsubscribe()
    }
  }, [refresh, subscribe, updateGlobalState])

  useEffect(() => {
    if (!selectedBasketId) {
      updateGlobalState('basketDetail', null)
      return
    }
    let active = true
    const controller = new AbortController()
    api(`/api/global-live/runtime/baskets/${encodeURIComponent(selectedBasketId)}`, {
      signal: controller.signal,
    })
      .then(detail => {
        if (active) updateGlobalState('basketDetail', detail)
      })
      .catch(requestError => {
        if (active && requestError?.name !== 'AbortError') {
          setError(requestError.message || 'Basket history could not be loaded.')
        }
      })
    return () => {
      active = false
      controller.abort()
    }
  }, [selectedBasketId, updateGlobalState])

  useEffect(() => {
    let active = true
    const controller = new AbortController()
    const query = new URLSearchParams({
      page: String(recordsPage),
      page_size: '50',
      ...(reportFilters.q ? { q: reportFilters.q } : {}),
      ...(reportFilters.search_batch ? { search_batch: reportFilters.search_batch } : {}),
      ...(reportFilters.search_basket ? { search_basket: reportFilters.search_basket } : {}),
      ...(reportFilters.date_from ? { date_from: reportFilters.date_from } : {}),
      ...(reportFilters.date_to ? { date_to: reportFilters.date_to } : {}),
      ...(reportFilters.camera ? { camera: reportFilters.camera } : {}),
      ...(reportFilters.zone ? { zone: reportFilters.zone } : {}),
      ...(reportFilters.process_status ? { process_status: reportFilters.process_status } : {}),
      ...(reportFilters.tracking_status ? { tracking_status: reportFilters.tracking_status } : {}),
      ...(reportFilters.visit_status ? { visit_status: reportFilters.visit_status } : {}),
      ...(reportFilters.duration_status ? { duration_status: reportFilters.duration_status } : {}),
      ...(reportFilters.sort_by ? { sort_by: reportFilters.sort_by } : {}),
      ...(reportFilters.sort_dir ? { sort_dir: reportFilters.sort_dir } : {}),
    }).toString()
    setRecordsLoading(true)
    setRecordsError('')
    api(`/api/global-live/runtime/records?${query}`, { signal: controller.signal })
      .then(data => {
        if (active) {
          updateGlobalState('records', data)
          setRecordsError('')
          setRecordsLoading(false)
        }
      })
      .catch(requestError => {
        if (active && requestError?.name !== 'AbortError') {
          setRecordsError(formatRecordsFetchError(requestError))
          setRecordsLoading(false)
        }
      })
    return () => { active = false; controller.abort() }
  }, [recordsPage, recordsRefreshTick, reportFilters, updateGlobalState])

  useEffect(() => {
    if (!selectedBatchId) {
      updateGlobalState('batchDetail', null)
      return
    }
    let active = true
    api(`/api/global-live/runtime/batches/${encodeURIComponent(selectedBatchId)}/details`)
      .then(detail => {
        if (active) updateGlobalState('batchDetail', detail)
      })
      .catch(requestError => {
        if (active) setError(requestError.message || 'Batch details could not be loaded.')
      })
    return () => { active = false }
  }, [selectedBatchId, updateGlobalState])

  useEffect(() => {
    if (!selectedWaterZone) {
      setWaterHistory([])
      return
    }
    setWaterLimitHours(
      selectedWaterZone.replacement_duration_s != null
        ? String(Math.round((selectedWaterZone.replacement_duration_s / 3600) * 100) / 100)
        : '',
    )
    let active = true
    api(`/api/global-live/water/history?zone_id=${encodeURIComponent(selectedWaterZone.zone_id)}&limit=30`)
      .then(res => {
        if (active) setWaterHistory(Array.isArray(res?.events) ? res.events : [])
      })
      .catch(() => {
        if (active) setWaterHistory([])
      })
    return () => { active = false }
  }, [selectedWaterZone])

  useEffect(() => {
    if (!showHistoricalAlerts) {
      setHistoricalAlerts([])
      return
    }
    let active = true
    api('/api/global-live/runtime/alerts?limit=50&include_historical=true')
      .then(res => {
        if (active) setHistoricalAlerts(Array.isArray(res?.items) ? res.items : [])
      })
      .catch(() => {
        if (active) setHistoricalAlerts([])
      })
    return () => { active = false }
  }, [showHistoricalAlerts])

  async function saveSelectedWaterConfig() {
    if (!selectedWaterZone || !isAdmin) return
    const raw = String(waterLimitHours ?? '').trim()
    const hours = raw === '' ? null : Number(raw)
    if (hours !== null && (!Number.isFinite(hours) || hours <= 0)) {
      setError(`Invalid replacement hours for ${selectedWaterZone.zone_id}`)
      return
    }
    setWaterSaving(true)
    try {
      await api(`/api/global-live/water/config/${encodeURIComponent(selectedWaterZone.zone_id)}`, {
        method: 'PUT',
        body: { replacement_duration_s: hours !== null ? Math.round(hours * 3600) : null },
      })
      await refresh({ includeReport: false })
      setSelectedWaterZone(null)
    } catch (requestError) {
      setError(requestError?.message || 'Failed to save tank water configuration.')
    } finally {
      setWaterSaving(false)
    }
  }

  async function saveBasketRoute() {
    if (!basketDetail) return
    setBusy(`route-${basketDetail.basket_id}`)
    try {
      const updated = await api(
        `/api/global-live/runtime/baskets/${encodeURIComponent(basketDetail.basket_id)}/route`,
        { method: 'PUT', json: { required_zones: routeDraft } },
      )
      updateGlobalState('basketDetail', previous => previous
        ? { ...previous, ...updated, process_route_configured: Boolean(updated.required_process_zones?.length) }
        : previous)
      await refresh()
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setBusy('')
    }
  }

  return (
    <div id="global-live-dashboard" className="rd-dashboard">
      <PageHeader
        eyebrow="RCPL GLOBAL LIVE"
        title="AI Process Dashboard"
        subtitle="Global LIVE basket identity, process status and production reports."
      >
        <button
          type="button"
          className="flex items-center gap-2 rounded-lg border border-white/15 bg-white/10 px-3 py-2 text-xs font-semibold text-slate-100 transition hover:bg-white/15 focus:outline-none focus-visible:ring-2 focus-visible:ring-orange-400"
          onClick={() => refresh()}
        >
          <RefreshCw size={15} /> Refresh
        </button>
      </PageHeader>

      {error && <Banner kind="error">{error}</Banner>}

      <section className="rd-section">
        <DashboardSectionHeading
          title="Operational summary"
          note="Verified Global LIVE production and duration metrics"
          icon={Radio}
        />
        <div className="rd-metrics-grid">
          {[
            ['Active batches', process?.active_batches_count ?? '—', 'Currently active production batches', Boxes],
            ['Active baskets', process?.active_baskets_count ?? '—', 'Persisted baskets currently active', Package],
            ['In-progress visits', process?.in_progress_visits_count ?? process?.in_progress_baskets_count ?? '—', 'Open confirmed tank visits', Activity],
            ['Completed baskets', process?.completed_baskets_count ?? '—', 'Persisted completed basket records', CheckCircle2],
            ['Identity holds', process?.identity_hold_count ?? '—', 'Basket identity held for reliable matching', ShieldAlert],
            ['Connected cameras', endpointStatuses.cameras.state === 'ready'
              ? `${cameras.filter(camera => camera.status === 'CONNECTED').length} / ${CAMERA_IDS.length}`
              : '—', 'Online / total configured cameras', Camera],
          ].map(([label, value, note, Icon], index) => (
            <article key={label} className="rd-metric rd-tone-orange">
              <div className="flex items-start justify-between gap-3">
                <span className="rd-metric-icon"><Icon size={20} strokeWidth={1.9} /></span>
                <span className="rd-metric-index">{String(index + 1).padStart(2, '0')}</span>
              </div>
              <div className="mt-5">
                <p className="rd-metric-label">{label}</p>
                <p className="rd-metric-value tabular-nums">{value}</p>
                <p className="rd-metric-note">{note}</p>
              </div>
            </article>
          ))}
        </div>
      </section>

      {showCameraPreviews && (
        <section className="rd-section">
          <DashboardSectionHeading
            title="Live camera feeds"
            note="CAM-01 to CAM-05 with saved factory-zone overlays"
            icon={Camera}
          />
          <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
            {CAMERA_IDS.map(cameraId => {
              const camera = cameras.find(row => row.camera_id === cameraId) || {
                camera_id: cameraId,
                status: endpointStatuses.cameras.state === 'error'
                  ? 'ERROR'
                  : endpointStatuses.cameras.state === 'ready' ? 'DISCONNECTED' : 'RECONNECTING',
                detections: [],
              }
              return (
                <CameraCard
                  key={cameraId}
                  camera={camera}
                  zones={zonesByCamera[cameraId] || []}
                  zonesStatus={endpointStatuses.zonesByCamera}
                />
              )
            })}
          </div>
        </section>
      )}

      <section className="rd-section" data-testid="ai-dashboard-evidence-overview">
        <DashboardSectionHeading
          title="Basket image evidence"
          note="Recent confirmed Entry and Exit evidence frames; click an image for full-resolution inspection"
          icon={ImageIcon}
        />
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {(recentEvidence?.items || []).map((ev, idx) => (
            <button
              key={ev.id}
              type="button"
              onClick={() => setSelectedEvidenceIndex(idx)}
              className="rd-panel !p-2.5 text-left transition hover:border-orange-300"
            >
              <div className="mb-1.5 flex items-center justify-between text-xs font-semibold text-slate-800">
                <span>{ev.event_type} · {ev.zone_id}</span>
                <span className="font-mono text-[11px] text-slate-500">{ev.camera_id}</span>
              </div>
              {ev.image_url ? (
                <img
                  src={ev.image_url}
                  alt={`${ev.basket_id || 'UNRESOLVED'} ${ev.event_type} ${ev.zone_id}`}
                  className="mb-2 h-28 w-full rounded border border-slate-200 bg-slate-900 object-cover"
                />
              ) : (
                <div className="mb-2 flex h-28 w-full items-center justify-center rounded border border-dashed border-slate-300 bg-slate-100 text-[11px] text-slate-500">
                  {ev.capture_status}
                </div>
              )}
              <div className="space-y-0.5 text-[11px] text-slate-600">
                <div className="font-mono font-semibold text-slate-800">
                  {ev.basket_id || 'UNRESOLVED'} · v{ev.visit_number ?? ev.visit_no ?? 1}
                </div>
                <div className="font-mono text-[10px] text-slate-500">
                  {ev.batch_id || 'No batch'} {(ev.original_width || ev.width) ? `· ${ev.original_width || ev.width}×${ev.original_height || ev.height}` : ''}
                </div>
                <div className="flex justify-between text-[10px]">
                  <span>{ev.captured_at || '—'}</span>
                  <span title={ev.verification_error || undefined}>
                    {ev.verification_status === 'MISSING EVIDENCE'
                      ? 'MISSING_EVIDENCE'
                      : ev.capture_status}
                  </span>
                </div>
              </div>
            </button>
          ))}
          {(!recentEvidence?.items || recentEvidence.items.length === 0) && (
            <div className="rd-panel col-span-full text-xs text-slate-500">
              {endpointStatuses.recentEvidence?.state === 'error'
                ? `Basket image evidence unavailable — ${endpointStatuses.recentEvidence.error}`
                : endpointStatuses.recentEvidence?.state === 'loading' || endpointStatuses.recentEvidence?.state === 'idle'
                  ? 'Loading basket image evidence…'
                  : 'No confirmed Entry/Exit image evidence captured yet.'}
            </div>
          )}
        </div>
        {selectedEvidenceIndex !== null && (
          <EvidenceLightbox
            items={recentEvidence?.items || []}
            initialIndex={selectedEvidenceIndex}
            onClose={() => setSelectedEvidenceIndex(null)}
          />
        )}
      </section>

      <section className="rd-section" data-testid="ai-dashboard-water-overview">
        <DashboardSectionHeading
          title="Tank water monitoring"
          note="Five-tank camera-observed water lifecycle (Z1, Z4, Z5, Z6, Z7; Drain Tanks Z2 & Z3 excluded)"
          icon={Droplets}
          action={(
            <Link to="/process" className="btn btn-ghost text-xs">
              Open Process Monitoring
            </Link>
          )}
        />
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
          {waterStatus.map(tank => {
            const rem = tank.remaining_or_overdue_s
            const remLabel = rem == null
              ? 'Not configured'
              : rem < 0
                ? `Overdue ${fmtDur(Math.abs(rem))}`
                : `Remaining ${fmtDur(rem)}`
            return (
              <button
                key={tank.zone_id}
                type="button"
                onClick={() => setSelectedWaterZone(tank)}
                className="rd-panel text-left transition hover:border-orange-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-orange-400"
              >
                <div className="flex items-center justify-between gap-1">
                  <ZoneChip id={tank.zone_id} />
                  <span className="font-mono text-[11px] text-slate-500">{tank.camera_id}</span>
                </div>
                <p className="mt-1.5 text-xs font-semibold text-slate-800">{tank.tank_name}</p>
                <div className="mt-2 flex flex-wrap items-center gap-1">
                  <StatusBadge status={tank.state || 'WATER_FILLED'} />
                </div>
                <dl className="mt-2 space-y-1 text-[11px] text-slate-600">
                  <div className="flex justify-between gap-1">
                    <dt>Status:</dt>
                    <dd className="font-medium">
                      {tank.verification_status === 'OBSERVER_OFFLINE' || tank.camera_offline
                        ? 'Observer Offline'
                        : tank.verification_status === 'VISUAL_UNCERTAIN' || tank.verification_required
                          ? 'Visual Uncertain'
                          : tank.verification_status === 'UNVERIFIED_STARTUP_DEFAULT' || tank.state === 'INITIAL_UNVERIFIED'
                            ? 'Unverified Startup Default'
                            : 'Camera Confirmed'}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-1">
                    <dt>Elapsed:</dt>
                    <dd className="font-mono">{tank.water_age_s != null ? fmtDur(tank.water_age_s) : '—'}</dd>
                  </div>
                  <div className="flex justify-between gap-1">
                    <dt>Limit:</dt>
                    <dd className="font-mono">{tank.replacement_duration_s != null ? fmtDur(tank.replacement_duration_s) : 'Not set'}</dd>
                  </div>
                  <div className="flex justify-between gap-1">
                    <dt>Window:</dt>
                    <dd className={`font-mono ${rem != null && rem < 0 ? 'text-red-700 font-semibold' : ''}`}>{remLabel}</dd>
                  </div>
                  <div className="flex justify-between gap-1">
                    <dt>Last refill:</dt>
                    <dd className="font-mono">{tank.refill_completed_at ? formatIST(tank.refill_completed_at) : '—'}</dd>
                  </div>
                  <div className="truncate text-[10px] text-slate-500">
                    Event: {tank.latest_event ? tank.latest_event.event_type : 'None'}
                  </div>
                </dl>
              </button>
            )
          })}
          {waterStatus.length === 0 && (
            <div className="rd-panel col-span-full text-xs text-slate-500">
              {endpointStatuses.waterStatus?.state === 'error'
                ? `Tank water monitoring unavailable — ${endpointStatuses.waterStatus.error}`
                : endpointStatuses.waterStatus?.state === 'loading' || endpointStatuses.waterStatus?.state === 'idle'
                  ? 'Loading tank water monitoring…'
                  : 'Tank water monitoring data unavailable.'}
            </div>
          )}
        </div>
      </section>

      <section className="rd-section" data-testid="ai-dashboard-operational-alerts">
        <DashboardSectionHeading
          title="Live operational alerts"
          note="Active camera, LIFO, capacity, identity, water, and evidence alerts (historical unresolved alerts separated)"
          icon={AlertTriangle}
          action={historicalAlertsCount > 0 ? (
            <button
              type="button"
              className="btn btn-ghost text-xs"
              onClick={() => setShowHistoricalAlerts(prev => !prev)}
            >
              {showHistoricalAlerts ? 'Hide historical' : `View historical (${historicalAlertsCount})`}
            </button>
          ) : null}
        />
        <div className="rd-panel space-y-2">
          {(showHistoricalAlerts ? historicalAlerts : alerts).map((alert, idx) => (
            <div
              key={`${alert.alert_type}-${alert.zone_id || ''}-${alert.basket_id || ''}-${idx}`}
              className={`flex flex-wrap items-center justify-between gap-2 rounded border px-3 py-2 text-xs ${
                alert.is_historical
                  ? 'border-slate-200 bg-slate-50 text-slate-700'
                  : alert.severity === 'error'
                    ? 'border-red-200 bg-red-50 text-red-900'
                    : 'border-amber-200 bg-amber-50 text-amber-900'
              }`}
            >
              <div className="flex items-center gap-2">
                <strong className="font-mono">{alert.alert_type}</strong>
                <span className="rounded bg-white/80 px-1.5 py-0.5 font-mono text-[10px] font-semibold">
                  {alert.status || (alert.is_historical ? 'HISTORICAL' : 'ACTIVE')}
                </span>
                <span>{alert.message}</span>
              </div>
              <span className="font-mono text-[11px]">
                {alert.camera_id || '—'} {alert.zone_id ? `· ${alert.zone_id}` : ''} {alert.occurred_at ? `· ${alert.occurred_at}` : ''} {alert.age_s != null ? `· ${fmtDur(alert.age_s)} ago` : ''}
              </span>
            </div>
          ))}
          {(showHistoricalAlerts ? historicalAlerts : alerts).length === 0 && (
            endpointStatuses.alerts?.state === 'error' ? (
              <p className="text-xs font-medium text-red-700" role="alert">
                Operational alerts unavailable — {endpointStatuses.alerts.error}
              </p>
            ) : endpointStatuses.alerts?.state === 'loading' || endpointStatuses.alerts?.state === 'idle' ? (
              <p className="text-xs text-slate-500">Loading operational alerts…</p>
            ) : (
              <p className="text-xs text-slate-500">
                No active operational alerts.{historicalAlertsCount > 0 ? ` (${historicalAlertsCount} historical unresolved)` : ''}
              </p>
            )
          )}
        </div>
      </section>

      <section className="rd-section rd-activity-section">
        <DashboardSectionHeading
          title="Global LIVE records"
          note="All historical and current Batch-Basket relationships"
          icon={Package}
          action={(
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" className="btn btn-ghost" onClick={() => setRecordsRefreshTick(tick => tick + 1)}>Refresh records</button>
              <select
                aria-label="Export scope"
                className="input !py-1.5 text-xs"
                value={exportScope}
                onChange={event => setExportScope(event.target.value)}
              >
                <option value="all">Export: All Filtered</option>
                <option value="page">Export: Current Page</option>
              </select>
              <a className="btn btn-primary" href={`/api/global-live/runtime/reports/export.xlsx${reportQuery ? `?${reportQuery}` : ''}`}>Export Excel</a>
              <a className="btn btn-primary" href={`/api/global-live/runtime/reports/export.pdf${reportQuery ? `?${reportQuery}` : ''}`}>Export PDF</a>
              <a className="btn btn-ghost" href={reportExportHref}>Export CSV</a>
            </div>
          )}
        />
        <div className="rd-panel mb-3 grid gap-3 md:grid-cols-3 xl:grid-cols-6">
          <label className="text-xs font-semibold text-neutral-600">
            Batch ID
            <input type="search" className="input mt-1 w-full" placeholder="Partial Batch ID" value={reportFilterDraft.search_batch}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, search_batch: event.target.value }))}/>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            Basket ID
            <input type="search" className="input mt-1 w-full" placeholder="Partial Basket ID" value={reportFilterDraft.search_basket}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, search_basket: event.target.value }))}/>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            From date
            <input type="date" className="input mt-1 w-full" value={reportFilterDraft.date_from}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, date_from: event.target.value }))}/>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            To date
            <input type="date" className="input mt-1 w-full" value={reportFilterDraft.date_to}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, date_to: event.target.value }))}/>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            Camera
            <select className="input mt-1 w-full" value={reportFilterDraft.camera}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, camera: event.target.value }))}>
              <option value="">All</option>{CAMERA_IDS.map(id => <option key={id} value={id}>{id}</option>)}
            </select>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            Zone
            <select className="input mt-1 w-full" value={reportFilterDraft.zone}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, zone: event.target.value }))}>
              <option value="">All</option>{['Z1','Z2','Z3','Z4','Z5','Z6','Z7'].map(id => <option key={id} value={id}>{id}</option>)}
            </select>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            Process
            <select className="input mt-1 w-full" value={reportFilterDraft.process_status}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, process_status: event.target.value }))}>
              <option value="">All</option><option>ACTIVE</option><option>COMPLETED</option><option>HOLD</option>
            </select>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            Tracking
            <select className="input mt-1 w-full" value={reportFilterDraft.tracking_status}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, tracking_status: event.target.value }))}>
              <option value="">All</option><option>TRACKING</option><option>LOST</option><option>IDENTITY_HOLD</option>
            </select>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            Visit Status
            <select className="input mt-1 w-full" value={reportFilterDraft.visit_status}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, visit_status: event.target.value }))}>
              <option value="">All</option><option>In Progress</option><option>Completed</option><option>Limit Reached</option><option>Overdue</option>
            </select>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            Duration
            <select className="input mt-1 w-full" value={reportFilterDraft.duration_status}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, duration_status: event.target.value }))}>
              <option value="">All</option><option>Within Limit</option><option>Limit Reached</option><option>Overdue</option>
            </select>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            Sort
            <select className="input mt-1 w-full" value={reportFilterDraft.sort_by}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, sort_by: event.target.value }))}>
              <option value="entry_time">Entry Time</option><option value="exit_time">Exit Time</option>
              <option value="actual_duration">Actual Duration</option><option value="batch_id">Batch ID</option>
              <option value="basket_id">Basket ID</option>
            </select>
          </label>
          <label className="text-xs font-semibold text-neutral-600">
            Direction
            <select className="input mt-1 w-full" value={reportFilterDraft.sort_dir}
              onChange={event => setReportFilterDraft(previous => ({ ...previous, sort_dir: event.target.value }))}>
              <option value="desc">Descending</option><option value="asc">Ascending</option>
            </select>
          </label>
          <div className="flex flex-wrap items-end gap-2">
            <button type="button" className="btn btn-primary" onClick={() => { setRecordsPage(1); setReportFilters({ ...reportFilterDraft, q: reportFilterDraft.q.trim(), search_batch: reportFilterDraft.search_batch.trim(), search_basket: reportFilterDraft.search_basket.trim() }) }}>Apply Filters</button>
            <button type="button" className="btn btn-ghost" onClick={() => {
              const reset = { date_from:'', date_to:'', q:'', search_batch:'', search_basket:'', camera:'', zone:'', process_status:'', tracking_status:'', visit_status:'', duration_status:'', sort_by:'entry_time', sort_dir:'desc' }
              setReportFilterDraft(reset); setReportFilters(reset); setRecordsPage(1)
            }}>Reset Filters</button>
          </div>
        </div>
        {recordsError && (
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2" data-testid="records-error-banner">
            <Banner kind="error">{recordsError}</Banner>
            <button type="button" className="btn btn-ghost" onClick={() => setRecordsRefreshTick(tick => tick + 1)}>
              Retry Records
            </button>
          </div>
        )}
        <div className="rd-table-panel">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1000px] text-left text-xs">
              <thead className="bg-neutral-50 text-[11px] uppercase text-neutral-600">
                <tr>{[
                  'Batch ID', 'Basket ID', 'Camera', 'Current Zone', 'Entry Time',
                  'Exit Time', 'Actual Time / Duration', 'Duration Limit',
                  'Process Status', 'Tracking Status',
                ].map(label => <th key={label} className="whitespace-nowrap px-3 py-2.5 font-semibold">{label}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {(records?.items || []).map((row, index) => (
                  <tr key={`${row['Batch ID']}-${row['Basket ID']}-${index}`}>
                    <td className="whitespace-nowrap px-3 py-2.5 font-semibold">
                      {row['Batch ID'] && row['Batch ID'] !== 'PENDING' ? (
                        <button type="button" className="text-[#111111] underline decoration-[#FC5C02] underline-offset-2 hover:text-[#FC5C02]"
                          onClick={() => updateGlobalState('selectedBatchId', row['Batch ID'])}>
                          {row['Batch ID']}
                        </button>
                      ) : (
                        <span className="rounded bg-[#FFF7ED] px-1.5 py-0.5 text-[11px] font-semibold text-[#EA580C]">PENDING</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 font-semibold">
                      {row['Basket ID'] && !String(row['Basket ID']).startsWith('PENDING') ? (
                        <button type="button" className="text-[#111111] underline decoration-[#FC5C02] underline-offset-2 hover:text-[#FC5C02]"
                          onClick={() => updateGlobalState('selectedBasketId', row['Basket ID'])}>
                          {row['Basket ID']}
                        </button>
                      ) : (
                        <span className="font-mono text-[11px] text-[#737373]">{row['Basket ID'] || 'PENDING'}</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5">{row.Camera || '—'}</td>
                    <td className="whitespace-nowrap px-3 py-2.5">{row['Current Zone'] || 'Not Entered'}</td>
                    <td className="whitespace-nowrap px-3 py-2.5 tabular-nums">{row['Entry Time'] ? formatIST(row['Entry Time']) : 'Not Entered'}</td>
                    <td className="whitespace-nowrap px-3 py-2.5 tabular-nums">{row['Exit Time'] === 'In Progress' ? 'In Progress' : row['Exit Time'] ? formatIST(row['Exit Time']) : 'Not Entered'}</td>
                    <td className="whitespace-nowrap px-3 py-2.5 tabular-nums">{row['Actual Time / Duration'] == null ? '—' : formatElapsedSeconds(row['Actual Time / Duration'])}</td>
                    <td className="whitespace-nowrap px-3 py-2.5">{row['Duration Limit']}</td>
                    <td className="whitespace-nowrap px-3 py-2.5">{row['Process Status']}</td>
                    <td className="whitespace-nowrap px-3 py-2.5">{row['Tracking Status']}</td>
                  </tr>
                ))}
                {!records?.items?.length && (
                  <tr>
                    <td className="px-4 py-5 text-neutral-500" colSpan={10}>
                      {recordsLoading
                        ? 'Loading Global LIVE records…'
                        : recordsError
                          ? 'Global LIVE records could not be loaded.'
                          : 'No Global LIVE records.'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-between border-t border-neutral-100 px-4 py-3 text-xs text-neutral-600">
            <span className="tabular-nums">{records?.filtered_count ?? 0} matching records (of {records?.total ?? 0} total)</span>
            <div className="flex gap-2">
              <button type="button" className="btn btn-ghost" disabled={recordsPage <= 1}
                onClick={() => setRecordsPage(page => Math.max(1, page - 1))}>Previous</button>
              <span className="self-center tabular-nums">Page {recordsPage} of {records?.pages || 1}</span>
              <button type="button" className="btn btn-ghost"
                disabled={!records || recordsPage >= (records.pages || 1)}
                onClick={() => setRecordsPage(page => page + 1)}>Next</button>
            </div>
          </div>
        </div>
      </section>

      {batchDetail && (
        <section className="rd-section rd-activity-section">
          <DashboardSectionHeading
            title={`Batch details · ${batchDetail.batch_id}`}
            note="Batch information, basket assignments and production report"
            icon={Boxes}
            action={(
              <div className="flex gap-2">
                <a className="btn btn-ghost" href={`/api/global-live/runtime/batches/${encodeURIComponent(batchDetail.batch_id)}/report.pdf`}>Batch PDF</a>
                <a className="btn btn-primary" href={`/api/global-live/runtime/batches/${encodeURIComponent(batchDetail.batch_id)}/report.xlsx`}>Batch Excel</a>
                <a className="btn btn-ghost" href={`/api/global-live/runtime/batches/${encodeURIComponent(batchDetail.batch_id)}/report.csv`}>Batch CSV</a>
                <button type="button" className="btn btn-ghost" onClick={() => updateGlobalState('selectedBatchId', '')}>Close</button>
              </div>
            )}
          />
          <div className="rd-panel grid gap-3 md:grid-cols-3">
            <p><strong>Created:</strong> {batchDetail.created_at ? formatIST(batchDetail.created_at) : '—'}</p>
            <p><strong>Status:</strong> {batchDetail.status}</p>
            <p><strong>Capacity:</strong> {batchDetail.capacity}</p>
            <p><strong>Confirmed baskets:</strong> {batchDetail.confirmed_basket_count}</p>
            <p><strong>Pending slots:</strong> {batchDetail.pending_basket_slots}</p>
            <p><strong>Completion:</strong> {batchDetail.completion_status}</p>
            <details className="md:col-span-3 rounded-lg border border-slate-200 p-3">
              <summary className="cursor-pointer font-semibold">Advanced Details</summary>
              <pre className="mt-3 max-h-64 overflow-auto whitespace-pre-wrap text-xs">
                {JSON.stringify({
                  batch_id: batchDetail.batch_id,
                  status: batchDetail.status,
                  assignments: batchDetail.baskets,
                  completed_at: batchDetail.completed_at,
                  assignment_history: batchDetail.assignment_history || [],
                  event_timeline: batchDetail.event_timeline || [],
                  alerts: batchDetail.alerts || [],
                }, null, 2)}
              </pre>
            </details>
          </div>
        </section>
      )}

      {basketDetail && (
        <section className="rd-section rd-activity-section">
          <DashboardSectionHeading
            title="Basket movement history"
            note={`${basketDetail.basket_id} · ${basketDetail.batch_id || 'No batch'}`}
            icon={Activity}
            action={(
              <div className="flex flex-wrap gap-2">
                <a className="btn btn-ghost" href={`/api/global-live/runtime/baskets/${encodeURIComponent(basketDetail.basket_id)}/report.pdf`}>Basket PDF</a>
                <a className="btn btn-primary" href={`/api/global-live/runtime/baskets/${encodeURIComponent(basketDetail.basket_id)}/report.xlsx`}>Basket Excel</a>
                <a className="btn btn-ghost" href={`/api/global-live/runtime/baskets/${encodeURIComponent(basketDetail.basket_id)}/report.csv`}>Basket CSV</a>
                <button type="button" className="btn btn-ghost" onClick={() => updateGlobalState('selectedBasketId', '')}>Close</button>
              </div>
            )}
          />
          <div className="rd-panel !p-0 overflow-hidden">
            <details className="border-b border-slate-200 p-4">
              <summary className="cursor-pointer text-sm font-semibold">Advanced Details</summary>
              <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap text-xs">
                {JSON.stringify({
                  basket_id: basketDetail.basket_id,
                  batch_id: basketDetail.batch_id,
                  current_camera_id: basketDetail.current_camera_id,
                  current_zone: basketDetail.current_zone,
                  tracker_links: basketDetail.links || [],
                  process_state: basketDetail.process_state || {},
                  events: basketDetail.events || [],
                  identity_reviews: basketDetail.identity_reviews || [],
                  zone_config_history: basketDetail.zone_config_history || [],
                  review_required: basketDetail.review_required,
                  review_reason: basketDetail.review_reason,
                }, null, 2)}
              </pre>
            </details>
            <div className="border-b border-slate-200 p-4">
              <h4 className="text-sm font-semibold">Required process tanks</h4>
              <p className="mt-1 text-xs text-slate-500">
                Selected tanks may be visited in any order. Completion is recorded only after the configured route is completed and exited.
              </p>
              {basketDetail.route_configuration_error && (
                <p role="alert" className="mt-2 text-sm text-red-700">
                  Historical route warning: {basketDetail.route_configuration_error} The stored route has not been rewritten.
                </p>
              )}
              {(basketDetail.tracking_status === 'LIFO_HOLD' || basketDetail.process_hold) && (
                <p role="alert" className="mt-2 rounded-md border border-red-200 bg-red-50 p-2 text-sm text-red-800">
                  {basketDetail.process_hold?.observed_at
                    ? `Z1 LIFO hold latched at ${basketDetail.process_hold.observed_at}: `
                    : 'Z1 LIFO hold: '}
                  {basketDetail.process_hold?.reason
                    || basketDetail.process_hold_reason
                    || 'Physical slot exit order requires review.'}
                </p>
              )}
              <div className="mt-3 flex flex-wrap items-center gap-3">
              {['Z4', 'Z5', 'Z6', 'Z7'].map(zoneId => (
                <label key={zoneId} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={routeDraft.includes(zoneId)}
                    disabled={
                      !canResolve
                      || !basketDetail.process_route_editable
                      || (!routeDraft.includes(zoneId)
                        && ['CLEANING', 'MAINTENANCE', 'UNAVAILABLE', 'UNKNOWN', 'NOT_CONFIGURED'].includes(
                          process?.availability?.find(item => item.zone_id === zoneId)?.status,
                        ))
                      || busy === `route-${basketDetail.basket_id}`
                    }
                    onChange={event => setRouteDraft(previous => event.target.checked
                      ? [...previous, zoneId]
                      : previous.filter(item => item !== zoneId))}
                  />
                  {zoneId}
                </label>
              ))}
              {canResolve && basketDetail.process_route_editable && (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={
                    busy === `route-${basketDetail.basket_id}`
                    || routeUnavailable
                    || routeAlternativeInvalid
                  }
                  onClick={saveBasketRoute}
                >
                  Save route
                </button>
              )}
              {!basketDetail.process_route_configured && (
                <span className="text-sm text-amber-700">Automatic route: any Cold tank, then any Hot tank.</span>
              )}
              {routeUnavailable && (
                <span className="text-sm text-amber-700">
                  The draft includes a tank that is currently unavailable.
                </span>
              )}
              {routeAlternativeInvalid && (
                <span className="text-sm text-red-700">
                  Select Z6 or Z7, not both. Existing historical routes remain unchanged until edited.
                </span>
              )}
              </div>
            </div>
            <div className="grid gap-4 p-4 xl:grid-cols-2">
              <div className="overflow-x-auto">
                <h4 className="mb-2 text-sm font-semibold">Confirmed zone visits</h4>
                <table className="min-w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>{['Zone', 'Camera', 'Entry', 'Exit', 'Duration (s)', 'Config version'].map(label =>
                      <th key={label} className="px-2 py-2">{label}</th>)}</tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(basketDetail.visits || []).map((visit, index) => (
                      <tr key={`${visit.zone_id}-${visit.visit_no}-${index}`}>
                        <td className="px-2 py-2">
                          {visit.zone_id} · {visit.visit_no === 1 ? '1st Entry' : visit.visit_no === 2 ? '2nd Entry' : visit.visit_no === 3 ? '3rd Entry' : `${visit.visit_no}th Entry`}
                        </td>
                        <td className="px-2 py-2">{visit.camera_id}</td>
                        <td>{visit.entry_at ? formatDateTime(visit.entry_at) : '—'}</td>
                        <td>{visit.exit_at ? formatDateTime(visit.exit_at) : 'In progress'}</td>
                        <td className="px-2 py-2">{visit.duration_s ?? '—'}</td>
                        <td className="px-2 py-2">{visit.evidence?.zone_config_version ?? '—'}</td>
                      </tr>
                    ))}
                    {!basketDetail.visits?.length && (
                      <tr><td className="px-2 py-3 text-slate-500" colSpan={6}>No confirmed visits.</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
              <div className="max-h-80 overflow-auto">
                <h4 className="mb-2 text-sm font-semibold">Identity and process events</h4>
                <ol className="space-y-2 text-xs">
                  {(basketDetail.events || []).map((event, index) => (
                    <li key={`${event.event_type}-${event.occurred_at}-${index}`} className="border-l-2 border-orange-400 pl-3">
                      <time className="text-slate-500">{formatIST(event.occurred_at)}</time>
                      <div className="font-semibold">{event.event_type} · {event.zone_id || '—'}</div>
                    </li>
                  ))}
                  {!basketDetail.events?.length && <li className="text-slate-500">No recorded events.</li>}
                </ol>
              </div>
            </div>
            <div className="overflow-x-auto border-t border-slate-200 p-4">
              <h4 className="mb-2 text-sm font-semibold">Camera-local tracker session history</h4>
              <table className="min-w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-500">
                  <tr>{['Camera', 'Tracker session : ID', 'Generation', 'Link status', 'First seen', 'Last seen'].map(label =>
                    <th key={label} className="px-2 py-2">{label}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(basketDetail.links || []).map(link => (
                    <tr key={`${link.camera_id}-${link.local_track_id}-${link.link_generation}`}>
                      <td className="px-2 py-2">{link.camera_id}</td>
                      <td className="px-2 py-2 font-mono">{link.local_track_id}</td>
                      <td className="px-2 py-2">{link.link_generation}</td>
                      <td className="px-2 py-2">{link.link_status}</td>
                      <td className="px-2 py-2">{link.first_seen_at ? formatDateTime(link.first_seen_at) : '—'}</td>
                      <td className="px-2 py-2">{link.last_seen_at ? formatDateTime(link.last_seen_at) : '—'}</td>
                    </tr>
                  ))}
                  {!basketDetail.links?.length && (
                    <tr><td className="px-2 py-3 text-slate-500" colSpan={6}>No tracker links recorded.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}
      {selectedBatchId && (
        <GlobalLiveReportModal
          mode="batch"
          entityId={selectedBatchId}
          onClose={() => updateGlobalState('selectedBatchId', '')}
        />
      )}

      {selectedBasketId && (
        <GlobalLiveReportModal
          mode="basket"
          entityId={selectedBasketId}
          onClose={() => updateGlobalState('selectedBasketId', '')}
        />
      )}

      {selectedWaterZone && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" data-testid="tank-water-detail-modal">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-auto rounded-xl bg-white p-5 shadow-xl">
            <div className="flex items-start justify-between gap-3 border-b pb-3">
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  {selectedWaterZone.zone_id} · {selectedWaterZone.tank_name}
                </h3>
                <p className="text-xs text-slate-500">
                  Camera {selectedWaterZone.camera_id} · State: {selectedWaterZone.state}
                </p>
              </div>
              <button type="button" className="btn btn-ghost text-xs" onClick={() => setSelectedWaterZone(null)}>
                Close
              </button>
            </div>

            {isAdmin ? (
              <div className="mt-4 flex flex-wrap items-end gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
                <label className="text-xs font-semibold text-slate-700">
                  Replacement Limit (hours)
                  <input
                    type="number"
                    min="0.1"
                    step="0.5"
                    value={waterLimitHours}
                    onChange={e => setWaterLimitHours(e.target.value)}
                    className="input mt-1 block w-36"
                  />
                </label>
                <button
                  type="button"
                  disabled={waterSaving}
                  onClick={saveSelectedWaterConfig}
                  className="btn btn-primary"
                >
                  {waterSaving ? 'Saving…' : 'Save Limit'}
                </button>
              </div>
            ) : (
              <p className="mt-3 text-xs text-slate-500">
                Admin privileges are required to modify tank water replacement limits.
              </p>
            )}

            <div className="mt-4">
              <div className="mb-2 flex items-center justify-between">
                <h4 className="text-xs font-bold uppercase tracking-wide text-slate-600">Water Lifecycle Event History</h4>
                <Link to="/process" className="text-xs font-semibold text-orange-600 hover:underline">
                  Full Process Monitoring →
                </Link>
              </div>
              <div className="max-h-60 overflow-auto rounded border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr><th className="px-2 py-1.5">Time</th><th className="px-2 py-1.5">Event</th><th className="px-2 py-1.5">Camera</th></tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {waterHistory.map(ev => (
                      <tr key={ev.id}>
                        <td className="px-2 py-1.5 font-mono">{ev.occurred_at || '—'}</td>
                        <td className="px-2 py-1.5 font-semibold">{ev.event_type}</td>
                        <td className="px-2 py-1.5 font-mono">{ev.camera_id}</td>
                      </tr>
                    ))}
                    {waterHistory.length === 0 && (
                      <tr><td colSpan={3} className="px-2 py-3 text-center text-slate-400">No water lifecycle events recorded.</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
