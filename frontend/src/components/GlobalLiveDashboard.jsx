import { useCallback, useEffect, useRef, useState } from 'react'
import { api, useAuth, useLive } from '../api.jsx'
import { useLiveMonitoringState } from '../liveMonitoringState.jsx'
import LiveZoneOverlay from './LiveZoneOverlay.jsx'
import {
  GLOBAL_LIVE_REPORT_COLUMNS,
  normalizeGlobalLiveReport,
} from './globalLiveReport.js'

const CAMERA_IDS = ['CAM-01', 'CAM-02', 'CAM-03', 'CAM-04', 'CAM-05']
const AVAILABILITY_ZONES = ['Z4', 'Z5', 'Z6', 'Z7']

export async function refreshGlobalLiveData(request, updateState) {
  const requests = [
    ['cameras', '/api/global-live/runtime/cameras'],
    ['zonesByCamera', '/api/global-live/cameras', rows => Object.fromEntries(rows.map(row => [
      row.id || row.camera_id,
      (row.zones || []).filter(zone => zone.is_active && zone.points?.length >= 3),
    ]))],
    ['batches', '/api/global-live/runtime/batches'],
    ['baskets', '/api/global-live/runtime/baskets'],
    ['reviews', '/api/global-live/runtime/identity-reviews'],
    ['process', '/api/global-live/runtime/process/status'],
    ['timeline', '/api/global-live/runtime/process/timeline?limit=80'],
    ['report', '/api/global-live/runtime/reports', normalizeGlobalLiveReport],
  ]

  const failures = await Promise.all(requests.map(async ([key, path, transform]) => {
    try {
      const data = await request(path)
      updateState(key, transform ? transform(data) : data)
      return null
    } catch (error) {
      return `${key}: ${error.message || 'Refresh failed'}`
    }
  }))

  return failures.filter(Boolean)
}

function CameraCard({ camera, zones }) {
  const imageRef = useRef(null)
  const width = camera.frame_width || 640
  const height = camera.frame_height || 360
  const detections = camera.detections || []

  return (
    <article className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <header className="flex items-center justify-between gap-3 px-4 py-3">
        <div>
          <h3 className="font-semibold text-slate-900">{camera.camera_id}</h3>
          <p className="text-xs text-slate-500">{zones.map(zone => zone.zone_id).join(', ') || 'No saved zones'}</p>
        </div>
        <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${
          camera.status === 'CONNECTED' ? 'bg-emerald-100 text-emerald-800'
            : camera.status === 'ERROR' ? 'bg-red-100 text-red-800'
              : 'bg-amber-100 text-amber-800'
        }`}>{camera.status || 'DISCONNECTED'}</span>
      </header>
      <div className="relative overflow-hidden bg-slate-950">
        <img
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
      <div className="flex flex-wrap justify-between gap-2 px-4 py-2 text-xs text-slate-500">
        <span>Last frame: {camera.last_frame_at || 'Waiting for frame'}</span>
        <span>{detections.length} tracked basket{detections.length === 1 ? '' : 's'}</span>
      </div>
    </article>
  )
}

export default function GlobalLiveDashboard() {
  const { user } = useAuth()
  const { subscribe } = useLive()
  const { globalState, updateGlobalState, globalRefreshInFlight } = useLiveMonitoringState()
  const {
    cameras, zonesByCamera, batches, baskets, reviews, process, timeline, selectedBasketId,
    basketDetail, selection, availabilityReason,
  } = globalState
  const report = globalState.report || {
    columns: GLOBAL_LIVE_REPORT_COLUMNS,
    rows: [],
  }
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [routeDraft, setRouteDraft] = useState([])
  const [capacityDraft, setCapacityDraft] = useState({})
  const refreshTimer = useRef(null)
  const canResolve = ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)
  const alerts = [
    ...cameras
      .filter(camera => ['DISCONNECTED', 'ERROR'].includes(camera.status))
      .map(camera => ({
        key: `camera-${camera.camera_id}`,
        time: camera.last_frame_at,
        message: `${camera.camera_id} is ${camera.status.toLowerCase()}.`,
      })),
    ...timeline
      .filter(event => ['CAPACITY_REJECTED', 'TRANSITION_REJECTED'].includes(event.event_type))
      .map((event, index) => ({
        key: `${event.basket_id}-${event.event_type}-${event.occurred_at}-${index}`,
        time: event.occurred_at,
        message: `${event.event_type.replaceAll('_', ' ')} for ${event.basket_id} at ${event.zone_id || 'unknown zone'}.`,
      })),
  ]

  useEffect(() => {
    setRouteDraft(basketDetail?.required_process_zones || [])
  }, [basketDetail])

  const refresh = useCallback(async () => {
    if (globalRefreshInFlight.current) return
    globalRefreshInFlight.current = true
    try {
      const failures = await refreshGlobalLiveData(api, updateGlobalState)
      setError(failures.join('; '))
    } finally {
      globalRefreshInFlight.current = false
    }
  }, [globalRefreshInFlight, updateGlobalState])

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 2000)
    return () => clearInterval(timer)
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
      refreshTimer.current = setTimeout(refresh, 300)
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
    api(`/api/global-live/runtime/baskets/${encodeURIComponent(selectedBasketId)}`)
      .then(detail => {
        if (active) updateGlobalState('basketDetail', detail)
      })
      .catch(requestError => {
        if (active) setError(requestError.message || 'Basket history could not be loaded.')
      })
    return () => { active = false }
  }, [selectedBasketId, updateGlobalState])

  async function resolveReview(review, accepted) {
    const choice = selection[review.id] || review.candidate_basket_ids?.[0]
    if (accepted && !choice) {
      setError('Choose a basket before confirming this identity review.')
      return
    }
    setBusy(`review-${review.id}`)
    try {
      await api(`/api/global-live/runtime/identity-reviews/${review.id}/${accepted ? 'confirm' : 'reject'}`, {
        method: 'POST',
        ...(accepted ? { json: { basket_id: choice } } : {}),
      })
      await refresh()
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setBusy('')
    }
  }

  async function updateAvailability(zoneId, status) {
    setBusy(`availability-${zoneId}`)
    try {
      await api(`/api/global-live/runtime/process/availability/${zoneId}`, {
        method: 'PUT',
        json: { status, reason: availabilityReason[zoneId] || '' },
      })
      await refresh()
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setBusy('')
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

  async function updateCapacity(zoneId) {
    const raw = capacityDraft[zoneId] ?? process?.occupancy?.find(zone => zone.zone_id === zoneId)?.capacity
    const capacity = Number(raw)
    if (!Number.isInteger(capacity) || capacity < 1) {
      setError(`Enter a positive whole-number capacity for ${zoneId}.`)
      return
    }
    setBusy(`capacity-${zoneId}`)
    try {
      await api(`/api/global-live/runtime/process/capacity/${zoneId}`, {
        method: 'PUT',
        json: { capacity },
      })
      await refresh()
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setBusy('')
    }
  }

  return (
    <section id="global-live-dashboard" className="space-y-5 border-t border-slate-200 pt-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs font-bold tracking-widest text-orange-600">RCPL GLOBAL LIVE</p>
          <h2 className="mt-1 text-2xl font-bold text-slate-900">AI process dashboard</h2>
          <p className="mt-1 text-sm text-slate-600">Live detections and process records from the five configured cameras.</p>
        </div>
        <button type="button" className="btn btn-ghost" onClick={refresh}>Refresh</button>
      </div>

      {error && <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{error}</div>}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[
          ['Active baskets', process?.active_baskets?.length ?? '—'],
          ['Identity reviews', process?.identity_review_count ?? '—'],
          ['Completed processes', process?.completed_count ?? '—'],
          ['Camera channels', cameras.length || '—'],
        ].map(([label, value]) => (
          <div key={label} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-semibold tracking-wide text-slate-500">{label.toUpperCase()}</p>
            <p className="mt-2 text-2xl font-bold text-slate-900">{value}</p>
          </div>
        ))}
      </div>

      <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
        {CAMERA_IDS.map(cameraId => {
          const camera = cameras.find(row => row.camera_id === cameraId) || {
            camera_id: cameraId, status: 'DISCONNECTED', detections: [],
          }
          return <CameraCard key={cameraId} camera={camera} zones={zonesByCamera[cameraId] || []} />
        })}
      </div>

      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="border-b border-slate-200 px-4 py-3">
          <h3 className="font-semibold text-slate-900">Global basket identity and process</h3>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500">
              <tr>{['Batch ID', 'Basket ID', 'Current zone', 'Loaded / unloaded', 'Process status', 'Tracking', 'Required process'].map(label =>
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
                  <td className="px-4 py-3">{basket.current_zone || 'Between zones'}</td>
                  <td className="px-4 py-3">{basket.basket_state?.replaceAll('_', ' ') || 'Unknown'}</td>
                  <td className="px-4 py-3">{basket.status}</td>
                  <td className="px-4 py-3">{basket.tracking_status}</td>
                  <td className="px-4 py-3">
                    {basket.required_process_complete === null
                      ? 'Route not configured'
                      : basket.required_process_complete ? 'Complete' : 'Incomplete'}
                  </td>
                </tr>
              ))}
              {!baskets.length && <tr><td className="px-4 py-5 text-slate-500" colSpan="7">No persisted baskets yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>

      {basketDetail && (
        <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
            <div>
              <h3 className="font-semibold text-slate-900">Basket movement history</h3>
              <p className="text-sm text-slate-600">
                {basketDetail.basket_id} · {basketDetail.batch_id || 'No batch'}
              </p>
            </div>
            <button type="button" className="btn btn-ghost" onClick={() => updateGlobalState('selectedBasketId', '')}>
              Close
            </button>
          </div>
          <div className="border-b border-slate-200 p-4">
            <h4 className="text-sm font-semibold">Required process tanks</h4>
            <p className="mt-1 text-xs text-slate-500">
              Selected tanks may be visited in any order. Completion is recorded only after the configured route is completed and exited.
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-3">
              {['Z4', 'Z5', 'Z6', 'Z7'].map(zoneId => (
                <label key={zoneId} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={routeDraft.includes(zoneId)}
                    disabled={!canResolve || !basketDetail.process_route_editable || busy === `route-${basketDetail.basket_id}`}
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
                  disabled={busy === `route-${basketDetail.basket_id}`}
                  onClick={saveBasketRoute}
                >
                  Save route
                </button>
              )}
              {!basketDetail.process_route_configured && (
                <span className="text-sm text-amber-700">No required tank route configured.</span>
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
                    <time className="text-slate-500">{event.occurred_at}</time>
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
        </section>
      )}

      <div className="grid gap-5 xl:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-4">
          <h3 className="font-semibold text-slate-900">Factory availability and occupancy</h3>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {(process?.availability || []).map(item => (
              <div key={item.zone_id} className="rounded-lg border border-slate-100 p-3">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-sm">{item.zone_id}</strong>
                  <span className="text-xs text-slate-500">{item.status}</span>
                </div>
                {canResolve && (
                  <>
                    <input
                      className="input mt-2 w-full text-xs"
                      value={availabilityReason[item.zone_id] ?? ''}
                      onChange={event => updateGlobalState('availabilityReason', previous => ({ ...previous, [item.zone_id]: event.target.value }))}
                      placeholder="Cleaning / maintenance reason"
                      aria-label={`${item.zone_id} availability reason`}
                    />
                    <select
                      className="input mt-2 w-full text-xs"
                      value={item.status}
                      disabled={busy === `availability-${item.zone_id}`}
                      onChange={event => updateAvailability(item.zone_id, event.target.value)}
                      aria-label={`${item.zone_id} availability`}
                    >
                      <option value="AVAILABLE">Available</option>
                      <option value="UNAVAILABLE">Unavailable</option>
                      <option value="CLEANING">Under cleaning</option>
                    </select>
                  </>
                )}
              </div>
            ))}
          </div>
          <div className="mt-4 grid gap-2 sm:grid-cols-2">
            {(process?.occupancy || []).map(zone => (
              <div key={zone.zone_id} className="rounded-md bg-slate-50 px-3 py-2 text-sm">
                <div className="flex justify-between gap-2">
                  <span>{zone.zone_id} · {zone.name}</span>
                  <span>{zone.occupancy} / {zone.capacity_configured ? zone.capacity : 'Not configured'}</span>
                </div>
                {canResolve && ['Z4', 'Z5', 'Z6', 'Z7'].includes(zone.zone_id) && (
                  <div className="mt-2 flex items-center gap-2">
                    <label className="text-xs text-slate-600" htmlFor={`capacity-${zone.zone_id}`}>Capacity</label>
                    <input
                      id={`capacity-${zone.zone_id}`}
                      className="input w-20 text-xs"
                      type="number"
                      min="1"
                      step="1"
                      value={capacityDraft[zone.zone_id] ?? (zone.capacity ?? '')}
                      onChange={event => setCapacityDraft(previous => ({
                        ...previous,
                        [zone.zone_id]: event.target.value,
                      }))}
                      aria-label={`${zone.zone_id} capacity`}
                    />
                    <button
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy === `capacity-${zone.zone_id}` || !String(capacityDraft[zone.zone_id] ?? zone.capacity ?? '').trim()}
                      onClick={() => updateCapacity(zone.zone_id)}
                    >
                      Save
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-4">
          <h3 className="font-semibold text-slate-900">Identity review</h3>
          <div className="mt-3 space-y-3">
            {reviews.map(review => {
              const candidate = selection[review.id] || review.candidate_basket_ids?.[0] || ''
              const canConfirm = canResolve && review.review_type !== 'CAPACITY_REJECTION'
              return (
                <article key={review.id} className="rounded-lg border border-amber-200 bg-amber-50/50 p-3">
                  <div className="flex flex-wrap justify-between gap-2">
                    <strong className="text-sm">{review.review_type.replaceAll('_', ' ')}</strong>
                    <span className="text-xs text-slate-500">{review.status}</span>
                  </div>
                  <p className="mt-1 text-sm text-slate-700">{review.reason}</p>
                  {review.evidence && (
                    <p className="mt-1 text-xs text-slate-600">
                      {review.evidence.camera_id || 'Unknown camera'}
                      {review.evidence.zone_id ? ` · ${review.evidence.zone_id}` : ''}
                      {review.evidence.tracker ? ` · Tracker ${review.evidence.tracker}` : ''}
                    </p>
                  )}
                  {canResolve && review.status === 'PENDING' && review.review_type !== 'CAPACITY_REJECTION' && (
                    <select
                      className="input mt-2 w-full"
                      value={candidate}
                      onChange={event => updateGlobalState('selection', previous => ({ ...previous, [review.id]: event.target.value }))}
                      aria-label={`Basket for review ${review.id}`}
                    >
                      <option value="">Select basket</option>
                      {(review.candidate_basket_ids?.length
                        ? baskets.filter(basket => review.candidate_basket_ids.includes(basket.basket_id))
                        : baskets.filter(basket => basket.status === 'ACTIVE')
                      ).map(basket => <option key={basket.basket_id} value={basket.basket_id}>{basket.basket_id}</option>)}
                    </select>
                  )}
                  {canResolve && review.status === 'PENDING' && (
                    <div className="mt-2 flex gap-2">
                      {canConfirm && <button className="btn btn-primary" disabled={busy === `review-${review.id}`} onClick={() => resolveReview(review, true)}>Confirm</button>}
                      <button className="btn btn-ghost" disabled={busy === `review-${review.id}`} onClick={() => resolveReview(review, false)}>Reject / dismiss</button>
                    </div>
                  )}
                </article>
              )
            })}
            {!reviews.length && <p className="text-sm text-slate-500">No pending identity reviews.</p>}
          </div>
        </section>
      </div>

      <section className="rounded-xl border border-amber-200 bg-amber-50/60 p-4">
        <h3 className="font-semibold text-slate-900">Operational alerts</h3>
        <ul className="mt-3 space-y-2 text-sm">
          {alerts.map(alert => (
            <li key={alert.key} className="flex flex-wrap gap-x-3">
              <time className="text-xs text-slate-500">{alert.time || 'No frame received'}</time>
              <span>{alert.message}</span>
            </li>
          ))}
          {!alerts.length && <li className="text-slate-500">No camera or process alerts.</li>}
        </ul>
      </section>

      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="border-b border-slate-200 px-4 py-3">
          <h3 className="font-semibold text-slate-900">Two-basket batch tracking</h3>
        </div>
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
              {!batches.length && <tr><td className="px-4 py-5 text-slate-500" colSpan={5}>No persisted batches yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>

      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="border-b border-slate-200 px-4 py-3">
          <h3 className="font-semibold text-slate-900">Global LIVE report</h3>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-[1100px] text-left text-xs">
            <thead className="bg-slate-50 text-slate-500">
              <tr>{report.columns.map(column => <th key={column} className="px-3 py-3">{column}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {report.rows.map((row, index) => (
                <tr key={`${row['Basket ID']}-${index}`}>
                  {report.columns.map(column => <td key={column} className="px-3 py-3">{row[column] ?? '—'}</td>)}
                </tr>
              ))}
              {!report.rows.length && <tr><td colSpan={11} className="px-3 py-5 text-slate-500">No report rows.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <h3 className="font-semibold text-slate-900">Factory process timeline</h3>
        <ol className="mt-3 max-h-72 space-y-2 overflow-auto text-sm">
          {timeline.map((event, index) => (
            <li key={`${event.basket_id}-${event.event_type}-${event.occurred_at}-${index}`} className="flex flex-wrap gap-x-3 border-l-2 border-orange-400 pl-3">
              <time className="text-xs text-slate-500">{event.occurred_at}</time>
              <strong>{event.basket_id}</strong>
              <span>{event.batch_id || ''}</span>
              <span>{event.event_type}</span>
              <span>{event.zone_id || ''}</span>
            </li>
          ))}
          {!timeline.length && <li className="text-slate-500">No process events recorded.</li>}
        </ol>
      </section>
    </section>
  )
}
