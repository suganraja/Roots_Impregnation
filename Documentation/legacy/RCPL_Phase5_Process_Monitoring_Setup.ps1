param(
    [string]$ProjectRoot = "C:\Users\admin\Downloads\RCPL_IMPREGNATION_MONITOR_FINAL (2)\RCPL_IMPREGNATION_MONITOR_FINAL\RCPL_IMPREGNATION_MONITOR"
)

$ErrorActionPreference = "Stop"

Write-Host "`n===== RCPL PHASE 5 BUILD =====" -ForegroundColor Cyan
Write-Host "Project: $ProjectRoot"

$frontend = Join-Path $ProjectRoot "frontend"
$pageFile = Join-Path $frontend "src\pages\ProcessMonitoring.jsx"

if (-not (Test-Path $frontend)) {
    throw "Frontend folder not found: $frontend"
}
if (-not (Test-Path $pageFile)) {
    throw "ProcessMonitoring.jsx not found: $pageFile"
}
if (-not (Test-Path (Join-Path $frontend "package.json"))) {
    throw "frontend/package.json not found."
}

$current = Get-Content $pageFile -Raw
if ($current -notmatch "usePoll" -or $current -notmatch "/api/report" -or $current -notmatch "/api/stats") {
    throw "The current ProcessMonitoring.jsx does not match the expected RCPL page. No changes made."
}

$backupDir = Join-Path $ProjectRoot ("PHASE5_BACKUPS\PRE_PHASE5_" + (Get-Date -Format "yyyyMMdd_HHmmss"))
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
Copy-Item $pageFile (Join-Path $backupDir "ProcessMonitoring.jsx")
Write-Host "Backup created: $backupDir" -ForegroundColor Green

$newPage = @'
import { api, fmtDur, usePoll, ZONE_NAMES } from '../api.jsx'
import { Banner, Stat, StatusBadge, ZoneChip } from '../components/ui.jsx'

function toTime(value) {
  if (!value) return null
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? null : parsed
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
    if (!row?.basket_id || !row?.entry_at) continue
    if (!grouped.has(row.basket_id)) grouped.set(row.basket_id, [])
    grouped.get(row.basket_id).push(row)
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
  const [stats, statsError] = usePoll(() => api('/api/stats'), 5000)
  const [report, reportError] = usePoll(() => api('/api/report?limit=100'), 5000)
  const [sessionData, sessionError] = usePoll(() => api('/api/sessions'), 5000)
  const [zoneData, zoneError] = usePoll(() => api('/api/cameras/CAM-01/zones'), 30000)

  const sessions = Array.isArray(sessionData) ? sessionData : (sessionData?.sessions || [])
  const rows = report?.rows || []
  const zones = zoneData?.zones || []

  const activeVisits = rows.filter((row) => row.running)
  const journeys = buildBasketJourneys(rows)

  return (
    <div className="space-y-5">
      <div>
        <div className="page-eyebrow">RCPL INDUSTRIAL MONITOR / OPERATIONS</div>
        <h1 className="page-title">Process Monitoring</h1>
        <p className="mt-2 text-sm text-slate-500">
          Live view of recorded basket movements, tank-wise timing and process activity.
        </p>
      </div>

      {statsError && <Banner kind="error">Statistics API: {statsError}</Banner>}
      {reportError && <Banner kind="error">Process report API: {reportError}</Banner>}
      {sessionError && <Banner kind="error">Session API: {sessionError}</Banner>}
      {zoneError && <Banner kind="error">Zone configuration API: {zoneError}</Banner>}

      <section>
        <h2 className="mb-3 font-semibold text-slate-800">Production Summary</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Stat label="Active" value={stats?.active ?? '—'} accent="#2563eb" />
          <Stat label="Completed" value={stats?.completed ?? '—'} accent="#16a34a" />
          <Stat label="Incomplete" value={stats?.incomplete ?? '—'} accent="#d97706" />
        </div>
      </section>

      <section className="card p-4">
        <h2 className="mb-3 font-semibold text-slate-800">Tank-wise basket count</h2>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {['Z1', 'Z2', 'Z3', 'Z4'].map((zone) => (
            <div key={zone} className="rounded-lg border border-slate-200 p-3">
              <ZoneChip id={zone} />
              <div className="mt-2 text-2xl font-bold">{stats?.by_zone?.[zone] ?? '—'}</div>
              <div className="text-xs text-slate-500">Recorded basket count</div>
            </div>
          ))}
        </div>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Live Basket Tracking</h2>
          <p className="mt-1 text-xs text-slate-500">
            Baskets whose latest recorded tank visit is still running. Values come from the existing process report API.
          </p>
        </div>
        <table className="w-full">
          <thead>
            <tr><th>Batch ID</th><th>Basket ID</th><th>Current tank</th><th>Tank time</th><th>Total duration</th><th>Status</th></tr>
          </thead>
          <tbody>
            {activeVisits.map((row, index) => (
              <tr key={`${row.basket_id}-${row.zone_id}-${row.visit_no}-${index}`}>
                <td className="font-mono text-xs">{row.batch_id || '—'}</td>
                <td className="font-mono text-xs">{row.basket_id || '—'}</td>
                <td>{row.zone_id ? (ZONE_NAMES[row.zone_id] || row.zone_name || row.zone_id) : '—'}</td>
                <td className="font-mono">{fmtDur(row.actual_s)}</td>
                <td className="font-mono">{fmtDur(row.total_s)}</td>
                <td><StatusBadge status={row.status || 'ACTIVE'} /></td>
              </tr>
            ))}
            {activeVisits.length === 0 && (
              <tr><td colSpan="6" className="py-5 text-center text-sm text-slate-400">No currently running tank visits returned by the API.</td></tr>
            )}
          </tbody>
        </table>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Configured Process Sequence</h2>
          <p className="mt-1 text-xs text-slate-500">
            Existing CAM-01 zones, displayed read-only. No zone configuration is changed here.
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
              <tr key={`${row.basket_id}-${row.zone_id}-${row.visit_no}-${index}`}>
                <td className="font-mono text-xs">{row.batch_id || '—'}</td>
                <td className="font-mono text-xs">{row.basket_id || '—'}</td>
                <td>{row.zone_id ? (ZONE_NAMES[row.zone_id] || row.zone_name || row.zone_id) : '—'}</td>
                <td className="font-mono text-xs">{row.entry_at || '—'}</td>
                <td className="font-mono text-xs">{row.exit_at || (row.running ? 'In tank' : '—')}</td>
                <td className="font-mono">{fmtDur(row.actual_s)}</td>
                <td><StatusBadge status={row.status || 'UNKNOWN'} /></td>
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
'@

$tempFile = "$pageFile.phase5-new"
Set-Content -Path $tempFile -Value $newPage -Encoding UTF8

try {
    Move-Item -Path $tempFile -Destination $pageFile -Force
    Write-Host "`nUpdated ProcessMonitoring.jsx." -ForegroundColor Green

    Push-Location $frontend
    try {
        Write-Host "`n===== FRONTEND BUILD VALIDATION =====" -ForegroundColor Cyan
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) {
            throw "Vite build failed with exit code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }

    Write-Host "`nPHASE 5 BUILD COMPLETED SUCCESSFULLY." -ForegroundColor Green
    Write-Host "Backup retained at: $backupDir"
    Write-Host "No backend files, database records, zone configuration, accounts, RBAC rules, or operational data were changed."
}
catch {
    Write-Warning "Build or update failed. Restoring original ProcessMonitoring.jsx from backup."
    Copy-Item (Join-Path $backupDir "ProcessMonitoring.jsx") $pageFile -Force
    if (Test-Path $tempFile) { Remove-Item $tempFile -Force }
    throw
}
