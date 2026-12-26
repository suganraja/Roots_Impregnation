import { api, fmtDur, usePoll, ZONE_NAMES } from '../api.jsx'
import { formatIST, parseTimestamp } from '../time.js'
import { Banner, Stat, StatusBadge, ZoneChip } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import TankDurationSettings from '../components/TankDurationSettings.jsx'
import TankWaterMonitoring from '../components/TankWaterMonitoring.jsx'

function toTime(value) {
  if (!value) return null
  return parseTimestamp(value)
}

function elapsedBetween(start, end) {
  const a = toTime(start)
  const b = toTime(end)
  if (!a || !b) return null
  const seconds = Math.max(0, Math.round((b.getTime() - a.getTime()) / 1000))
  return seconds
}

function buildBasketJourneys(rows) {
  const grouped = new Map()
  for (const row of rows) {
    const basketId = row['Basket ID'] || row.basket_id
    const entryAt = row.Entry || row.entry_at
    if (!basketId || !entryAt) continue
    if (!grouped.has(basketId)) grouped.set(basketId, [])
    grouped.get(basketId).push({
      ...row,
      basket_id: basketId,
      batch_id: row['Batch ID'] || row.batch_id,
      zone_name: row['Zone Name'] || row.zone_name,
      entry_at: entryAt,
      exit_at: row.Exit || row.exit_at,
    })
  }

  const journeys = []
  for (const [basketId, visits] of grouped.entries()) {
    visits.sort((a, b) => {
      const at = toTime(a.entry_at)?.getTime() ?? 0
      const bt = toTime(b.entry_at)?.getTime() ?? 0
      return at - bt
    })
    for (let index = 1; index < visits.length; index += 1) {
      const previous = visits[index - 1]
      const current = visits[index]
      const transitSeconds = elapsedBetween(previous.exit_at, current.entry_at)
      journeys.push({
        key: `${basketId}-${index}`,
        batchId: current.batch_id || previous.batch_id || '—',
        basketId,
        from: previous.zone_name || ZONE_NAMES[previous.zone_id] || previous.zone_id || '—',
        to: current.zone_name || ZONE_NAMES[current.zone_id] || current.zone_id || '—',
        departedAt: previous.exit_at,
        arrivedAt: current.entry_at,
        transitSeconds,
      })
    }
  }
  return journeys
}

export default function ProcessMonitoring() {
  const [globalStatus, globalStatusError] = usePoll(
    signal => api('/api/global-live/runtime/process/status', { signal }),
    5000,
    [],
    'process:global-status',
  )
  const [globalBaskets, globalBasketsError] = usePoll(
    signal => api('/api/global-live/runtime/baskets', { signal }),
    5000,
    [],
    'process:global-baskets',
  )
  const [globalBatches, globalBatchesError] = usePoll(
    signal => api('/api/global-live/runtime/batches', { signal }),
    5000,
    [],
    'process:global-batches',
  )
  const [globalTimeline, globalTimelineError] = usePoll(
    signal => api('/api/global-live/runtime/process/timeline?limit=300', { signal }),
    5000,
    [],
    'process:global-timeline',
  )
  const [globalCameras, globalCamerasError] = usePoll(
    signal => api('/api/global-live/cameras', { signal }),
    30000,
    [],
    'process:global-cameras',
  )
  const [report, reportError] = usePoll(
    signal => api('/api/global-live/runtime/reports', { signal }),
    15000,
    [],
    'process:global-report',
  )
  const [sessionData, sessionError] = usePoll(signal => api('/api/sessions', { signal }), 5000, [], 'process:sessions')

  const sessions = Array.isArray(sessionData) ? sessionData : (sessionData?.sessions || [])
  const rows = report?.rows || []
  const cameras = Array.isArray(globalCameras) ? globalCameras : []
  const zones = cameras.flatMap(camera => (camera.zones || []).filter(zone => zone.assigned))
  const stats = globalStatus
  const activeBaskets = (Array.isArray(globalBaskets) ? globalBaskets : [])
    .filter(basket => basket.status === 'ACTIVE')
  const journeys = buildBasketJourneys(rows)

  return (
    <div className="rcpl-process-monitoring w-full max-w-none space-y-5">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / OPERATIONS"
        title="Process Monitoring"
        subtitle="Live view of recorded basket movements, tank-wise timing and process activity."
      />

      {globalStatusError && <Banner kind="error">Global process status API: {globalStatusError}</Banner>}
      {globalBasketsError && <Banner kind="error">Global basket API: {globalBasketsError}</Banner>}
      {globalBatchesError && <Banner kind="error">Global batch API: {globalBatchesError}</Banner>}
      {globalTimelineError && <Banner kind="error">Global process timeline API: {globalTimelineError}</Banner>}
      {globalCamerasError && <Banner kind="error">Camera zone API: {globalCamerasError}</Banner>}
      {reportError && <Banner kind="error">Global process report API: {reportError}</Banner>}
      {sessionError && <Banner kind="error">Session API: {sessionError}</Banner>}

      <section>
        <h2 className="mb-3 font-semibold text-slate-800">Production Summary</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Stat label="Active batches" value={stats?.active_batches_count ?? '—'} accent="#2563eb" />
          <Stat label="Active baskets" value={stats?.active_baskets_count ?? '—'} accent="#16a34a" />
          <Stat label="Completed baskets" value={stats?.completed_baskets_count ?? '—'} accent="#d97706" />
        </div>
      </section>

      <section className="card p-4">
        <h2 className="mb-3 font-semibold text-slate-800">Tank-wise basket count</h2>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {['Z1', 'Z2', 'Z3', 'Z4', 'Z5', 'Z6', 'Z7'].map((zoneId) => {
            const zone = (stats?.occupancy || []).find(item => item.zone_id === zoneId)
            return (
            <div key={zoneId} className="min-h-[112px] rounded-lg border border-slate-200 p-3">
              <ZoneChip id={zoneId} />
              <div className="mt-2 text-2xl font-bold">
                {zone ? `${zone.occupancy} / ${zone.capacity_configured ? zone.capacity : '—'}` : '—'}
              </div>
              <div className="text-xs text-slate-500">
                {zone?.basket_ids?.length ? `Baskets: ${zone.basket_ids.join(', ')}` : 'No baskets currently present'}
              </div>
            </div>
            )
          })}
        </div>
      </section>

      <TankDurationSettings />
      <TankWaterMonitoring />

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Live Basket Tracking</h2>
          <p className="mt-1 text-xs text-slate-500">
            Persisted active baskets from the Global LIVE process service.
          </p>
        </div>
        <table className="w-full">
          <thead>
            <tr><th>Batch ID</th><th>Basket ID</th><th>Current tank</th><th>Tank time</th><th>Total duration</th><th>Status</th></tr>
          </thead>
          <tbody>
            {activeBaskets.map((basket) => (
              <tr key={basket.basket_id}>
                <td className="font-mono text-xs">{basket.batch_id || '—'}</td>
                <td className="font-mono text-xs">{basket.basket_id || '—'}</td>
                <td>{basket.current_zone ? (ZONE_NAMES[basket.current_zone] || basket.current_zone) : 'Between zones'}</td>
                <td className="font-mono">Open visit · duration on exit</td>
                <td className="font-mono">{fmtDur(basket.total_duration_s)}</td>
                <td><StatusBadge status={basket.status || 'ACTIVE'} /></td>
              </tr>
            ))}
            {activeBaskets.length === 0 && (
              <tr><td colSpan="6" className="py-5 text-center text-sm text-slate-400">No currently running tank visits returned by the API.</td></tr>
            )}
          </tbody>
        </table>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Configured Process Sequence</h2>
          <p className="mt-1 text-xs text-slate-500">
            Saved assigned zones from all five cameras, displayed read-only. No zone configuration is changed here.
          </p>
        </div>
        <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
          {zones.slice().sort((a, b) => a.seq - b.seq).map((zone) => (
            <div key={zone.zone_id} className="rounded-lg border border-slate-200 p-3">
              <div className="text-xs font-semibold text-slate-500">STEP {zone.seq} · {zone.zone_id}</div>
              <div className="mt-1 font-semibold">{zone.name}</div>
              <div className="mt-1 text-xs text-slate-500">{zone.process}</div>
            </div>
          ))}
          {zones.length === 0 && (
            <div className="text-sm text-slate-500">No zone configuration returned.</div>
          )}
        </div>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Basket Journey & Transit Timing</h2>
          <p className="mt-1 text-xs text-slate-500">
            Transit is calculated only when the previous tank exit and next tank entry timestamps both exist. It is not treated as a tank dwell time.
          </p>
        </div>
        <table className="w-full">
          <thead>
            <tr><th>Basket ID</th><th>From tank</th><th>To tank</th><th>Exit time</th><th>Next entry</th><th>Transit time</th></tr>
          </thead>
          <tbody>
            {journeys.map((journey) => (
              <tr key={journey.key}>
                <td className="font-mono text-xs">{journey.basketId}</td>
                <td>{journey.from}</td>
                <td>{journey.to}</td>
                <td className="font-mono text-xs">{journey.departedAt || '—'}</td>
                <td className="font-mono text-xs">{journey.arrivedAt || '—'}</td>
                <td className="font-mono">{journey.transitSeconds === null ? 'Awaiting timestamps' : fmtDur(journey.transitSeconds)}</td>
              </tr>
            ))}
            {journeys.length === 0 && (
              <tr><td colSpan="6" className="py-5 text-center text-sm text-slate-400">No consecutive tank visits are available to calculate transit time.</td></tr>
            )}
          </tbody>
        </table>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Global Basket Process Timeline</h2>
          <p className="mt-1 text-xs text-slate-500">
            Persisted Global LIVE events. Open tank visits are never assigned an invented exit or duration.
          </p>
        </div>
        <table className="w-full">
          <thead>
            <tr><th>Time</th><th>Batch ID</th><th>Basket ID</th><th>Event</th><th>Camera</th><th>Zone</th></tr>
          </thead>
          <tbody>
            {(Array.isArray(globalTimeline) ? globalTimeline : []).map((event, index) => (
              <tr key={`${event.basket_id}-${event.event_type}-${event.occurred_at}-${index}`}>
                <td className="font-mono text-xs">{formatIST(event.occurred_at)}</td>
                <td className="font-mono text-xs">{event.batch_id || '—'}</td>
                <td className="font-mono text-xs">{event.basket_id || '—'}</td>
                <td>{event.event_type || '—'}</td>
                <td>{event.camera_id || '—'}</td>
                <td>{event.zone_id ? (ZONE_NAMES[event.zone_id] || event.zone_id) : '—'}</td>
              </tr>
            ))}
            {!Array.isArray(globalTimeline) || globalTimeline.length === 0 ? (
              <tr><td colSpan="6" className="py-5 text-center text-sm text-slate-400">No persisted Global LIVE process events.</td></tr>
            ) : null}
          </tbody>
        </table>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Analysis Sessions</h2>
          <p className="mt-1 text-xs text-slate-500">Session state from the backend. Stopped sessions are not treated as live.</p>
        </div>
        <table className="w-full">
          <thead>
            <tr><th>Session</th><th>Source</th><th>Type</th><th>State</th><th>Progress</th></tr>
          </thead>
          <tbody>
            {sessions.map((session) => (
              <tr key={session.id}>
                <td className="font-mono text-xs">{session.id}</td>
                <td className="max-w-xs truncate text-sm">{session.source || '—'}</td>
                <td>{session.kind || '—'}</td>
                <td><StatusBadge status={session.state || 'UNKNOWN'} /></td>
                <td className="font-mono text-xs">
                  {session.total_frames > 0
                    ? `${session.frames_analysed || 0} / ${session.total_frames} (${((session.progress || 0) * 100).toFixed(1)}%)`
                    : '—'}
                </td>
              </tr>
            ))}
            {sessions.length === 0 && (
              <tr><td colSpan="5" className="py-5 text-center text-sm text-slate-400">No analysis sessions returned.</td></tr>
            )}
          </tbody>
        </table>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Basket Process Timeline</h2>
          <p className="mt-1 text-xs text-slate-500">One row per recorded basket and tank visit. Actual time is tank dwell time.</p>
        </div>
        <table className="w-full">
          <thead>
            <tr><th>Batch ID</th><th>Basket ID</th><th>Tank</th><th>Entry</th><th>Exit</th><th>Duration</th><th>Status</th></tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={`${row['Basket ID'] || row.basket_id}-${row['Zone Name'] || row.zone_id}-${index}`}>
                <td className="font-mono text-xs">{row['Batch ID'] || row.batch_id || '—'}</td>
                <td className="font-mono text-xs">{row['Basket ID'] || row.basket_id || '—'}</td>
                <td>{row['Zone Name'] || row.zone_name || (row.zone_id ? ZONE_NAMES[row.zone_id] || row.zone_id : '—')}</td>
                <td className="font-mono text-xs">{row.Entry || row.entry_at ? formatIST(row.Entry || row.entry_at) : '—'}</td>
                <td className="font-mono text-xs">{row.Exit || row.exit_at ? formatIST(row.Exit || row.exit_at) : 'In progress'}</td>
                <td className="font-mono">{row.Actual != null ? fmtDur(row.Actual) : fmtDur(row.actual_s)}</td>
                <td><StatusBadge status={row.Status || row.status || 'UNKNOWN'} /></td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr><td colSpan="7" className="py-5 text-center text-sm text-slate-400">No process records returned.</td></tr>
            )}
          </tbody>
        </table>
      </section>

      <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
        Delay thresholds are not configured in this module. No delay alerts or expected-duration targets are invented; timing shown here is based only on recorded entry and exit timestamps.
      </div>
    </div>
  )
}
