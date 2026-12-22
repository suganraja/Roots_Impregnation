import StreamImg from '../StreamImg.jsx'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, useAuth, useLive } from '../api.jsx'
import { useLiveMonitoringState } from '../liveMonitoringState.jsx'
import LiveZoneOverlay from './LiveZoneOverlay.jsx'
import { formatIST, parseTimestamp } from '../time.js'
import { PageHeader } from './common.jsx'
import { Banner } from './ui.jsx'
import {
  GLOBAL_LIVE_REPORT_COLUMNS,
  normalizeGlobalLiveReport,
} from './globalLiveReport.js'
import {
  Activity, Boxes, Camera, CheckCircle2, Clock3,
  FileSpreadsheet, Layers3, Package, Radio, RefreshCw, ShieldAlert,
} from 'lucide-react'

const CAMERA_IDS = ['CAM-01', 'CAM-02', 'CAM-03', 'CAM-04', 'CAM-05']
const REFRESH_INTERVAL_MS = 2000
const REPORT_REFRESH_INTERVAL_MS = 15000
const MAX_RETRY_DELAY_MS = 30000

export function hasAlternativeRouteConflict(requiredZones = []) {
  return requiredZones.includes('Z6') && requiredZones.includes('Z7')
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
    ['report', reportPath, normalizeGlobalLiveReport],
  ]

  const activeRequests = includeReport
    ? requests
    : requests.filter(([key]) => key !== 'report')
  const failures = await Promise.all(activeRequests.map(async ([key, path, transform]) => {
    if (signal?.aborted) return null
    onEndpointStatus?.(key, { state: 'loading', error: '' })
    try {
      const data = await request(path, {
        signal,
        timeoutMs: key === 'report' ? 20000 : 12000,
      })
      if (signal?.aborted) return null
      updateState(key, transform ? transform(data) : data)
      onEndpointStatus?.(key, {
        state: 'ready',
        error: '',
        lastSuccessAt: new Date().toISOString(),
      })
      return null
    } catch (error) {
      if (signal?.aborted || error?.name === 'AbortError') return null
      const message = error?.message || 'Refresh failed'
      onEndpointStatus?.(key, { state: 'error', error: message })
      return `${key}: ${message}`
    }
  }))

  return failures.filter(Boolean)
}

function CameraCard({ camera, zones, zonesStatus }) {
  const imageRef = useRef(null)
  const width = camera.frame_width || 640
  const height = camera.frame_height || 360
  const detections = camera.detections || []
  const lastFrame = parseTimestamp(camera.last_frame_at)
  const frameIsStale = camera.status === 'CONNECTED'
    && (!lastFrame || Date.now() - lastFrame.getTime() > 15000)
  const displayStatus = frameIsStale
    ? 'RECONNECTING'
    : camera.status === 'CONNECTED' && !camera.last_frame_at
      ? 'DISCONNECTED'
      : camera.status || 'DISCONNECTED'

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
      <div className="relative overflow-hidden bg-slate-950">
        <StreamImg
          ref={imageRef}
          src={`/api/global-live/cameras/${camera.camera_id}/stream`}
          alt={`${camera.camera_id} live feed`}
          className="block h-auto w-full"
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
          preserveAspectRatio="none"
          className="pointer-events-none absolute inset-0 h-full w-full"
          aria-label={`${camera.camera_id} YOLO detections`}
        >
          {detections.map(detection => {
            const [x1, y1, x2, y2] = detection.bbox
            const color = detection.class_name === 'loaded_basket' ? '#22c55e' : '#f59e0b'
            const identity = detection.basket_id
              ? `${detection.batch_id || 'Batch pending'} · ${detection.basket_id}`
              : 'Identity pending'
            const label = `${detection.class_name === 'loaded_basket' ? 'Loaded' : 'Unloaded'} · ${Math.round(detection.confidence * 100)}% · T${detection.tracker_id} · ${identity}`
            return (
              <g key={`${detection.tracker_session}:${detection.tracker_id}`}>
                <rect x={x1} y={y1} width={x2 - x1} height={y2 - y1} fill="none" stroke={color} strokeWidth="3" />
                <text x={x1} y={Math.max(14, y1 - 5)} fill="white" stroke="#111827" strokeWidth="3" paintOrder="stroke" fontSize="13">
                  {label}
                </text>
              </g>
            )
          })}
        </svg>
      </div>
      <div className="flex flex-wrap justify-between gap-2 border-t border-slate-100 px-4 py-2 text-xs text-slate-500">
        <span>Last frame: {camera.last_frame_at ? formatIST(camera.last_frame_at) : 'Waiting for frame'}</span>
        <span>{detections.length} tracked basket{detections.length === 1 ? '' : 's'}</span>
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
    cameras, zonesByCamera, batches, baskets, process, timeline, selectedBasketId,
    basketDetail,
  } = globalState
  const report = globalState.report || {
    columns: GLOBAL_LIVE_REPORT_COLUMNS,
    rows: [],
  }
  const [error, setError] = useState('')
  const [endpointStatuses, setEndpointStatuses] = useState(() => Object.fromEntries(
    ['cameras', 'zonesByCamera', 'batches', 'baskets', 'process', 'timeline', 'report']
      .map(key => [key, { state: 'idle', error: '', lastSuccessAt: null }]),
  ))
  const [busy, setBusy] = useState('')
  const [routeDraft, setRouteDraft] = useState([])
  const [reportFilterDraft, setReportFilterDraft] = useState({
    date_from: '',
    date_to: '',
    q: '',
  })
  const [reportFilters, setReportFilters] = useState({})
  const refreshTimer = useRef(null)
  const refreshController = useRef(null)
  const canResolve = ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)
  const routeUnavailable = Boolean(routeDraft?.some(zoneId => (
    process?.availability?.some(item => (
      item.zone_id === zoneId
      && ['CLEANING', 'MAINTENANCE', 'UNAVAILABLE', 'UNKNOWN', 'NOT_CONFIGURED'].includes(item.status)
    ))
  )))
  const routeAlternativeInvalid = hasAlternativeRouteConflict(routeDraft)
  const reportQuery = new URLSearchParams(
    Object.entries(reportFilters).filter(([, value]) => String(value || '').trim()),
  ).toString()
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
      clearTimeout(refreshTimer.current)
      refreshTimer.current = setTimeout(() => refresh({ includeReport: false }), 300)
    })
    return () => {
      clearTimeout(refreshTimer.current)
      refreshTimer.current = null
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
          title="Global LIVE production summary"
          note="Current persisted batch, basket, process and camera status"
          icon={Radio}
        />
        <div className="rd-metrics-grid">
          {[
            ['Active batches', process?.active_batches_count ?? '—', 'Currently active production batches', Boxes, 'orange'],
            ['Active baskets', process?.active_baskets_count ?? '—', 'Persisted baskets currently active', Package, 'teal'],
            ['In-progress baskets', process?.in_progress_baskets_count ?? '—', 'Basket process visits in progress', Activity, 'blue'],
            ['Pending process', process?.pending_process_count ?? '—', 'Required process steps still pending', Clock3, 'purple'],
            ['Completed baskets', process?.completed_baskets_count ?? '—', 'Persisted completed basket records', CheckCircle2, 'green'],
            ['Identity holds', process?.identity_hold_count ?? '—', 'Basket identity held for reliable matching', ShieldAlert, 'rose'],
            ['Z1 LIFO holds', process?.lifo_hold_count ?? '—', 'Latched physical exit-order violations', ShieldAlert, 'rose'],
            ['Completed processes', process?.completed_count ?? '—', 'Recorded completed process routes', Layers3, 'teal'],
            ['Elapsed production', formatElapsedSeconds(process?.total_elapsed_s), 'Recorded production elapsed time', Clock3, 'blue'],
            ['Connected cameras', endpointStatuses.cameras.state === 'ready'
              ? cameras.filter(camera => camera.status === 'CONNECTED').length
              : '—', 'Configured cameras reporting connected', Camera, 'green'],
          ].map(([label, value, note, Icon, tone], index) => (
            <article key={label} className={`rd-metric rd-tone-${tone}`}>
              <div className="flex items-start justify-between gap-3">
                <span className="rd-metric-icon"><Icon size={20} strokeWidth={1.9} /></span>
                <span className="rd-metric-index">{String(index + 1).padStart(2, '0')}</span>
              </div>
              <div className="mt-5">
                <p className="rd-metric-label">{label}</p>
                <p className="rd-metric-value">{value}</p>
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

      <section className="rd-section rd-activity-section">
        <DashboardSectionHeading
          title="Global basket identity and process"
          note="Persisted basket identity, current position and process state"
          icon={Package}
        />
        <div className="rd-table-panel">
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500">
                <tr>{['Batch ID', 'Basket ID', 'Current camera', 'Current tank', 'Last processed tank', 'Loaded / unloaded', 'Process status', 'Tracking', 'Elapsed', 'Required process'].map(label =>
                  <th key={label} className="px-4 py-3">{label}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {baskets.map(basket => (
                  <tr key={basket.basket_id}>
                    <td className="px-4 py-3">{basket.batch_id || '—'}</td>
                    <td className="px-4 py-3 font-semibold">
                      <button
                        type="button"
                        className="text-orange-700 underline decoration-dotted underline-offset-2"
                        onClick={() => updateGlobalState('selectedBasketId', basket.basket_id)}
                      >
                        {basket.basket_id}
                      </button>
                    </td>
                    <td className="px-4 py-3">{basket.current_camera_id || '—'}</td>
                    <td className="px-4 py-3">
                      {basket.current_zone || (basket.previous_zone
                        ? `Between zones (from ${basket.previous_zone})`
                        : 'Between zones')}
                    </td>
                    <td className="px-4 py-3">{basket.last_processed_tank || '—'}</td>
                    <td className="px-4 py-3">{basket.basket_state?.replaceAll('_', ' ') || 'Unknown'}</td>
                    <td className="px-4 py-3">{basket.status}</td>
                    <td className="px-4 py-3">{basket.tracking_status}</td>
                    <td className="px-4 py-3">{formatElapsedSeconds(basket.total_duration_s)}</td>
                    <td className="px-4 py-3">
                      {basket.required_process_complete === null
                        ? 'Route not configured'
                        : basket.required_process_complete ? 'Complete' : 'Incomplete'}
                    </td>
                  </tr>
                ))}
                {!baskets.length && (
                  <tr><td className="px-4 py-5 text-slate-500" colSpan="10">
                    {endpointStatuses.baskets.error
                      || (endpointStatuses.baskets.state === 'ready'
                        ? 'No persisted baskets yet.'
                        : 'Waiting for basket records')}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      {basketDetail && (
        <section className="rd-section rd-activity-section">
          <DashboardSectionHeading
            title="Basket movement history"
            note={`${basketDetail.basket_id} · ${basketDetail.batch_id || 'No batch'}`}
            icon={Activity}
            action={(
              <button type="button" className="btn btn-ghost" onClick={() => updateGlobalState('selectedBasketId', '')}>
                Close
              </button>
            )}
          />
          <div className="rd-panel !p-0 overflow-hidden">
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
                <span className="text-sm text-amber-700">No required tank route configured.</span>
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
                        <td className="px-2 py-2">{visit.zone_id}</td>
                        <td className="px-2 py-2">{visit.camera_id}</td>
                        <td className="px-2 py-2">{visit.entry_at}</td>
                        <td className="px-2 py-2">{visit.exit_at || 'In progress'}</td>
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
                      <td className="px-2 py-2">{link.first_seen_at}</td>
                      <td className="px-2 py-2">{link.last_seen_at}</td>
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

      <section className="rd-section rd-activity-section">
        <DashboardSectionHeading
          title="Two-basket batch tracking"
          note="Confirmed basket assignments for each persisted batch"
          icon={Boxes}
        />
        <div className="rd-table-panel">
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500">
                <tr>{['Batch ID', 'Status', 'Confirmed baskets', 'Slot 1', 'Slot 2'].map(label =>
                  <th key={label} className="px-4 py-3">{label}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {batches.map(batch => (
                  <tr key={batch.batch_id}>
                    <td className="px-4 py-3 font-semibold">{batch.batch_id}</td>
                    <td className="px-4 py-3">{batch.status}</td>
                    <td className="px-4 py-3">{batch.basket_count} / 2</td>
                    {[1, 2].map(slot => {
                      const member = batch.baskets?.find(item => item.slot === slot)
                      return <td key={slot} className="px-4 py-3">{member?.basket_id || 'Waiting for basket'}</td>
                    })}
                  </tr>
                ))}
                {!batches.length && (
                  <tr><td className="px-4 py-5 text-slate-500" colSpan={5}>
                    {endpointStatuses.batches.error
                      || (endpointStatuses.batches.state === 'ready'
                        ? 'No persisted batches yet.'
                        : 'Waiting for batch records')}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section className="rd-section rd-activity-section">
        <DashboardSectionHeading
          title="Global LIVE report"
          note="Chronological confirmed tank visits; open visits have no exit or actual duration yet."
          icon={FileSpreadsheet}
          action={(
            <div className="flex gap-2">
              <button type="button" className="btn btn-ghost" onClick={refresh}>Refresh report</button>
              <a className="btn btn-primary" href={reportExportHref}>Export CSV</a>
            </div>
          )}
        />
        <div className="rd-panel !p-0 overflow-hidden">
          <div className="grid gap-3 border-b border-slate-200 p-4 sm:grid-cols-2 xl:grid-cols-4">
            <label className="text-xs font-semibold text-slate-600">
              From date
              <input
                type="date"
                className="input mt-1 w-full"
                value={reportFilterDraft.date_from}
                onChange={event => setReportFilterDraft(previous => ({
                  ...previous,
                  date_from: event.target.value,
                }))}
              />
            </label>
            <label className="text-xs font-semibold text-slate-600">
              To date
              <input
                type="date"
                className="input mt-1 w-full"
                value={reportFilterDraft.date_to}
                onChange={event => setReportFilterDraft(previous => ({
                  ...previous,
                  date_to: event.target.value,
                }))}
              />
            </label>
            <label className="text-xs font-semibold text-slate-600">
              Batch ID / Basket ID
              <input
                type="search"
                className="input mt-1 w-full"
                value={reportFilterDraft.q}
                onChange={event => setReportFilterDraft(previous => ({
                  ...previous,
                  q: event.target.value,
                }))}
                placeholder="Search either ID"
              />
            </label>
            <button
              type="button"
              className="btn btn-primary self-end"
              onClick={() => setReportFilters({
                date_from: reportFilterDraft.date_from,
                date_to: reportFilterDraft.date_to,
                q: reportFilterDraft.q.trim(),
              })}
            >
              Apply filters
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-[1100px] text-left text-xs">
              <thead className="bg-slate-50 text-slate-500">
                <tr>{report.columns.map(column => <th key={column} className="px-3 py-3">{column}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {report.rows.map((row, index) => (
                  <tr key={`${row['Basket ID']}-${index}`}>
                    {report.columns.map(column => <td key={column} className="px-3 py-3">{formatReportValue(column, row[column])}</td>)}
                  </tr>
                ))}
                {!report.rows.length && (
                  <tr><td colSpan={11} className="px-3 py-5 text-slate-500">
                    {endpointStatuses.report.error
                      || (endpointStatuses.report.state === 'ready'
                        ? 'No report rows.'
                        : 'Waiting for production report')}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section className="rd-section">
        <DashboardSectionHeading
          title="Factory process timeline"
          note="Recorded basket movement and process events"
          icon={Clock3}
        />
        <div className="rd-panel">
          <ol className="max-h-72 space-y-2 overflow-auto text-sm">
            {timeline.map((event, index) => (
              <li key={`${event.basket_id}-${event.event_type}-${event.occurred_at}-${index}`} className="flex flex-wrap gap-x-3 border-l-2 border-orange-400 pl-3">
                <time className="text-xs text-slate-500">{formatIST(event.occurred_at)}</time>
                <strong>{event.basket_id}</strong>
                <span>{event.batch_id || ''}</span>
                <span>{event.event_type}</span>
                <span>{event.zone_id || ''}</span>
              </li>
            ))}
            {!timeline.length && (
              <li className="text-slate-500">
                {endpointStatuses.timeline.error
                  || (endpointStatuses.timeline.state === 'ready'
                    ? 'No process events recorded.'
                    : 'Waiting for process timeline')}
              </li>
            )}
          </ol>
        </div>
      </section>
    </div>
  )
}
