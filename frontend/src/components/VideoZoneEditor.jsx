import { useState } from 'react'

export const ZONE_COLORS = [
  '#EF4444', '#F97316', '#EAB308', '#22C55E',
  '#3B82F6', '#A855F7', '#EC4899', '#14B8A6',
]

export function VideoZoneOverlaySvg({
  zones,
  draftPoints,
  showOverlays,
  drawingMode,
  onAddPoint,
}) {
  if (!showOverlays && !drawingMode) return null

  const handleClick = (e) => {
    if (!drawingMode || !onAddPoint) return
    const rect = e.currentTarget.getBoundingClientRect()
    if (!rect.width || !rect.height) return
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))
    onAddPoint([Number(nx.toFixed(4)), Number(ny.toFixed(4))])
  }

  return (
    <svg
      viewBox="0 0 1000 1000"
      preserveAspectRatio="none"
      data-testid="video-zone-svg-overlay"
      onClick={handleClick}
      className={`absolute inset-0 w-full h-full ${drawingMode ? 'cursor-crosshair pointer-events-auto' : 'pointer-events-none'}`}
    >
      {showOverlays && zones.map((z) => {
        if (!Array.isArray(z.polygon) || z.polygon.length < 3) return null
        const ptsAttr = z.polygon.map((p) => `${p[0] * 1000},${p[1] * 1000}`).join(' ')
        const cx = (z.polygon.reduce((s, p) => s + p[0], 0) / z.polygon.length) * 1000
        const cy = (z.polygon.reduce((s, p) => s + p[1], 0) / z.polygon.length) * 1000
        return (
          <g key={z.zone_id}>
            <polygon
              points={ptsAttr}
              fill={z.color}
              fillOpacity={0.18}
              stroke={z.color}
              strokeWidth={4}
            />
            <rect
              x={Math.max(4, cx - 90)}
              y={Math.max(4, cy - 16)}
              width={180}
              height={32}
              rx={6}
              fill={z.color}
              fillOpacity={0.9}
            />
            <text
              x={cx}
              y={cy + 5}
              textAnchor="middle"
              fill="#ffffff"
              fontSize="22"
              fontWeight="bold"
            >
              {z.zone_id} · {z.tank_name}
            </text>
          </g>
        )
      })}

      {drawingMode && draftPoints.length > 0 && (
        <g>
          <polyline
            points={draftPoints.map((p) => `${p[0] * 1000},${p[1] * 1000}`).join(' ')}
            fill="rgba(59, 130, 246, 0.2)"
            stroke="#3B82F6"
            strokeWidth={4}
            strokeDasharray="10 6"
          />
          {draftPoints.map((p, idx) => (
            <circle key={idx} cx={p[0] * 1000} cy={p[1] * 1000} r={8} fill="#3B82F6" stroke="#ffffff" strokeWidth={3} />
          ))}
        </g>
      )}
    </svg>
  )
}

export default function VideoZoneEditor({
  zones,
  setZones,
  videoDimensions,
  drawingMode,
  setDrawingMode,
  draftPoints,
  setDraftPoints,
  showOverlays,
  setShowOverlays,
  disabled,
}) {
  const [editingId, setEditingId] = useState(null)
  const [zoneName, setZoneName] = useState('')
  const [tankName, setTankName] = useState('')
  const [entryDir, setEntryDir] = useState('any')
  const [exitDir, setExitDir] = useState('any')
  const [durationLimit, setDurationLimit] = useState('')
  const [formError, setFormError] = useState(null)

  const resetForm = () => {
    setEditingId(null)
    setZoneName('')
    setTankName('')
    setEntryDir('any')
    setExitDir('any')
    setDurationLimit('')
    setDraftPoints([])
    setDrawingMode(false)
    setFormError(null)
  }

  const startNewZone = () => {
    const nextIdx = zones.length + 1
    setEditingId(null)
    setZoneName(`Tank Zone ${nextIdx}`)
    setTankName(`Tank ${nextIdx}`)
    setEntryDir('any')
    setExitDir('any')
    setDurationLimit('')
    setDraftPoints([])
    setDrawingMode(true)
    setFormError(null)
  }

  const startEditZone = (z) => {
    setEditingId(z.zone_id)
    setZoneName(z.zone_name)
    setTankName(z.tank_name)
    setEntryDir(z.entry_direction || 'any')
    setExitDir(z.exit_direction || 'any')
    setDurationLimit(z.duration_limit_s ? String(z.duration_limit_s) : '')
    setDraftPoints(z.polygon || [])
    setDrawingMode(true)
    setFormError(null)
  }

  const saveZone = () => {
    if (!zoneName.trim() || !tankName.trim()) {
      setFormError('Zone Name and Tank Name are required.')
      return
    }
    if (draftPoints.length < 3) {
      setFormError('Click at least 3 polygon points over the video before saving.')
      return
    }
    const dlim = durationLimit.trim() ? Number(durationLimit) : null
    if (dlim !== null && (!Number.isFinite(dlim) || dlim <= 0)) {
      setFormError('Duration limit must be a positive number of seconds.')
      return
    }

    if (editingId) {
      setZones(zones.map((z) => (
        z.zone_id === editingId
          ? {
            ...z,
            zone_name: zoneName.trim(),
            tank_name: tankName.trim(),
            entry_direction: entryDir,
            exit_direction: exitDir,
            duration_limit_s: dlim,
            polygon: draftPoints,
            video_width: videoDimensions.width || z.video_width,
            video_height: videoDimensions.height || z.video_height,
          }
          : z
      )))
    } else {
      const nextNum = zones.length + 1
      const zoneId = `Z${nextNum}`
      setZones([
        ...zones,
        {
          zone_id: zoneId,
          zone_name: zoneName.trim(),
          tank_name: tankName.trim(),
          seq: nextNum,
          color: ZONE_COLORS[(nextNum - 1) % ZONE_COLORS.length],
          entry_direction: entryDir,
          exit_direction: exitDir,
          duration_limit_s: dlim,
          polygon: draftPoints,
          video_width: videoDimensions.width || 640,
          video_height: videoDimensions.height || 360,
        },
      ])
    }
    resetForm()
  }

  const deleteZone = (zoneId) => {
    const filtered = zones.filter((z) => z.zone_id !== zoneId).map((z, i) => ({ ...z, seq: i + 1 }))
    setZones(filtered)
    if (editingId === zoneId) resetForm()
  }

  return (
    <div className="border border-slate-200 rounded-lg p-3 bg-slate-50 space-y-3" data-testid="video-zone-editor">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-600">
            Manual Tank Zone Editor ({zones.length} saved)
          </div>
          <div className="text-xs text-slate-500">
            Draw tank polygons directly over the video before starting analysis.
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn btn-primary !py-1 !text-xs" onClick={startNewZone} disabled={disabled}>
            + Add Zone
          </button>
          <button
            type="button"
            className="btn btn-ghost !py-1 !text-xs"
            onClick={() => setShowOverlays(!showOverlays)}
          >
            {showOverlays ? 'Hide Overlays' : 'Show Overlays'}
          </button>
          {zones.length > 0 && (
            <button
              type="button"
              className="btn btn-ghost !py-1 !text-xs text-red-600"
              onClick={() => { setZones([]); resetForm() }}
              disabled={disabled}
            >
              Clear All Zones
            </button>
          )}
        </div>
      </div>

      {drawingMode && (
        <div className="p-3 rounded bg-white border border-blue-200 space-y-2 text-xs">
          <div className="font-semibold text-blue-900">
            {editingId ? `Editing ${editingId}` : 'Drawing New Tank Zone'} — Click points directly on the video ({draftPoints.length} points)
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-5 gap-2">
            <input
              type="text"
              placeholder="Zone Name"
              value={zoneName}
              onChange={(e) => setZoneName(e.target.value)}
              className="px-2 py-1 border rounded"
            />
            <input
              type="text"
              placeholder="Tank Name / ID"
              value={tankName}
              onChange={(e) => setTankName(e.target.value)}
              className="px-2 py-1 border rounded"
            />
            <select value={entryDir} onChange={(e) => setEntryDir(e.target.value)} className="px-2 py-1 border rounded">
              <option value="any">Entry: Any direction</option>
              <option value="left_to_right">Entry: Left → Right</option>
              <option value="right_to_left">Entry: Right → Left</option>
              <option value="top_to_bottom">Entry: Top → Bottom</option>
              <option value="bottom_to_top">Entry: Bottom → Top</option>
            </select>
            <select value={exitDir} onChange={(e) => setExitDir(e.target.value)} className="px-2 py-1 border rounded">
              <option value="any">Exit: Any direction</option>
              <option value="left_to_right">Exit: Left → Right</option>
              <option value="right_to_left">Exit: Right → Left</option>
              <option value="top_to_bottom">Exit: Top → Bottom</option>
              <option value="bottom_to_top">Exit: Bottom → Top</option>
            </select>
            <input
              type="number"
              min="1"
              placeholder="Limit (sec, opt)"
              value={durationLimit}
              onChange={(e) => setDurationLimit(e.target.value)}
              className="px-2 py-1 border rounded"
            />
          </div>
          {formError && <div className="text-red-600 font-medium">{formError}</div>}
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn btn-primary !py-1 !text-xs" onClick={saveZone}>
              Save Zone
            </button>
            <button type="button" className="btn btn-ghost !py-1 !text-xs" onClick={() => setDraftPoints([])}>
              Reset Points
            </button>
            <button type="button" className="btn btn-ghost !py-1 !text-xs" onClick={resetForm}>
              Cancel Drawing
            </button>
          </div>
        </div>
      )}

      {zones.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {zones.map((z) => (
            <div
              key={z.zone_id}
              className="flex items-center gap-2 px-2.5 py-1 rounded-full bg-white border text-xs"
              style={{ borderColor: z.color }}
            >
              <span className="w-2.5 h-2.5 rounded-full inline-block" style={{ backgroundColor: z.color }} />
              <strong>{z.zone_id}</strong>
              <span>{z.tank_name}</span>
              <span className="text-slate-400">({z.polygon?.length || 0} pts)</span>
              <button type="button" className="text-blue-600 hover:underline" onClick={() => startEditZone(z)} disabled={disabled}>
                Edit
              </button>
              <button type="button" className="text-red-600 hover:underline" onClick={() => deleteZone(z.zone_id)} disabled={disabled}>
                Delete
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
