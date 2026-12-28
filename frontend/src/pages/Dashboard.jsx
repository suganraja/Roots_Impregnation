import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtDur, useAuth, useLive, usePoll } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import StreamImg from '../StreamImg.jsx'
import LiveZoneOverlay from '../components/LiveZoneOverlay.jsx'
import {
  Activity,
  BarChart3,
  BellRing,
  Camera,
  ChartNoAxesCombined,
  Droplets,
  Factory,
  FileSpreadsheet,
  Gauge,
  ImagePlus,
  Layers,
  Package,
  RcplTankIcon,
  RefreshCw,
  Search,
  Timer,
  Video,
  X,
} from '../assets/icons/index.js'
import { Maximize2 } from 'lucide-react'
import { CAMERA_SLOTS } from '../assets/camera/index.js'
import { WATER_MONITORED_ZONE_IDS, ZONE_DEFINITIONS } from '../assets/zones/index.js'
import { formatIST } from '../time.js'

const DATE_PRESETS = [
  { id: 'today', label: 'Today' },
  { id: '7d', label: '7 Days' },
  { id: '30d', label: 'Month' },
  { id: 'custom', label: 'Custom' },
]

function SectionCard({ id, title, subtitle, right, icon: Icon = Layers, children, className = '', bodyClassName = 'p-4' }) {
  return (
    <section
      id={id}
      aria-label={title}
      className={`flex flex-col overflow-hidden rounded-xl border border-[#F2DDCE] bg-white shadow-sm ${className}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#171717] bg-[#171717] px-4 py-2.5 text-[#FFFFFF]">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md border border-[#F28C45]/60 bg-white/10 text-[#FFFFFF]">
            <Icon size={14} aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <h2 className="truncate text-xs font-semibold tracking-tight text-[#FFFFFF]">{title}</h2>
            {subtitle && (
              <p className="truncate text-[11px] text-neutral-300">{subtitle}</p>
            )}
          </div>
        </div>
        {right && <div className="flex shrink-0 flex-wrap items-center gap-2 text-xs text-[#FFFFFF]">{right}</div>}
      </div>
      <div className={`min-w-0 flex-1 bg-white ${bodyClassName}`}>
        {children}
      </div>
    </section>
  )
}

function StatusBadge({ label, tone = 'neutral' }) {
  const styles = {
    success: 'bg-emerald-50 text-[#16A34A] border-emerald-200',
    warning: 'bg-amber-50 text-[#D97706] border-amber-200',
    danger: 'bg-rose-50 text-[#DC2626] border-rose-200',
    active: 'bg-[#FFF7F0] text-[#F28C45] border-[#F2DDCE]',
    accent: 'bg-orange-50 text-[#F28C45] border-orange-200',
    neutral: 'bg-slate-100 text-[#777777] border-[#F2DDCE]',
  }
  return (
    <span className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[10px] font-bold ${styles[tone] || styles.neutral}`}>
      {label}
    </span>
  )
}

function statusToneForProcess(status) {
  const s = String(status || '').toUpperCase()
  if (s === 'OVERDUE' || s === 'CRITICAL' || s === 'ERROR' || s === 'FAILED' || s === 'IMAGE_CAPTURE_FAILED' || s === 'STORAGE_ERROR' || s === 'MISSING_FRAME') return 'danger'
  if (s === 'WARNING' || s === 'REPLACEMENT_DUE' || s === 'LIMIT_REACHED' || s === 'PENDING' || s === 'ENTRY PENDING' || s === 'EXIT PENDING') return 'warning'
  if (s === 'COMPLETED_ON_TIME' || s === 'OCCUPIED' || s === 'COMPLETED' || s === 'ONLINE' || s === 'OK' || s === 'SAVED' || s === 'APPROVED' || s === 'RESOLVED' || s === 'ZONE_EXIT') return 'success'
  if (s === 'IN_PROGRESS' || s === 'EARLY_EXIT' || s === 'ACTIVE' || s === 'TRACKING' || s === 'ESCALATED' || s === 'ACKNOWLEDGED' || s === 'ZONE_ENTER') return 'active'
  if (s === 'LIMIT_REACHED' || s === 'WARNING' || s === 'REPLACEMENT_DUE' || s === 'PENDING' || s === 'ENTRY PENDING' || s === 'EXIT PENDING') return 'warning'
  if (s === 'COMPLETED_LATE' || s === 'OVERDUE' || s === 'CRITICAL' || s === 'ERROR' || s === 'FAILED' || s === 'IMAGE_CAPTURE_FAILED' || s === 'STORAGE_ERROR' || s === 'MISSING_FRAME') return 'danger'
  return 'neutral'
}

function formatTimeDifference(row, liveActualS) {
  if (row.status === 'NOT_CONFIGURED' || row.limit_s == null) return 'Not Configured'
  const limitVal = Number(row.limit_s)
  const actualVal = liveActualS != null ? liveActualS : Number(row.actual_s || 0)
  const delta = Math.abs(actualVal - limitVal)
  if (delta < 0.5 || row.status === 'COMPLETED_ON_TIME' || row.status === 'LIMIT_REACHED') {
    return '00:00'
  }
  if (row.is_active) {
    return actualVal > limitVal ? `${fmtDur(delta)} overdue` : `${fmtDur(delta)} remaining`
  }
  return actualVal < limitVal ? `${fmtDur(delta)} early` : `${fmtDur(delta)} late`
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

function KpiSummaryCard({ icon: Icon, title, value, sub, delta, to, accent = 'blue' }) {
  const iconTone =
    accent === 'green'
      ? 'bg-emerald-50 text-[#16A34A] border-emerald-200'
      : accent === 'orange'
        ? 'bg-orange-50 text-[#F28C45] border-orange-200'
        : 'bg-[#FFF7F0] text-[#F28C45] border-[#F2DDCE]'
  return (
    <Link
      to={to || '/'}
      className="group flex h-full flex-col justify-between rounded-xl border border-[#F2DDCE] bg-white p-3.5 shadow-sm transition hover:border-[#F28C45]"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-medium text-[#777777]">{title}</span>
        <span className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border ${iconTone}`}>
          <Icon size={15} aria-hidden="true" />
        </span>
      </div>
      <div className="mt-3">
        <div className="text-xl font-bold tracking-tight text-[#555555]">{value}</div>
        <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-[#777777]">
          <span className="truncate">{sub}</span>
          {delta != null && (
            <span className={`shrink-0 font-semibold ${delta >= 0 ? 'text-[#16A34A]' : 'text-[#DC2626]'}`}>
              {delta >= 0 ? `↑ +${delta}%` : `↓ ${delta}%`}
            </span>
          )}
        </div>
      </div>
    </Link>
  )
}

function ProductionAreaChart({ series = [] }) {
  if (!series.length) {
    return (
      <div className="flex h-36 items-center justify-center rounded-lg border border-dashed border-[#F2DDCE] bg-[#FFFAF6] text-xs text-[#777777]">
        No production time-series data for selected range.
      </div>
    )
  }
  const w = 360
  const h = 135
  const padL = 28
  const padR = 12
  const padT = 14
  const padB = 24
  const plotW = w - padL - padR
  const plotH = h - padT - padB
  const maxVal = Math.max(10, ...series.map((d) => Math.max(d.production || 0, d.target || 0)))

  const coords = series.map((d, i) => {
    const x = series.length === 1 ? padL + plotW / 2 : padL + (i / (series.length - 1)) * plotW
    const y = padT + plotH - ((d.production || 0) / maxVal) * plotH
    const ty = padT + plotH - ((d.target || 0) / maxVal) * plotH
    return { x, y, ty, label: d.label }
  })

  const linePoints = coords.map((c) => `${c.x},${c.y}`).join(' ')
  const areaPath = `M ${coords[0].x},${padT + plotH} L ${coords.map((c) => `${c.x},${c.y}`).join(' L ')} L ${coords[coords.length - 1].x},${padT + plotH} Z`
  const targetPoints = coords.map((c) => `${c.x},${c.ty}`).join(' ')

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-36 w-full" role="img" aria-label="Production Overview Chart">
      <defs>
        <linearGradient id="rcplBlueArea" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#F28C45" stopOpacity="0.24" />
          <stop offset="100%" stopColor="#F28C45" stopOpacity="0.02" />
        </linearGradient>
      </defs>
      {[0, 0.5, 1].map((t, idx) => {
        const gy = padT + plotH * (1 - t)
        return (
          <g key={idx}>
            <line x1={padL} y1={gy} x2={w - padR} y2={gy} stroke="#F2DDCE" strokeWidth="1" />
            <text x={padL - 4} y={gy + 3} textAnchor="end" fontSize="8" fill="#777777">
              {Math.round(maxVal * t)}
            </text>
          </g>
        )
      })}
      <path d={areaPath} fill="url(#rcplBlueArea)" />
      <polyline fill="none" stroke="#94A3B8" strokeWidth="1.2" strokeDasharray="3 3" points={targetPoints} />
      <polyline fill="none" stroke="#F28C45" strokeWidth="2.2" points={linePoints} />
      {coords.map((c, idx) => (
        <g key={idx}>
          <circle cx={c.x} cy={c.y} r="3" fill="#F28C45" stroke="#FFFFFF" strokeWidth="1.2" />
          {(series.length <= 8 || idx % Math.ceil(series.length / 6) === 0) && (
            <text x={c.x} y={h - 6} textAnchor="middle" fontSize="8" fill="#777777">
              {c.label}
            </text>
          )}
        </g>
      ))}
    </svg>
  )
}

function Last7DaysBarChart({ days = [] }) {
  if (!days.length) {
    return (
      <div className="flex h-36 items-center justify-center rounded-lg border border-dashed border-[#F2DDCE] bg-[#FFFAF6] text-xs text-[#777777]">
        No 7-day production report data available.
      </div>
    )
  }
  const maxVal = Math.max(10, ...days.map((d) => Math.max(d.production || 0, d.tank_visits || 0)))
  return (
    <div className="flex h-36 items-end justify-between gap-2 pt-3">
      {days.slice(-7).map((d, idx) => {
        const prodPct = Math.max(4, Math.round(((d.production || 0) / maxVal) * 100))
        const visitPct = Math.max(4, Math.round(((d.tank_visits || 0) / maxVal) * 100))
        return (
          <div key={`${d.date}-${idx}`} className="flex h-full flex-1 flex-col items-center justify-end gap-1">
            <div className="flex w-full flex-1 items-end justify-center gap-1">
              <div className="flex h-full w-3 flex-col items-center justify-end">
                <span className="mb-0.5 text-[9px] font-bold text-[#555555]">{d.production ?? 0}</span>
                <div className="w-full rounded-t bg-[#F28C45]" style={{ height: `${prodPct}%` }} />
              </div>
              <div className="flex h-full w-3 flex-col items-center justify-end">
                <span className="mb-0.5 text-[9px] text-[#777777]">{d.tank_visits ?? 0}</span>
                <div className="w-full rounded-t bg-[#FBD3B6]" style={{ height: `${visitPct}%` }} />
              </div>
            </div>
            <span className="text-[10px] font-medium text-[#475569]">{d.label}</span>
          </div>
        )
      })}
    </div>
  )
}

function LiveTankOccupancyCard({ zone, occ, hasApiError, hasOverview, elapsedOffsetS }) {
  const apiUnavailable = hasApiError || !hasOverview || occ == null || occ.occupancy == null
  const capacity = occ?.capacity ?? zone.capacity
  const cameraId = occ?.camera_id || zone.camera
  const slots = Array.isArray(occ?.slots) ? occ.slots : []
  const occupancy = apiUnavailable ? null : occ.occupancy
  const pct = apiUnavailable ? null : Math.min(100, Math.max(0, Number(occ.pct ?? Math.round((occupancy / capacity) * 100))))

  let tankStatus = 'IDLE'
  let statusTone = 'neutral'
  if (apiUnavailable) {
    tankStatus = 'NOT AVAILABLE'
    statusTone = 'neutral'
  } else if (occ?.status) {
    tankStatus = String(occ.status).toUpperCase()
    statusTone = tankStatus === 'OCCUPIED' ? 'success' : tankStatus.includes('PENDING') ? 'warning' : tankStatus === 'UNKNOWN' ? 'warning' : 'neutral'
  } else if (occupancy > 0) {
    tankStatus = 'OCCUPIED'
    statusTone = 'success'
  }

  const isOccupied = !apiUnavailable && occupancy > 0
  const latestEv = occ?.latest_event || null

  return (
    <div
      className={`flex h-full flex-col justify-between rounded-xl border p-3 text-xs transition ${
        apiUnavailable
          ? 'border-[#F2DDCE] bg-[#FFFAF6]'
          : isOccupied
            ? 'border-emerald-300 bg-emerald-50/40'
            : 'border-[#F2DDCE] bg-white'
      }`}
    >
      <div>
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="truncate font-bold text-[#555555]">
              {zone.id} — {occ?.name || zone.name}
            </div>
            <div className="mt-0.5 text-[10px] font-semibold text-[#777777]">{cameraId}</div>
          </div>
          <StatusBadge label={tankStatus} tone={statusTone} />
        </div>

        <div className="mt-2.5 flex items-baseline justify-between gap-2 rounded-lg border border-[#F2DDCE] bg-white px-2.5 py-1.5">
          <span className="text-sm font-extrabold text-[#555555]">
            {pct != null ? `${pct}% OCCUPIED` : 'N/A'}
          </span>
          <span className="text-[11px] font-semibold text-[#475569]">
            {occupancy != null ? `${occupancy} / ${capacity} Slots` : `— / ${capacity} Slots`}
          </span>
        </div>

        <div className="mt-2.5 space-y-2">
          {apiUnavailable ? (
            <div className="rounded-lg border border-dashed border-[#F2DDCE] bg-white px-2.5 py-2 text-[11px] text-[#777777]">
              Occupancy data not available
            </div>
          ) : slots.length > 0 ? (
            slots.map((slot, idx) => {
              const liveDur = slot.duration_s != null ? Math.max(0, Number(slot.duration_s) + elapsedOffsetS) : null
              return (
                <div
                  key={`${slot.basket_id}-${idx}`}
                  className="space-y-0.5 rounded-lg border border-emerald-200 bg-white px-2.5 py-2 text-[11px]"
                >
                  {capacity > 1 && (
                    <div className="text-[10px] font-bold uppercase tracking-wider text-[#F28C45]">
                      Slot {idx + 1}
                    </div>
                  )}
                  <div className="flex justify-between gap-1">
                    <span className="text-[#777777]">Batch ID:</span>
                    <strong className="truncate text-[#555555]">{slot.batch_id || 'PENDING'}</strong>
                  </div>
                  <div className="flex justify-between gap-1">
                    <span className="text-[#777777]">Basket ID:</span>
                    <strong className="truncate text-[#F28C45]">{slot.basket_id}</strong>
                  </div>
                  <div className="flex justify-between gap-1">
                    <span className="text-[#777777]">Entry Time:</span>
                    <strong className="text-[#555555]">{slot.entry_at || '—'}</strong>
                  </div>
                  <div className="flex justify-between gap-1">
                    <span className="text-[#777777]">Duration:</span>
                    <strong className="font-mono text-[#16A34A]">
                      {liveDur != null ? fmtDur(liveDur) : '—'}
                    </strong>
                  </div>
                </div>
              )
            })
          ) : (
            <div className="space-y-0.5 rounded-lg border border-[#F2DDCE] bg-[#FFFAF6] px-2.5 py-2 text-[11px] text-[#777777]">
              <div>Batch ID: <strong className="text-[#475569]">None</strong></div>
              <div>Basket ID: <strong className="text-[#475569]">None</strong></div>
            </div>
          )}
        </div>
      </div>

      <div className="mt-2.5 border-t border-[#F2DDCE] pt-2 text-[10px] text-[#777777]">
        {latestEv ? (
          <div className="truncate" title={`${latestEv.event_type} ${latestEv.basket_id} at ${latestEv.occurred_at}`}>
            Latest: <strong className="text-[#555555]">{latestEv.event_type}</strong> ({latestEv.basket_id})
          </div>
        ) : (
          <div>Latest: None</div>
        )}
      </div>
    </div>
  )
}

function DashboardCameraCard({ cam, runtimeCam, zones, onFullscreen }) {
  const imgRef = useRef(null)
  const status = normalizeCameraStatus(runtimeCam?.status, Boolean(runtimeCam?.last_frame_at))
  const online = status === 'ONLINE'
  const streamUrl = `/api/global-live/cameras/${encodeURIComponent(cam.camera_id)}/stream`
  const detections = Array.isArray(runtimeCam?.detections) ? runtimeCam.detections : []
  const topDet = detections[0] || null

  const dotColor = online
    ? 'bg-[#16A34A]'
    : status === 'CONNECTING'
      ? 'bg-[#D97706]'
      : status === 'NOT CONFIGURED'
        ? 'bg-[#94A3B8]'
        : 'bg-[#DC2626]'

  return (
    <div className="flex flex-col overflow-hidden rounded-xl border border-[#F2DDCE] bg-white">
      <div className="flex items-center justify-between gap-2 border-b border-[#F2DDCE] bg-[#FFFAF6] px-3 py-2">
        <div className="min-w-0">
          <div className="truncate text-xs font-bold text-[#555555]">{cam.camera_id}</div>
          <div className="truncate text-[10px] text-[#777777]">Zones: {cam.zones.join(' / ')}</div>
        </div>
        <span className="inline-flex shrink-0 items-center gap-1.5 text-[10px] font-bold text-[#475569]">
          <span className={`h-2 w-2 rounded-full ${dotColor}`} />
          {status}
        </span>
      </div>

      <div className="relative aspect-video w-full bg-[#252525]">
        {online ? (
          <>
            <StreamImg ref={imgRef} src={streamUrl} alt={cam.camera_id} className="h-full w-full object-contain" />
            <LiveZoneOverlay imageRef={imgRef} zones={zones} />
          </>
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-1 p-2 text-center text-[11px] text-slate-400">
            <Camera size={16} aria-hidden="true" />
            <span>{status}</span>
          </div>
        )}
      </div>

      <div className="space-y-1 border-t border-[#F2DDCE] bg-[#FFFAF6] px-3 py-2 text-[10px] text-[#777777]">
        <div className="flex items-center justify-between gap-1">
          <span className="truncate font-semibold text-[#555555]">
            {topDet ? `${topDet.class_name || 'Basket'} (${Math.round((topDet.confidence || 0) * 100)}%)` : 'NO DETECTION'}
          </span>
          <span className="shrink-0">
            FPS: <strong className="text-[#555555]">{runtimeCam?.camera_fps ?? 'N/A'}</strong>
          </span>
        </div>
        <div className="flex items-center justify-between gap-1">
          <span className="truncate">
            {runtimeCam?.last_frame_at ? formatIST(runtimeCam.last_frame_at) : 'No Frame'}
          </span>
          <button
            type="button"
            onClick={() => onFullscreen({ ...cam, status, online, streamUrl, runtimeCam })}
            className="inline-flex shrink-0 items-center gap-1 font-bold text-[#F28C45] hover:underline"
          >
            <Maximize2 size={10} aria-hidden="true" />
            Fullscreen
          </button>
        </div>
      </div>
    </div>
  )
}

export async function fetchMovementAndEvidence(request, filters, signal) {
  const {
    q = '',
    zone = '',
    event_type = '',
    date_from = '',
    date_to = '',
    sort_dir = 'desc',
    page = 1,
    page_size = 8,
  } = filters || {}
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(page_size),
    sort_dir,
  })
  if (q.trim()) params.set('q', q.trim())
  if (zone) params.set('zone', zone)
  if (event_type) params.set('event_type', event_type)
  if (date_from) params.set('date_from', date_from)
  if (date_to) params.set('date_to', date_to)

  try {
    return await request(`/api/global-live/runtime/movement-evidence?${params.toString()}`, { signal })
  } catch (err) {
    if (err?.status !== 404 && err?.message !== 'Not found') {
      throw err
    }
  }

  /* Fallback to existing Global LIVE timeline + evidence endpoints when /movement-evidence is not yet loaded on the server */
  const [timelineRes, evidenceRes] = await Promise.all([
    request('/api/global-live/runtime/process/timeline?limit=300', { signal }),
    request('/api/global-live/evidence/recent?limit=100', { signal }).catch(() => ({ items: [] })),
  ])

  const evidenceItems = Array.isArray(evidenceRes?.items) ? evidenceRes.items : []
  const evidenceByKey = new Map()
  const evidenceByComposite = new Map()
  for (const ev of evidenceItems) {
    if (ev.event_key) evidenceByKey.set(ev.event_key, ev)
    const compKey = `${ev.basket_id || ''}:${ev.zone_id || ''}:${ev.event_type || ''}`
    if (!evidenceByComposite.has(compKey)) evidenceByComposite.set(compKey, ev)
  }

  const rawEvents = Array.isArray(timelineRes) ? timelineRes : (Array.isArray(timelineRes?.items) ? timelineRes.items : [])
  const searchTerm = q.trim().toLowerCase()
  const zoneFilter = zone.trim().toUpperCase()
  const evTypeFilter = event_type.trim().toUpperCase()

  const filtered = rawEvents
    .filter((ev) => ['ZONE_ENTER', 'ZONE_EXIT'].includes(String(ev.event_type || '').toUpperCase()))
    .filter((ev) => {
      if (zoneFilter && String(ev.zone_id || '').toUpperCase() !== zoneFilter) return false
      if (evTypeFilter && String(ev.event_type || '').toUpperCase() !== evTypeFilter) return false
      if (searchTerm) {
        const hay = `${ev.basket_id || ''} ${ev.batch_id || ''}`.toLowerCase()
        if (!hay.includes(searchTerm)) return false
      }
      if (date_from || date_to) {
        const iso = String(ev.occurred_at || '').slice(0, 10)
        if (date_from && iso && iso < date_from) return false
        if (date_to && iso && iso > date_to) return false
      }
      return true
    })

  filtered.sort((a, b) => {
    const ta = String(a.occurred_at || '')
    const tb = String(b.occurred_at || '')
    return sort_dir === 'asc' ? ta.localeCompare(tb) : tb.localeCompare(ta)
  })

  const total = filtered.length
  const safePage = Math.max(1, page)
  const start = (safePage - 1) * page_size
  const slice = filtered.slice(start, start + page_size)

  const items = slice.map((ev, idx) => {
    const detail = ev.detail && typeof ev.detail === 'object' ? ev.detail : {}
    const evKey = detail.event_key || ev.event_key
    const matchedEv =
      (evKey && evidenceByKey.get(evKey)) ||
      evidenceByComposite.get(`${ev.basket_id || ''}:${ev.zone_id || ''}:${ev.event_type || ''}`) ||
      null
    const isEnter = ev.event_type === 'ZONE_ENTER'
    const sourceZone = isEnter ? (detail.previous_zone || detail.source_zone || '—') : (ev.zone_id || '—')
    const destZone = isEnter ? (ev.zone_id || '—') : (detail.next_zone || detail.destination_zone || '—')

    let evidencePayload = null
    if (matchedEv) {
      const isFailed = ['STORAGE_ERROR', 'MISSING_FRAME'].includes(matchedEv.capture_status)
      evidencePayload = {
        id: matchedEv.id,
        evidence_id: matchedEv.evidence_id || matchedEv.id,
        capture_status: isFailed ? 'IMAGE_CAPTURE_FAILED' : matchedEv.capture_status,
        image_url: matchedEv.image_url || null,
        width: matchedEv.width,
        height: matchedEv.height,
        resolution: matchedEv.width && matchedEv.height ? `${matchedEv.width}x${matchedEv.height}` : null,
        captured_at: matchedEv.captured_at,
        event_type: matchedEv.event_type,
        zone_id: matchedEv.zone_id,
        camera_id: matchedEv.camera_id,
      }
    }

    return {
      id: ev.id || `${ev.basket_id}-${ev.occurred_at}-${idx}`,
      event_time: ev.occurred_at ? formatIST(ev.occurred_at) : '—',
      event_time_iso: ev.occurred_at || null,
      batch_id: ev.batch_id || '—',
      basket_id: ev.basket_id,
      event_type: ev.event_type,
      source_zone: sourceZone,
      destination_zone: destZone,
      zone_id: ev.zone_id,
      camera_id: ev.camera_id || '—',
      process_status: detail.process_status || 'CONFIRMED',
      evidence: evidencePayload,
    }
  })

  return {
    items,
    total,
    page: safePage,
    page_size,
    pages: Math.max(1, Math.ceil(total / page_size)),
  }
}

export default function Dashboard() {
  const { user } = useAuth()
  const liveCtx = useLive()
  const connected = Boolean(liveCtx?.connected)

  const [range, setRange] = useState('today')
  const [customFrom, setCustomFrom] = useState('')
  const [customTo, setCustomTo] = useState('')

  /* Movement & Image Evidence filters */
  const [movSearch, setMovSearch] = useState('')
  const [movZone, setMovZone] = useState('')
  const [movEventType, setMovEventType] = useState('')
  const [movDateFrom, setMovDateFrom] = useState('')
  const [movDateTo, setMovDateTo] = useState('')
  const [movSortDir, setMovSortDir] = useState('desc')
  const [movPage, setMovPage] = useState(1)
  const [movAdvancedOpen, setMovAdvancedOpen] = useState(false)

  const [durSearch, setDurSearch] = useState('')
  const [durZone, setDurZone] = useState('')
  const [durStatus, setDurStatus] = useState('')
  const [durDateFrom, setDurDateFrom] = useState('')
  const [durDateTo, setDurDateTo] = useState('')
  const [durSortBy, setDurSortBy] = useState('entry_time')
  const [durSortDir, setDurSortDir] = useState('desc')
  const [durPage, setDurPage] = useState(1)

  const [actionError, setActionError] = useState('')
  const [actionSuccess, setActionSuccess] = useState('')
  const [assigningAlertKey, setAssigningAlertKey] = useState(null)
  const [assignOwnerInput, setAssignOwnerInput] = useState('')

  const [selectedEvidence, setSelectedEvidence] = useState(null)
  const [fullscreenCam, setFullscreenCam] = useState(null)
  const [alertHistoryOpen, setAlertHistoryOpen] = useState(false)
  const [alertHistory, setAlertHistory] = useState([])
  const [overdueModalOpen, setOverdueModalOpen] = useState(false)
  const [waterChangeModalOpen, setWaterChangeModalOpen] = useState(false)
  const [refreshing, setRefreshing] = useState(false)

  /* Live 1-second timer tick for occupied tank durations */
  const [elapsedOffsetS, setElapsedOffsetS] = useState(0)

  const query = useMemo(() => {
    const params = new URLSearchParams({ range })
    if (range === 'custom') {
      if (customFrom) params.set('date_from', customFrom)
      if (customTo) params.set('date_to', customTo)
    }
    return params.toString()
  }, [range, customFrom, customTo])

  const movementQuery = useMemo(() => {
    const params = new URLSearchParams({
      page: String(movPage),
      page_size: '8',
      sort_dir: movSortDir,
    })
    if (movSearch.trim()) params.set('q', movSearch.trim())
    if (movZone) params.set('zone', movZone)
    if (movEventType) params.set('event_type', movEventType)
    if (movDateFrom) params.set('date_from', movDateFrom)
    if (movDateTo) params.set('date_to', movDateTo)
    return params.toString()
  }, [movPage, movSortDir, movSearch, movZone, movEventType, movDateFrom, movDateTo])

  const durQuery = useMemo(() => {
    const params = new URLSearchParams({
      page: String(durPage),
      page_size: '8',
      sort_by: durSortBy,
      sort_dir: durSortDir,
    })
    if (durSearch.trim()) params.set('q', durSearch.trim())
    if (durZone) params.set('zone', durZone)
    if (durStatus) params.set('status', durStatus)
    if (durDateFrom) params.set('date_from', durDateFrom)
    if (durDateTo) params.set('date_to', durDateTo)
    return params.toString()
  }, [durPage, durSortBy, durSortDir, durSearch, durZone, durStatus, durDateFrom, durDateTo])

  const [overview, overviewErr, refreshOverview] = usePoll(
    (signal) => api(`/api/master-dashboard/overview?${query}`, { signal }),
    5000,
    [query],
    `master-dashboard:${query}`,
  )

  const [tankDurationData, tankDurationErr, refreshTankDuration] = usePoll(
    async (signal) => {
      try {
        return await api(`/api/master-dashboard/tank-duration-monitoring?${durQuery}`, { signal })
      } catch (err) {
        if (err?.status === 404 || err?.message === 'Not found') {
          return { summary: null, tank_summary: [], items: [], total: 0, page: 1, pages: 1, unavailable: true }
        }
        throw err
      }
    },
    5000,
    [durQuery],
    `master-dashboard:tank-duration:${durQuery}`,
  )

  const [movementEvidence, movementErr, refreshMovementEvidence] = usePoll(
    (signal) =>
      fetchMovementAndEvidence(
        api,
        {
          q: movSearch,
          zone: movZone,
          event_type: movEventType,
          date_from: movDateFrom,
          date_to: movDateTo,
          sort_dir: movSortDir,
          page: movPage,
          page_size: 8,
        },
        signal,
      ),
    4000,
    [movementQuery],
    `master-dashboard:movement-evidence:${movementQuery}`,
  )

  const [runtimeCams, , refreshRuntimeCams] = usePoll(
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
    setElapsedOffsetS(0)
  }, [overview])

  useEffect(() => {
    const timer = setInterval(() => {
      setElapsedOffsetS((s) => s + 1)
    }, 1000)
    return () => clearInterval(timer)
  }, [])

  const handleRefreshAll = useCallback(async () => {
    setRefreshing(true)
    try {
      await Promise.allSettled([
        refreshOverview?.(),
        refreshMovementEvidence?.(),
        refreshRuntimeCams?.(),
      ])
    } finally {
      setRefreshing(false)
    }
  }, [refreshOverview, refreshMovementEvidence, refreshRuntimeCams])

  useEffect(() => {
    if (!liveCtx?.subscribe) return undefined
    let lastTriggered = 0
    const throttledRefresh = () => {
      const now = Date.now()
      if (now - lastTriggered < 1500) return
      lastTriggered = now
      refreshOverview?.()
      refreshMovementEvidence?.()
    }
    const unsubs = [
      liveCtx.subscribe('global_live_event', throttledRefresh),
      liveCtx.subscribe('anomaly', throttledRefresh),
    ]
    return () => unsubs.forEach((fn) => typeof fn === 'function' && fn())
  }, [liveCtx, refreshOverview, refreshMovementEvidence])

  const kpis = overview?.kpis || {}
  const overdueSummary = overview?.overdue_summary || null
  const waterChangeSummary = overview?.water_change_summary || null
  const overdueCount = overdueSummary?.overdue_basket_count ?? kpis.overdue_baskets_count
  const mostDelayed = overdueSummary?.most_delayed || null
  const waterDueCount = waterChangeSummary?.tanks_due_count ?? kpis.water_change_due_count
  const earliestWaterDue = waterChangeSummary?.earliest_due || null
  const systemOnline = overview?.system_status?.backend_ok ?? connected
  const cameraHealthList = overview?.camera_health || []
  const runtimeCamList = Array.isArray(runtimeCams?.cameras)
    ? runtimeCams.cameras
    : Array.isArray(runtimeCams)
      ? runtimeCams
      : []
  const runtimeCamMap = Object.fromEntries(runtimeCamList.map((c) => [c.camera_id, c]))
  const camHealthMap = Object.fromEntries(cameraHealthList.map((c) => [c.camera_id, c]))
  const overlayMap = zoneOverlays?.cameras || zoneOverlays || {}

  const tankOccMap = Object.fromEntries((overview?.tank_occupancy || []).map((t) => [t.zone_id, t]))

  const movementItems = Array.isArray(movementEvidence?.items) ? movementEvidence.items : []
  const movementTotalPages = movementEvidence?.pages || 1
  const movementTotal = movementEvidence?.total ?? movementItems.length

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
      verification_status: water?.verification_status || 'Not Verified',
      last_drain_at: water?.last_drain_at || null,
      last_fill_at: water?.refill_completed_at || water?.last_fill_at || null,
    }
  })

  const alertsList = overview?.alerts || []
  const alertCounts = useMemo(() => {
    let active = 0
    let overdue = 0
    let critical = 0
    let warning = 0
    for (const a of alertsList) {
      const st = String(a.status || '').toUpperCase()
      const sev = String(a.severity || '').toUpperCase()
      const typ = String(a.alert_type || '').toUpperCase()
      if (st !== 'RESOLVED') {
        active += 1
        if (sev === 'CRITICAL') critical += 1
        if (sev === 'WARNING') warning += 1
        if (typ.includes('OVERDUE')) overdue += 1
      }
    }
    return { active, overdue, critical, warning }
  }, [alertsList])

  async function handleAlertAction(alertItem, action, ownerOverride) {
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
          assigned_owner: ownerOverride || user?.username || 'Operator',
        },
      })
      setActionSuccess(`Alert ${action}d successfully.`)
      setAssigningAlertKey(null)
      setAssignOwnerInput('')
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
    <div className="min-w-0 space-y-5 overflow-x-hidden bg-[#FFFFFF] pb-6 text-[#555555]">
      <PageHeader
        eyebrow="PRODUCTION CONTROL"
        title="RCPL GLOBAL LIVE"
        subtitle="Overview of production activity, batches and factory operations."
      >
        <button
          type="button"
          onClick={handleRefreshAll}
          disabled={refreshing}
          className="inline-flex h-7 items-center gap-1 rounded-md bg-[#FC5C02] px-2.5 text-xs font-semibold text-white transition hover:bg-[#e05202] disabled:opacity-50"
        >
          <RefreshCw size={12} className={refreshing ? 'animate-spin' : ''} aria-hidden="true" />
          Refresh
        </button>
      </PageHeader>

      {overviewErr && <Banner kind="error">Master Dashboard API error: {overviewErr}</Banner>}
      {actionError && <Banner kind="error">{actionError}</Banner>}
      {actionSuccess && <Banner kind="success">{actionSuccess}</Banner>}

      {/* 1. OVERALL PRODUCTION OVERVIEW */}
      <SectionCard
        id="production-overview"
        title="Overall Production Overview"
        subtitle="Confirmed batch, basket, cycle duration and tank occupancy metrics"
        icon={Factory}
        right={
          <a
            href={`/api/master-dashboard/export.xlsx?${query}`}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#F28C45] px-3 py-1 text-xs font-semibold text-white transition hover:bg-[#e07b35]"
          >
            <FileSpreadsheet size={13} aria-hidden="true" />
            Export Excel
          </a>
        }
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#F2DDCE] bg-[#FFFAF6] p-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {DATE_PRESETS.map((btn) => (
                <button
                  key={btn.id}
                  type="button"
                  onClick={() => setRange(btn.id)}
                  className={`rounded-md px-3 py-1 text-xs font-semibold transition ${
                    range === btn.id
                      ? 'bg-[#F28C45] text-white'
                      : 'border border-[#F2DDCE] bg-white text-[#475569] hover:border-[#F28C45]'
                  }`}
                >
                  {btn.label}
                </button>
              ))}
              {range === 'custom' && (
                <div className="ml-1 flex flex-wrap items-center gap-1.5">
                  <input type="date" value={customFrom} onChange={(e) => setCustomFrom(e.target.value)} className="input py-0.5 text-xs" aria-label="From date" />
                  <input type="date" value={customTo} onChange={(e) => setCustomTo(e.target.value)} className="input py-0.5 text-xs" aria-label="To date" />
                </div>
              )}
            </div>
            <span className="text-[11px] text-[#777777]">
              {overview?.date_from || '—'} → {overview?.date_to || '—'}
            </span>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <KpiSummaryCard icon={Layers} title="Total Batches" value={overview ? (kpis.total_batches ?? 'N/A') : 'N/A'} sub="Confirmed batches" delta={kpis.total_batches_delta_pct} to="/batches" accent="orange" />
            <KpiSummaryCard icon={Package} title="Total Baskets" value={overview ? (kpis.total_baskets ?? 'N/A') : 'N/A'} sub="Baskets processed" delta={kpis.total_baskets_delta_pct} to="/batches" accent="blue" />
            <KpiSummaryCard icon={Activity} title="Active / Completed Baskets" value={overview ? `${kpis.active_baskets ?? 0} / ${kpis.completed_baskets ?? 0}` : 'N/A'} sub="In process vs completed" delta={kpis.completed_baskets_delta_pct} to="/live" accent="blue" />

            {/* 4th KPI Card: Overdue Baskets */}
            <button
              type="button"
              onClick={() => setOverdueModalOpen(true)}
              className="group flex h-full flex-col justify-between rounded-xl border border-[#F2DDCE] bg-white p-3.5 text-left shadow-sm transition hover:border-[#DC2626]"
            >
              <div className="flex items-start justify-between gap-2">
                <span className="text-xs font-medium text-[#777777]">Overdue Baskets</span>
                <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-rose-200 bg-rose-50 text-[#DC2626]">
                  <Timer size={15} aria-hidden="true" />
                </span>
              </div>
              <div className="mt-3">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-xl font-bold tracking-tight text-[#555555]">
                    {overview && overdueCount != null ? overdueCount : 'N/A'}
                  </span>
                  {overdueSummary && (
                    <span className="text-[10px] font-semibold text-[#777777]">
                      {overdueSummary.affected_batch_count ?? 0} batches
                    </span>
                  )}
                </div>
                <div className="mt-1 space-y-0.5 text-[11px] text-[#777777]">
                  {mostDelayed ? (
                    <>
                      <div className="truncate font-semibold text-[#DC2626]">
                        {mostDelayed.basket_id} ({mostDelayed.current_zone})
                      </div>
                      <div className="truncate">
                        +{fmtDur(mostDelayed.overdue_s)} over ({fmtDur(mostDelayed.actual_s)} / {fmtDur(mostDelayed.allowed_s)})
                      </div>
                    </>
                  ) : (
                    <div className="truncate">
                      {overview ? 'All active baskets within limit' : 'Not Available'}
                    </div>
                  )}
                </div>
              </div>
            </button>

            {/* 5th KPI Card: Water Change Due (5 monitored tanks: Z1, Z4, Z5, Z6, Z7) */}
            <button
              type="button"
              onClick={() => setWaterChangeModalOpen(true)}
              className="group flex h-full flex-col justify-between rounded-xl border border-[#F2DDCE] bg-white p-3.5 text-left shadow-sm transition hover:border-teal-600"
            >
              <div className="flex items-start justify-between gap-2">
                <span className="text-xs font-medium text-[#777777]">Water Change Due</span>
                <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-teal-200 bg-teal-50 text-teal-700">
                  <Droplets size={15} aria-hidden="true" />
                </span>
              </div>
              <div className="mt-3">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-xl font-bold tracking-tight text-[#555555]">
                    {overview && waterDueCount != null ? waterDueCount : 'N/A'}
                  </span>
                  {waterChangeSummary && (
                    <span className="text-[10px] font-semibold text-[#777777]">
                      {waterChangeSummary.upcoming_count ?? 0} upcoming • {waterChangeSummary.overdue_count ?? 0} overdue
                    </span>
                  )}
                </div>
                <div className="mt-1 space-y-0.5 text-[11px] text-[#777777]">
                  {earliestWaterDue ? (
                    <>
                      <div className="truncate font-semibold text-teal-700">
                        {earliestWaterDue.zone_id} – {earliestWaterDue.tank_name}
                      </div>
                      <div className="truncate">
                        Next due: {earliestWaterDue.next_due_date}
                      </div>
                    </>
                  ) : (
                    <div className="truncate">
                      {overview ? 'Not Configured' : 'Not Available'}
                    </div>
                  )}
                </div>
              </div>
            </button>
          </div>

          {/* Tank-wise Basket Duration & Time Limit Monitoring (replaces Production Trend & Last 7 Days charts) */}
          <div id="tank-duration-monitoring" className="space-y-3 border-t border-[#F2DDCE] pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#171717] bg-[#171717] px-3.5 py-2.5 text-white">
              <div className="min-w-0">
                <h3 className="text-xs font-semibold tracking-tight text-white">
                  Tank-wise Basket Duration &amp; Time Limit Monitoring
                </h3>
                <p className="text-[11px] text-neutral-300">
                  Track every basket&apos;s actual tank entry time, exit time, configured process time limit, duration difference and completion status.
                </p>
              </div>
              <button
                type="button"
                onClick={() => refreshTankDuration?.()}
                className="rounded-md bg-[#F28C45] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#e07b35]"
              >
                Refresh Visits
              </button>
            </div>

            {tankDurationData?.summary && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
                <div className="rounded-lg border border-[#F2DDCE] bg-[#FFFAF6] px-3 py-2 text-xs">
                  <div className="text-[10px] text-[#777777]">Total Confirmed Tank Visits</div>
                  <div className="mt-0.5 text-base font-bold text-[#555555]">{tankDurationData.summary.total_visits}</div>
                </div>
                <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-xs">
                  <div className="text-[10px] text-[#777777]">Completed On Time</div>
                  <div className="mt-0.5 text-base font-bold text-[#16A34A]">{tankDurationData.summary.completed_on_time}</div>
                </div>
                <div className="rounded-lg border border-[#F2DDCE] bg-[#FFF7F0] px-3 py-2 text-xs">
                  <div className="text-[10px] text-[#777777]">Early Exits</div>
                  <div className="mt-0.5 text-base font-bold text-[#F28C45]">{tankDurationData.summary.early_exits}</div>
                </div>
                <div className="rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs">
                  <div className="text-[10px] text-[#777777]">Completed Late</div>
                  <div className="mt-0.5 text-base font-bold text-[#D97706]">{tankDurationData.summary.completed_late}</div>
                </div>
                <div className="rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-2 text-xs">
                  <div className="text-[10px] text-[#777777]">Currently Overdue</div>
                  <div className="mt-0.5 text-base font-bold text-[#DC2626]">{tankDurationData.summary.currently_overdue}</div>
                </div>
                <div className="rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-2 text-xs">
                  <div className="text-[10px] text-[#777777]">Currently In Progress</div>
                  <div className="mt-0.5 text-base font-bold text-blue-700">{tankDurationData.summary.currently_in_progress}</div>
                </div>
              </div>
            )}

            {(() => {
              const summaryByZone = Object.fromEntries(
                (tankDurationData?.tank_summary || []).map((item) => [item.zone_id, item]),
              )
              const cards = ZONE_DEFINITIONS.map((z) => {
                const ts = summaryByZone[z.id]
                return {
                  zone_id: z.id,
                  tank_name: ts?.tank_name || z.name,
                  is_alternative: ts?.is_alternative ?? z.isAlternative,
                  total_visits: ts ? Number(ts.total_visits || 0) : null,
                  active_count: ts ? Number(ts.active_count || 0) : null,
                  overdue_count: ts ? Number(ts.overdue_count || 0) : null,
                }
              })
              return (
                <div className="min-w-0 space-y-2">
                  <div className="flex items-center justify-between gap-2 text-[11px]">
                    <span className="font-semibold text-[#555555]">
                      {durZone ? `Showing Zone: ${durZone}` : 'All 7 Process Tanks (Click a card to filter)'}
                    </span>
                    <button
                      type="button"
                      onClick={() => { setDurZone(''); setDurPage(1) }}
                      className={`rounded-md px-2.5 py-1 font-semibold transition ${
                        durZone === ''
                          ? 'bg-[#171717] text-white'
                          : 'border border-[#F2DDCE] bg-[#FFF0E5] text-[#555555] hover:border-[#F28C45]'
                      }`}
                    >
                      All Tanks
                    </button>
                  </div>

                  <div className="w-full min-w-0 overflow-x-auto pb-1">
                    <div
                      className="grid gap-2.5"
                      style={{
                        gridTemplateColumns: 'repeat(7, minmax(148px, 1fr))',
                        minWidth: '1096px',
                      }}
                    >
                      {cards.map((ts) => {
                        const isSelected = durZone === ts.zone_id
                        const completedCount =
                          ts.total_visits != null && ts.active_count != null
                            ? Math.max(0, ts.total_visits - ts.active_count)
                            : null
                        const dotColor =
                          ts.overdue_count > 0
                            ? 'bg-[#DC2626]'
                            : ts.active_count > 0
                              ? 'bg-[#F28C45]'
                              : completedCount > 0
                                ? 'bg-[#16A34A]'
                                : 'bg-slate-400'
                        return (
                          <button
                            key={ts.zone_id}
                            type="button"
                            onClick={() => {
                              setDurZone(isSelected ? '' : ts.zone_id)
                              setDurPage(1)
                            }}
                            aria-pressed={isSelected}
                            className={`flex h-full w-full flex-col justify-between rounded-lg p-2.5 text-left text-[11px] transition ${
                              isSelected
                                ? 'border-2 border-[#F28C45] bg-[#FFF7F0] shadow-sm'
                                : 'border border-[#F2DDCE] bg-white hover:border-[#F28C45]'
                            }`}
                          >
                            <div>
                              <div className="flex items-center justify-between gap-1.5">
                                <span className="font-bold text-[#383838]">{ts.zone_id}</span>
                                <span className={`h-2 w-2 shrink-0 rounded-full ${dotColor}`} aria-hidden="true" />
                              </div>
                              <div className="mt-0.5 truncate font-semibold text-[#555555]" title={ts.tank_name}>
                                {ts.tank_name}
                              </div>
                              {ts.is_alternative && (
                                <div className="text-[10px] font-semibold text-[#F28C45]">Alternative Route</div>
                              )}
                            </div>

                            <div className="mt-2 space-y-0.5 border-t border-[#F2DDCE] pt-1.5 text-[10px] text-[#777777]">
                              <div className="flex justify-between">
                                <span>Active</span>
                                <strong className="text-[#555555]">{ts.active_count != null ? ts.active_count : 'N/A'}</strong>
                              </div>
                              <div className="flex justify-between">
                                <span>Completed</span>
                                <strong className="text-[#16A34A]">{completedCount != null ? completedCount : 'N/A'}</strong>
                              </div>
                              <div className="flex justify-between">
                                <span>Overdue</span>
                                <strong className={ts.overdue_count > 0 ? 'text-[#DC2626]' : 'text-[#555555]'}>
                                  {ts.overdue_count != null ? ts.overdue_count : 'N/A'}
                                </strong>
                              </div>
                            </div>
                          </button>
                        )
                      })}
                    </div>
                  </div>
                </div>
              )
            })()}

            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-[#F2DDCE] bg-[#FFF7F0] p-2.5 text-xs">
              <input
                type="text"
                value={durSearch}
                onChange={(e) => { setDurSearch(e.target.value); setDurPage(1) }}
                placeholder="Search Batch ID / Basket ID..."
                aria-label="Search tank duration by Batch ID or Basket ID"
                className="w-48 rounded-md border border-[#F2DDCE] bg-white px-2.5 py-1 text-xs"
              />
              <select
                value={durZone}
                onChange={(e) => { setDurZone(e.target.value); setDurPage(1) }}
                aria-label="Filter tank duration by zone"
                className="rounded-md border border-[#F2DDCE] bg-white px-2 py-1 text-xs"
              >
                <option value="">All Tanks (Z1–Z7)</option>
                {ZONE_DEFINITIONS.map((z) => (
                  <option key={z.id} value={z.id}>{z.id} – {z.name}</option>
                ))}
              </select>
              <select
                value={durStatus}
                onChange={(e) => { setDurStatus(e.target.value); setDurPage(1) }}
                aria-label="Filter tank duration by status"
                className="rounded-md border border-[#F2DDCE] bg-white px-2 py-1 text-xs"
              >
                <option value="">All Statuses</option>
                <option value="IN_PROGRESS">IN_PROGRESS</option>
                <option value="LIMIT_REACHED">LIMIT_REACHED</option>
                <option value="OVERDUE">OVERDUE</option>
                <option value="COMPLETED_ON_TIME">COMPLETED_ON_TIME</option>
                <option value="EARLY_EXIT">EARLY_EXIT</option>
                <option value="COMPLETED_LATE">COMPLETED_LATE</option>
                <option value="NOT_CONFIGURED">NOT_CONFIGURED</option>
              </select>
              <input type="date" value={durDateFrom} onChange={(e) => { setDurDateFrom(e.target.value); setDurPage(1) }} aria-label="Duration from date" className="rounded-md border border-[#F2DDCE] bg-white px-2 py-1 text-xs" />
              <input type="date" value={durDateTo} onChange={(e) => { setDurDateTo(e.target.value); setDurPage(1) }} aria-label="Duration to date" className="rounded-md border border-[#F2DDCE] bg-white px-2 py-1 text-xs" />
              <select
                value={durSortBy}
                onChange={(e) => { setDurSortBy(e.target.value); setDurPage(1) }}
                aria-label="Sort tank duration by"
                className="rounded-md border border-[#F2DDCE] bg-white px-2 py-1 text-xs"
              >
                <option value="entry_time">Sort: Entry Time</option>
                <option value="exit_time">Sort: Exit Time</option>
                <option value="actual_duration">Sort: Actual Duration</option>
                <option value="time_difference">Sort: Time Difference</option>
              </select>
              <button
                type="button"
                onClick={() => setDurSortDir((d) => (d === 'desc' ? 'asc' : 'desc'))}
                className="rounded-md bg-[#F28C45] px-2.5 py-1 text-xs font-semibold text-white hover:bg-[#e07b35]"
              >
                {durSortDir === 'desc' ? 'Descending' : 'Ascending'}
              </button>
            </div>

            {tankDurationErr ? (
              <Banner kind="error">Unable to load tank-wise duration monitoring: {tankDurationErr}</Banner>
            ) : (
              <div className="space-y-2">
                <div className="overflow-x-auto rounded-xl border border-[#F2DDCE]">
                  <table className="w-full text-xs">
                    <thead className="bg-[#FFFAF6]">
                      <tr>
                        <th>Batch ID</th>
                        <th>Basket ID</th>
                        <th>Tank / Zone ID</th>
                        <th>Tank Name</th>
                        <th>Entry Date &amp; Time</th>
                        <th>Exit Date &amp; Time</th>
                        <th>Actual Duration</th>
                        <th>Configured Time Limit</th>
                        <th>Time Difference</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(tankDurationData?.items || []).map((row) => {
                        const liveActual = row.is_active ? Number(row.actual_s || 0) + elapsedOffsetS : Number(row.actual_s || 0)
                        return (
                          <tr key={row.id} className={row.is_active ? 'bg-[#FFF7F0]/60' : 'bg-white hover:bg-[#FFFAF6]'}>
                            <td>
                              <Link to="/batches" className="font-medium text-[#555555] hover:text-[#F28C45] hover:underline">
                                {row.batch_id}
                              </Link>
                            </td>
                            <td>
                              <Link to="/batches" className="font-bold text-[#F28C45] hover:underline">
                                {row.basket_id}
                              </Link>
                            </td>
                            <td className="font-semibold">{row.zone_id}</td>
                            <td>{row.tank_name}</td>
                            <td>{row.entry_at || '—'}</td>
                            <td>{row.exit_at || <span className="font-semibold text-[#F28C45]">Active in Tank</span>}</td>
                            <td className="font-mono font-semibold">{fmtDur(liveActual)}</td>
                            <td className="font-mono">{row.limit_s != null ? fmtDur(row.limit_s) : 'Not Configured'}</td>
                            <td className="font-semibold">{formatTimeDifference(row, liveActual)}</td>
                            <td><StatusBadge label={row.status} tone={statusToneForProcess(row.status)} /></td>
                          </tr>
                        )
                      })}
                      {(tankDurationData?.items || []).length === 0 && (
                        <tr>
                          <td colSpan={10} className="py-6 text-center text-xs text-[#777777]">
                            {tankDurationData?.unavailable
                              ? 'Tank-wise duration monitoring endpoint pending backend restart.'
                              : 'No confirmed tank visits recorded for the selected filters.'}
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#777777]">
                  <span>Showing {(tankDurationData?.items || []).length} of {tankDurationData?.total ?? 0} confirmed visits</span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={durPage <= 1}
                      onClick={() => setDurPage((p) => Math.max(1, p - 1))}
                      className="rounded border border-[#F2DDCE] bg-white px-2.5 py-1 font-semibold text-[#555555] hover:border-[#F28C45] disabled:opacity-40"
                    >
                      Previous
                    </button>
                    <span>Page {durPage} of {tankDurationData?.pages ?? 1}</span>
                    <button
                      type="button"
                      disabled={durPage >= (tankDurationData?.pages ?? 1)}
                      onClick={() => setDurPage((p) => Math.min(tankDurationData?.pages ?? 1, p + 1))}
                      className="rounded border border-[#F2DDCE] bg-white px-2.5 py-1 font-semibold text-[#555555] hover:border-[#F28C45] disabled:opacity-40"
                    >
                      Next
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      </SectionCard>

      {/* TANK OCCUPANCY STATUS — ALL SEVEN LIVE ZONES (Z1–Z7) */}
      <SectionCard
        id="tank-occupancy-status"
        title="Tank Occupancy Status"
        subtitle="Live confirmed occupancy, Batch/Basket identity, entry time and duration across all 7 zones (Z1–Z7)"
        icon={Gauge}
        right={
          <Link to="/zones" className="text-[11px] font-semibold text-[#FBD3B6] hover:underline">
            Zone Setup →
          </Link>
        }
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-4 lg:grid-cols-7">
          {ZONE_DEFINITIONS.map((zone) => (
            <LiveTankOccupancyCard
              key={zone.id}
              zone={zone}
              occ={tankOccMap[zone.id] || null}
              hasApiError={Boolean(overviewErr)}
              hasOverview={Boolean(overview)}
              elapsedOffsetS={elapsedOffsetS}
            />
          ))}
        </div>
      </SectionCard>

      {/* 5. FIVE LIVE CAMERA FEEDS */}
      <SectionCard
        id="five-live-cameras"
        title="Five Live Camera Feeds"
        subtitle="CAM-01 to CAM-05 with saved zone overlays and live connection status"
        icon={Video}
        right={
          <Link to="/camera" className="text-[11px] font-semibold text-[#FBD3B6] hover:underline">
            Camera Management →
          </Link>
        }
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {CAMERA_SLOTS.map((cam) => (
            <DashboardCameraCard
              key={cam.camera_id}
              cam={cam}
              runtimeCam={runtimeCamMap[cam.camera_id] || camHealthMap[cam.camera_id]}
              zones={overlayMap[cam.camera_id]}
              onFullscreen={setFullscreenCam}
            />
          ))}
        </div>
      </SectionCard>

      {/* 6. LIVE BASKET MOVEMENT & EVIDENCE (Compact unified section directly below Five Live Camera Feeds) */}
      <SectionCard
        id="live-basket-movement-evidence"
        title="Live Basket Movement & Evidence"
        subtitle="Confirmed ZONE_ENTER and ZONE_EXIT movement records with original-resolution evidence"
        icon={Package}
        right={
          <div className="flex flex-wrap items-center gap-2">
            {movementEvidence && (
              <span className="rounded-md bg-white/10 px-2 py-0.5 text-[11px] font-semibold text-neutral-200">
                {movementTotal} confirmed events
              </span>
            )}
            <Link
              to="/basket-evidence"
              className="rounded-md bg-[#F28C45] px-3 py-1 text-xs font-semibold text-white transition hover:bg-[#e07b35]"
            >
              Open Evidence Gallery →
            </Link>
          </div>
        }
      >
        <div className="space-y-3">
          {/* Essential Filters + Advanced Filters toggle */}
          <div className="space-y-2 rounded-xl border border-[#F2DDCE] bg-[#FFF7F0] p-2.5 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative">
                  <Search size={13} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[#777777]" aria-hidden="true" />
                  <input
                    type="text"
                    value={movSearch}
                    onChange={(e) => {
                      setMovSearch(e.target.value)
                      setMovPage(1)
                    }}
                    placeholder="Search Batch ID / Basket ID..."
                    aria-label="Search movement by Batch ID or Basket ID"
                    className="w-52 rounded-lg border border-[#F2DDCE] bg-white py-1.5 pl-8 pr-2.5 text-xs text-[#252525] placeholder:text-[#777777] focus:border-[#F28C45] focus:outline-none"
                  />
                </div>
                <select
                  value={movZone}
                  onChange={(e) => {
                    setMovZone(e.target.value)
                    setMovPage(1)
                  }}
                  aria-label="Filter movement by zone"
                  className="rounded-lg border border-[#F2DDCE] bg-white px-2.5 py-1.5 text-xs text-[#252525] focus:border-[#F28C45] focus:outline-none"
                >
                  <option value="">All Zones (Z1–Z7)</option>
                  {ZONE_DEFINITIONS.map((z) => (
                    <option key={z.id} value={z.id}>{z.id} – {z.name}</option>
                  ))}
                </select>
                <select
                  value={movEventType}
                  onChange={(e) => {
                    setMovEventType(e.target.value)
                    setMovPage(1)
                  }}
                  aria-label="Filter movement by event type"
                  className="rounded-lg border border-[#F2DDCE] bg-white px-2.5 py-1.5 text-xs text-[#252525] focus:border-[#F28C45] focus:outline-none"
                >
                  <option value="">All Events</option>
                  <option value="ZONE_ENTER">ZONE_ENTER</option>
                  <option value="ZONE_EXIT">ZONE_EXIT</option>
                </select>
              </div>
              <button
                type="button"
                onClick={() => setMovAdvancedOpen((open) => !open)}
                aria-expanded={movAdvancedOpen}
                className="rounded-lg border border-[#F2DDCE] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#555555] hover:border-[#F28C45]"
              >
                {movAdvancedOpen ? 'Hide Advanced Filters' : 'Advanced Filters'}
              </button>
            </div>

            {movAdvancedOpen && (
              <div className="flex flex-wrap items-center gap-2 border-t border-[#F2DDCE] pt-2">
                <input
                  type="date"
                  value={movDateFrom}
                  onChange={(e) => {
                    setMovDateFrom(e.target.value)
                    setMovPage(1)
                  }}
                  aria-label="Movement from date"
                  className="rounded-lg border border-[#F2DDCE] bg-white px-2.5 py-1 text-xs text-[#252525] focus:border-[#F28C45] focus:outline-none"
                />
                <input
                  type="date"
                  value={movDateTo}
                  onChange={(e) => {
                    setMovDateTo(e.target.value)
                    setMovPage(1)
                  }}
                  aria-label="Movement to date"
                  className="rounded-lg border border-[#F2DDCE] bg-white px-2.5 py-1 text-xs text-[#252525] focus:border-[#F28C45] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setMovSortDir((d) => (d === 'desc' ? 'asc' : 'desc'))}
                  className="rounded-lg bg-[#F28C45] px-3 py-1 text-xs font-semibold text-white transition hover:bg-[#e07b35]"
                >
                  Sort: {movSortDir === 'desc' ? 'Newest First' : 'Oldest First'}
                </button>
              </div>
            )}
          </div>

          {movementErr ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-[#DC2626]">
              <span>Unable to load live basket movement &amp; evidence: {movementErr}</span>
              <button
                type="button"
                onClick={() => refreshMovementEvidence?.()}
                className="rounded-lg bg-[#F28C45] px-3 py-1 text-xs font-semibold text-white hover:bg-[#e07b35]"
              >
                Retry
              </button>
            </div>
          ) : !movementEvidence ? (
            <div className="py-6 text-center text-xs text-[#777777]">Loading confirmed movement events...</div>
          ) : movementItems.length === 0 ? (
            <div className="rounded-xl border border-dashed border-[#F2DDCE] bg-[#FFFAF6] py-6 text-center text-xs text-[#777777]">
              No confirmed basket movement events recorded for the selected filters.
            </div>
          ) : (
            <div className="space-y-2">
              {movementItems.map((m) => {
                const ev = m.evidence
                const zId = m.zone_id || (m.event_type === 'ZONE_ENTER' ? m.destination_zone : m.source_zone)
                const zMeta = ZONE_DEFINITIONS.find((z) => z.id === zId)
                const zoneLabel = zMeta ? `${zId} – ${zMeta.name}` : zId || '—'
                return (
                  <div
                    key={m.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#F2DDCE] bg-white p-3 text-xs transition hover:bg-[#FFF7F0]/50"
                  >
                    <div className="flex min-w-0 flex-1 items-center gap-3">
                      {ev?.image_url ? (
                        <button
                          type="button"
                          onClick={() => setSelectedEvidence({ ...ev, basket_id: m.basket_id, batch_id: m.batch_id })}
                          className="shrink-0 overflow-hidden rounded-lg border border-[#F2DDCE] bg-[#252525] hover:border-[#F28C45]"
                          title="View original evidence image"
                        >
                          <img src={ev.image_url} alt={m.basket_id} className="h-12 w-20 object-contain" loading="lazy" />
                        </button>
                      ) : (
                        <div className="flex h-12 w-20 shrink-0 items-center justify-center rounded-lg border border-[#F2DDCE] bg-[#FFFAF6] px-1 text-center text-[10px] font-semibold text-[#777777]">
                          {ev?.capture_status === 'IMAGE_CAPTURE_FAILED' ? 'FAILED' : 'No Image'}
                        </div>
                      )}

                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <Link to="/batches" className="font-bold text-[#F28C45] hover:underline">
                            {m.basket_id}
                          </Link>
                          <span className="text-[#777777]">•</span>
                          <Link to="/batches" className="font-medium text-[#555555] hover:text-[#F28C45] hover:underline">
                            Batch: {m.batch_id || '—'}
                          </Link>
                          <StatusBadge label={m.event_type} tone={statusToneForProcess(m.event_type)} />
                          <StatusBadge label={m.process_status || 'CONFIRMED'} tone={statusToneForProcess(m.process_status)} />
                        </div>
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-[#777777]">
                          <span>Zone: <strong className="text-[#555555]">{zoneLabel}</strong> ({m.source_zone || '—'} → {m.destination_zone || '—'})</span>
                          <span>Camera: <strong className="text-[#555555]">{m.camera_id || '—'}</strong></span>
                          <span>Time: <strong className="text-[#555555]">{m.event_time || '—'}</strong></span>
                        </div>
                      </div>
                    </div>

                    <div className="flex shrink-0 flex-wrap items-center gap-2">
                      {ev ? (
                        ev.capture_status === 'IMAGE_CAPTURE_FAILED' ? (
                          <StatusBadge label="IMAGE_CAPTURE_FAILED" tone="danger" />
                        ) : (
                          <span className="text-[11px] text-[#777777]">
                            Evidence #{ev.evidence_id} • {ev.resolution || 'HD'} • {ev.capture_status}
                          </span>
                        )
                      ) : (
                        <span className="text-[11px] text-[#777777]">No Evidence</span>
                      )}

                      {ev?.image_url && (
                        <button
                          type="button"
                          onClick={() => setSelectedEvidence({ ...ev, basket_id: m.basket_id, batch_id: m.batch_id })}
                          className="rounded-lg bg-[#F28C45] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#e07b35]"
                        >
                          View Image
                        </button>
                      )}
                      <Link
                        to="/batches"
                        className="rounded-lg border border-[#F2DDCE] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#555555] hover:border-[#F28C45]"
                      >
                        History
                      </Link>
                    </div>
                  </div>
                )
              })}

              {movementTotalPages > 1 && (
                <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs text-[#777777]">
                  <span>Showing {movementItems.length} of {movementTotal} confirmed events</span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={movPage <= 1}
                      onClick={() => setMovPage((p) => Math.max(1, p - 1))}
                      className="rounded-lg border border-[#F2DDCE] bg-white px-2.5 py-1 font-semibold text-[#555555] hover:border-[#F28C45] disabled:opacity-40"
                    >
                      Previous
                    </button>
                    <span>Page {movPage} of {movementTotalPages}</span>
                    <button
                      type="button"
                      disabled={movPage >= movementTotalPages}
                      onClick={() => setMovPage((p) => Math.min(movementTotalPages, p + 1))}
                      className="rounded-lg border border-[#F2DDCE] bg-white px-2.5 py-1 font-semibold text-[#555555] hover:border-[#F28C45] disabled:opacity-40"
                    >
                      Next
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </SectionCard>

      {/* 7. TANK & WATER CARE — FIVE MONITORED TANKS (Z1, Z4, Z5, Z6, Z7 ONLY) */}
      <SectionCard
        id="tank-water-care"
        title="Tank & Water Care"
        subtitle="Five monitored tanks (Z1, Z4, Z5, Z6, Z7)"
        icon={Droplets}
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {waterCareTanks.map((t) => (
            <div key={t.zone_id} className="flex flex-col justify-between rounded-xl border border-[#F2DDCE] bg-[#FFFAF6] p-3 text-xs">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-bold text-[#555555]">{t.zone_id} – {t.name}</span>
                  <span className="shrink-0 rounded bg-white px-1.5 py-0.5 text-[11px] font-bold text-[#555555] border border-[#F2DDCE]">
                    {t.occupancy != null && t.capacity != null ? `${t.occupancy}/${t.capacity}` : 'N/A'}
                  </span>
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white">
                  <div className="h-full rounded-full bg-[#F28C45]" style={{ width: `${t.pct}%` }} />
                </div>
              </div>
              <div className="mt-3 space-y-1 text-[11px] text-[#777777]">
                <div className="flex justify-between gap-1">
                  <span>Temp / pH / TDS</span>
                  <strong className="text-[#555555]">{t.sensor_configured ? 'Active' : 'Not Configured'}</strong>
                </div>
                <div className="flex items-center justify-between gap-1">
                  <span>Water State</span>
                  <StatusBadge label={t.water_state} tone={statusToneForProcess(t.water_state)} />
                </div>
                <div className="flex justify-between gap-1">
                  <span>Verification</span>
                  <strong className="truncate text-[#555555]">{t.verification_status}</strong>
                </div>
                <div className="flex justify-between gap-1">
                  <span>Cleaning</span>
                  <strong className="text-[#555555]">{t.cleaning_status}</strong>
                </div>
                {t.last_drain_at && <div className="text-[10px]">Last Drain: {formatIST(t.last_drain_at)}</div>}
                {t.last_fill_at && <div className="text-[10px]">Last Fill: {formatIST(t.last_fill_at)}</div>}
              </div>
            </div>
          ))}
        </div>
      </SectionCard>

      {/* ALERTS & ESCALATIONS + REPORTS & ANALYTICS */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <SectionCard
          id="alerts-escalations"
          title="Alerts & Escalations"
          subtitle="Operational alert lifecycle management"
          icon={BellRing}
          className="lg:col-span-8"
          right={
            <button type="button" onClick={openAlertHistory} className="text-[11px] font-semibold text-[#FBD3B6] hover:underline">
              View History →
            </button>
          }
        >
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
              <div className="rounded-lg border border-[#F2DDCE] bg-[#FFF7F0] px-3 py-2 text-xs">
                <span className="text-[#777777]">Active: </span>
                <strong className="text-[#F28C45]">{alertCounts.active}</strong>
              </div>
              <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs">
                <span className="text-[#777777]">Overdue: </span>
                <strong className="text-[#DC2626]">{alertCounts.overdue}</strong>
              </div>
              <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs">
                <span className="text-[#777777]">Critical: </span>
                <strong className="text-[#DC2626]">{alertCounts.critical}</strong>
              </div>
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs">
                <span className="text-[#777777]">Warning: </span>
                <strong className="text-[#D97706]">{alertCounts.warning}</strong>
              </div>
            </div>

            <div className="overflow-x-auto rounded-lg border border-[#F2DDCE]">
              <table className="w-full text-xs">
                <thead className="bg-[#FFFAF6]">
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
                  {alertsList.slice(0, 5).map((a) => (
                    <tr key={a.alert_key} className="hover:bg-[#FFF7F0]/40">
                      <td>{a.occurred_at || '—'}</td>
                      <td><StatusBadge label={a.severity} tone={a.severity === 'CRITICAL' ? 'danger' : 'warning'} /></td>
                      <td className="max-w-[180px] truncate" title={a.message}>{a.message}</td>
                      <td>{a.basket_id || a.zone_id || a.camera_id || '—'}</td>
                      <td>{a.assigned_owner || '—'}</td>
                      <td><StatusBadge label={a.status} tone={a.status === 'RESOLVED' ? 'neutral' : statusToneForProcess(a.status)} /></td>
                      <td>
                        <div className="flex flex-wrap items-center gap-1">
                          {a.status === 'ACTIVE' && (
                            <button type="button" onClick={() => handleAlertAction(a, 'acknowledge')} className="rounded bg-[#F28C45] px-2 py-0.5 text-[10px] font-bold text-white">
                              Acknowledge
                            </button>
                          )}
                          {a.status !== 'RESOLVED' && (
                            <button type="button" onClick={() => handleAlertAction(a, 'resolve')} className="rounded bg-[#16A34A] px-2 py-0.5 text-[10px] font-bold text-white">
                              Resolve
                            </button>
                          )}
                          {a.status !== 'RESOLVED' && (
                            assigningAlertKey === a.alert_key ? (
                              <span className="inline-flex items-center gap-1">
                                <input type="text" value={assignOwnerInput} onChange={(e) => setAssignOwnerInput(e.target.value)} placeholder="Owner" className="input w-20 py-0 text-[10px]" />
                                <button type="button" onClick={() => handleAlertAction(a, 'assign', assignOwnerInput.trim())} className="rounded bg-[#383838] px-2 py-0.5 text-[10px] font-bold text-white">
                                  Save
                                </button>
                              </span>
                            ) : (
                              <button
                                type="button"
                                onClick={() => {
                                  setAssigningAlertKey(a.alert_key)
                                  setAssignOwnerInput(a.assigned_owner || user?.username || '')
                                }}
                                className="rounded border border-[#F2DDCE] bg-white px-2 py-0.5 text-[10px] font-bold text-[#555555]"
                              >
                                Assign
                              </button>
                            )
                          )}
                          {a.status !== 'ESCALATED' && a.status !== 'RESOLVED' && (
                            <button type="button" onClick={() => handleAlertAction(a, 'escalate')} className="rounded bg-[#383838] px-2 py-0.5 text-[10px] font-bold text-white">
                              Escalate
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                  {alertsList.length === 0 && (
                    <tr><td colSpan={7} className="py-5 text-center text-[#777777]">No active operational alerts.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </SectionCard>

        <SectionCard
          id="reports-analytics"
          title="Reports & Analytics"
          subtitle="Direct module navigation"
          icon={ChartNoAxesCombined}
          className="lg:col-span-4"
        >
          <div className="grid grid-cols-2 gap-2.5 text-center text-xs">
            {[
              { title: 'Production Reports', desc: 'Shift & cycle summaries', to: '/reports', icon: BarChart3 },
              { title: 'Traceability Reports', desc: 'Batch & basket history', to: '/batches', icon: Package },
              { title: 'Tank Water Reports', desc: 'Water care & cycles', to: '/live', icon: RcplTankIcon },
              { title: 'Digital Log', desc: 'Operator log sheet', to: '/digital-dashboard', icon: FileSpreadsheet },
              { title: 'Basket Image Capture', desc: 'Confirmed HD gallery', to: '/basket-evidence', icon: ImagePlus },
            ].map((item) => {
              const Icon = item.icon
              return (
                <Link
                  key={item.title}
                  to={item.to}
                  className="flex flex-col items-center justify-between gap-1 rounded-xl border border-[#F2DDCE] bg-[#FFFAF6] p-3 transition hover:border-[#F28C45] hover:bg-[#FFF7F0]"
                >
                  <Icon size={18} className="text-[#F28C45]" aria-hidden="true" />
                  <span className="font-bold text-[#555555]">{item.title}</span>
                  <span className="text-[10px] text-[#777777]">{item.desc}</span>
                </Link>
              )
            })}
          </div>
        </SectionCard>
      </div>

      {selectedEvidence && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4" onClick={() => setSelectedEvidence(null)}>
          <div className="max-h-[90vh] w-full max-w-3xl overflow-auto rounded-2xl bg-white p-5" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between border-b border-[#F2DDCE] pb-2">
              <div className="text-sm font-semibold text-[#383838]">
                {selectedEvidence.basket_id} — {selectedEvidence.zone_id} ({selectedEvidence.event_type})
              </div>
              <button type="button" onClick={() => setSelectedEvidence(null)} className="rounded p-1 text-[#777777] hover:bg-[#FFFAF6]" aria-label="Close evidence preview">
                <X size={18} />
              </button>
            </div>
            {selectedEvidence.image_url ? (
              <img src={selectedEvidence.image_url} alt={selectedEvidence.basket_id} className="max-h-[70vh] w-full rounded-xl bg-[#252525] object-contain" />
            ) : (
              <div className="rounded-xl bg-[#FFFAF6] p-8 text-center text-xs font-semibold text-[#DC2626]">
                {selectedEvidence.capture_status || 'IMAGE_CAPTURE_FAILED'}
              </div>
            )}
          </div>
        </div>
      )}

      {fullscreenCam && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4" onClick={() => setFullscreenCam(null)}>
          <div className="w-full max-w-4xl overflow-hidden rounded-2xl bg-white" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between border-b border-[#171717] bg-[#171717] px-4 py-3 text-[#FFFFFF]">
              <span className="text-sm font-bold">{fullscreenCam.camera_id} — {fullscreenCam.label}</span>
              <button type="button" onClick={() => setFullscreenCam(null)} className="rounded p-1 text-neutral-300 hover:text-white" aria-label="Close camera fullscreen">
                <X size={18} />
              </button>
            </div>
            <div className="aspect-video bg-[#252525]">
              {fullscreenCam.online ? (
                <StreamImg src={fullscreenCam.streamUrl} alt={fullscreenCam.camera_id} className="h-full w-full object-contain" />
              ) : (
                <div className="flex h-full items-center justify-center text-sm text-slate-400">
                  Camera is {fullscreenCam.status}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {overdueModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={() => setOverdueModalOpen(false)}>
          <div className="max-h-[85vh] w-full max-w-4xl overflow-auto rounded-2xl bg-white p-5" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between border-b border-[#F2DDCE] pb-2">
              <div>
                <h3 className="text-sm font-semibold text-[#383838]">Overdue Active Baskets</h3>
                <p className="text-[11px] text-[#777777]">
                  Currently active baskets exceeding configured tank/process duration
                </p>
              </div>
              <button type="button" onClick={() => setOverdueModalOpen(false)} className="rounded p-1 text-[#777777] hover:bg-[#FFFAF6]" aria-label="Close overdue baskets">
                <X size={18} />
              </button>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr>
                    <th>Batch ID</th>
                    <th>Basket ID</th>
                    <th>Current Zone</th>
                    <th>Entry Time</th>
                    <th>Allowed Duration</th>
                    <th>Actual Duration</th>
                    <th>Overdue Duration</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {(overdueSummary?.items || []).map((item, idx) => (
                    <tr key={`${item.basket_id}-${item.current_zone}-${idx}`}>
                      <td className="font-medium">{item.batch_id}</td>
                      <td className="font-bold text-[#F28C45]">{item.basket_id}</td>
                      <td>{item.current_zone} – {item.zone_name}</td>
                      <td>{item.entry_at || '—'}</td>
                      <td>{fmtDur(item.allowed_s)}</td>
                      <td>{fmtDur(item.actual_s)}</td>
                      <td className="font-bold text-[#DC2626]">+{fmtDur(item.overdue_s)}</td>
                      <td><StatusBadge label={item.status || 'OVERDUE'} tone="danger" /></td>
                    </tr>
                  ))}
                  {(overdueSummary?.items || []).length === 0 && (
                    <tr><td colSpan={8} className="py-6 text-center text-[#777777]">No active overdue baskets.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {waterChangeModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={() => setWaterChangeModalOpen(false)}>
          <div className="max-h-[85vh] w-full max-w-4xl overflow-auto rounded-2xl bg-white p-5" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between border-b border-[#F2DDCE] pb-2">
              <div>
                <h3 className="text-sm font-semibold text-[#383838]">Tank Water Change Schedule (Z1, Z4, Z5, Z6, Z7)</h3>
                <p className="text-[11px] text-[#777777]">
                  Configured maintenance intervals and confirmed water-change dates (Z2 &amp; Z3 excluded)
                </p>
              </div>
              <button type="button" onClick={() => setWaterChangeModalOpen(false)} className="rounded p-1 text-[#777777] hover:bg-[#FFFAF6]" aria-label="Close water change schedule">
                <X size={18} />
              </button>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr>
                    <th>Zone ID</th>
                    <th>Tank Name</th>
                    <th>Last Water Change</th>
                    <th>Interval</th>
                    <th>Next Due Date</th>
                    <th>Days Remaining / Overdue</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {(waterChangeSummary?.items || []).map((item) => (
                    <tr key={item.zone_id}>
                      <td className="font-bold">{item.zone_id}</td>
                      <td>{item.tank_name}</td>
                      <td>{item.last_change_date || 'Not Configured'}</td>
                      <td>{item.interval_label || 'Not Configured'}</td>
                      <td>{item.next_due_date || 'Not Configured'}</td>
                      <td>
                        {item.status === 'OVERDUE'
                          ? `${item.overdue_days}d overdue`
                          : item.status === 'DUE'
                            ? 'Due Today'
                            : item.status === 'UPCOMING'
                              ? `${item.days_remaining}d remaining`
                              : 'Not Configured'}
                      </td>
                      <td>
                        <StatusBadge
                          label={item.status}
                          tone={
                            item.status === 'OVERDUE'
                              ? 'danger'
                              : item.status === 'DUE'
                                ? 'warning'
                                : item.status === 'UPCOMING'
                                  ? 'success'
                                  : 'neutral'
                          }
                        />
                      </td>
                    </tr>
                  ))}
                  {(waterChangeSummary?.items || []).length === 0 && (
                    <tr><td colSpan={7} className="py-6 text-center text-[#777777]">Water change schedule not configured.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {alertHistoryOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={() => setAlertHistoryOpen(false)}>
          <div className="max-h-[85vh] w-full max-w-3xl overflow-auto rounded-2xl bg-white p-5" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between border-b border-[#F2DDCE] pb-2">
              <h3 className="text-sm font-semibold text-[#383838]">Alert Lifecycle History</h3>
              <button type="button" onClick={() => setAlertHistoryOpen(false)} className="rounded p-1 text-[#777777] hover:bg-[#FFFAF6]" aria-label="Close alert history">
                <X size={18} />
              </button>
            </div>
            <table className="w-full text-xs">
              <thead>
                <tr><th>Alert Key</th><th>Status</th><th>Owner</th><th>Updated</th></tr>
              </thead>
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
                  <tr><td colSpan={4} className="py-6 text-center text-[#777777]">No alert lifecycle history recorded.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
