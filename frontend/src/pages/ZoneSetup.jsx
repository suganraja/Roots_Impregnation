import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, CAMERA_REQUEST_TIMEOUT_MS, ZONE_COLORS, ZONE_NAMES } from '../api.jsx'
import ZoneEditor from '../components/ZoneEditor.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader, useToast } from '../components/common.jsx'
import { Camera, CheckCircle2, Layers3, Radio } from 'lucide-react'
import './ZoneSetup.css'

const MIN_POINTS = 3
const POLL_MS = 3000

/* ---- coordinate space helpers ------------------------------------------------
 * Drawn points live in DISPLAY (encoded preview) pixels. The backend stores them in
 * ORIGINAL frame pixels. Convert between the two so polygon accuracy survives
 * preview resizing, window changes and aspect-ratio changes. ------------------ */
const toDisplay = (pts, ow, oh, ew, eh) =>
  pts.map(([x, y]) => [Number((x * ew / ow).toFixed(2)), Number((y * eh / oh).toFixed(2))])
const toOriginal = (pts, ew, eh, ow, oh) =>
  pts.map(([x, y]) => [Number((x * ow / ew).toFixed(2)), Number((y * oh / eh).toFixed(2))])

const pointsEqual = (a, b) => {
  if (!a || !b || a.length !== b.length) return false
  return a.every(([x, y], i) => Math.abs(x - (b[i] || [0, 0])[0]) < 0.01 &&
                                 Math.abs(y - (b[i] || [0, 0])[1]) < 0.01)
}

const statusText = (s) => ({
  ONLINE: 'Online', CONNECTING: 'Connecting', RECONNECTING: 'Reconnecting',
  OFFLINE: 'Offline', ERROR: 'Stream error', CONFIGURED: 'Configured',
}[s] || s || 'Unknown')

export default function ZoneSetup() {
  const [cameras, setCameras] = useState([])
  const [cameraLoading, setCameraLoading] = useState(true)
  const [cameraLoadError, setCameraLoadError] = useState(null)
  const [cameraLoadAttempt, setCameraLoadAttempt] = useState(0)
  const [selectedCameraId, setSelectedCameraId] = useState(null)
  const [selectedZoneIndex, setSelectedZoneIndex] = useState(null)
  const [frame, setFrame] = useState(null)        // {imageUrl, encW, encH, origW, origH, status, error}
  const [drafts, setDrafts] = useState({})        // cameraId => {zones, origW, origH, encW, encH}
  const [status, setStatus] = useState(null)      // {kind, text} banner
  const [saving, setSaving] = useState({})        // `${cameraId}:${zoneId}` => true
  const [deleting, setDeleting] = useState({})
  const [editorResetKey, setEditorResetKey] = useState(0)
  const [cameraStatus, setCameraStatus] = useState({})
  const [toast] = useToast()

  const undoStack = useRef({})    // cameraId => [zonesSnapshot, ...]
  const redoStack = useRef({})
  const draftRef = useRef({})     // cameraId => {zones, origW, origH, encW, encH}
  const frameRequestId = useRef(0)

  /* ---------- cameras ---------- */
  const loadCameras = useCallback(async (signal) => {
    setCameraLoading(true)
    setCameraLoadError(null)
    try {
      const rows = await api('/api/global-live/cameras', { signal })
      if (signal?.aborted) return
      setCameras(rows)
      if (rows.length) setSelectedCameraId(current => current || rows[0].camera_id)
    } catch (e) {
      if (!signal?.aborted && e?.name !== 'AbortError') {
        setCameraLoadError(e.message || 'Could not load cameras')
      }
    } finally {
      if (!signal?.aborted) setCameraLoading(false)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    loadCameras(controller.signal)
    return () => controller.abort()
  }, [loadCameras, cameraLoadAttempt])

  /* ---------- per-camera connection status (independent per camera) ---------- */
  useEffect(() => {
    const ids = cameras.map((c) => c.camera_id)
    let running = true
    const poll = async () => {
      if (!running) return
      await Promise.all(ids.map(async (cid) => {
        try {
          const st = await api(`/api/global-live/cameras/${cid}/status`)
          if (running) setCameraStatus((prev) => ({ ...prev, [cid]: st }))
        } catch { /* keep last known */ }
      }))
    }
    poll()
    const t = setInterval(poll, POLL_MS)
    return () => { running = false; clearInterval(t) }
  }, [cameras])

  /* ---------- draft history (undo/redo) ---------- */
  const historyKey = (cid, zoneId) => zoneId ? `${cid}:${zoneId}` : cid
  const pushHistory = (cid, zones, zoneId = null) => {
    const key = historyKey(cid, zoneId)
    const stack = undoStack.current[key] || []
    const last = stack[stack.length - 1]
    if (last && JSON.stringify(last) === JSON.stringify(zones)) return
    stack.push(JSON.parse(JSON.stringify(zones)))
    if (stack.length > 50) stack.shift()
    undoStack.current[key] = stack
    redoStack.current[key] = []
  }
  const commitZones = useCallback((cid, next, options = {}) => {
    const current = draftRef.current[cid]?.zones || []
    const resolved = typeof next === 'function' ? next(current) : next
    if (options.begin) {
      pushHistory(cid, current, options.zoneId)
    } else if (options.record !== false) {
      pushHistory(cid, current, options.zoneId)
    }
    const d = draftRef.current[cid] || { zones: [], origW: 0, origH: 0, encW: 0, encH: 0 }
    d.zones = resolved
    draftRef.current[cid] = d
    setDrafts((prev) => ({ ...prev, [cid]: d }))
  }, [])

  const undo = useCallback(() => {
    if (!selectedCameraId) return
    const zoneId = draftRef.current[selectedCameraId]?.zones[selectedZoneIndex]?.zone_id
    const key = historyKey(selectedCameraId, zoneId)
    const stack = undoStack.current[key] || undoStack.current[selectedCameraId] || []
    const prev = stack.pop()
    if (!prev) return
    redoStack.current[key] = redoStack.current[key] || []
    redoStack.current[key].push(JSON.parse(JSON.stringify(draftRef.current[selectedCameraId]?.zones || [])))
    const d = draftRef.current[selectedCameraId] || {}
    d.zones = prev
    draftRef.current[selectedCameraId] = d
    setDrafts((prevState) => ({ ...prevState, [selectedCameraId]: d }))
    setSelectedZoneIndex((i) => (i == null || i >= prev.length ? Math.max(0, prev.length - 1) : i))
  }, [selectedCameraId, selectedZoneIndex])

  const redo = useCallback(() => {
    if (!selectedCameraId) return
    const zoneId = draftRef.current[selectedCameraId]?.zones[selectedZoneIndex]?.zone_id
    const key = historyKey(selectedCameraId, zoneId)
    const stack = redoStack.current[key] || redoStack.current[selectedCameraId] || []
    const nxt = stack.pop()
    if (!nxt) return
    const d = draftRef.current[selectedCameraId] || {}
    d.zones = nxt
    draftRef.current[selectedCameraId] = d
    setDrafts((prevState) => ({ ...prevState, [selectedCameraId]: d }))
  }, [selectedCameraId, selectedZoneIndex])

  /* ---------- frame loading ---------- */
  const loadFrame = useCallback(async (cid) => {
    const requestId = ++frameRequestId.current
    setFrame({ imageUrl: null, encW: 0, encH: 0, origW: 0, origH: 0, status: 'loading', error: null })
    try {
      const r = await api(`/api/global-live/cameras/${cid}/frame?_=${Date.now()}`, {
        timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
      })
      const blob = await r.blob()
      const imageUrl = URL.createObjectURL(blob)
      if (requestId !== frameRequestId.current) {
        URL.revokeObjectURL(imageUrl)
        return
      }
      const encW = Number(r.headers.get('X-Frame-Width') || 0)
      const encH = Number(r.headers.get('X-Frame-Height') || 0)
      const origW = Number(r.headers.get('X-Frame-Original-Width') || encW || 0)
      const origH = Number(r.headers.get('X-Frame-Original-Height') || encH || 0)
      setFrame({ imageUrl, encW, encH, origW, origH, status: 'ready', error: null })

      const d = draftRef.current[cid]
      if (d && d.zones.length && (d.encW !== encW || d.encH !== encH)) {
        // preview resolution changed: rescale stored points through original space
        d.zones.forEach((z) => {
          if (z.points.length) {
            const orig = toOriginal(z.points, d.encW, d.encH, d.origW || origW, d.origH || origH)
            z.points = toDisplay(orig, d.origW || origW, d.origH || origH, encW, encH)
          }
        })
        d.encW = encW; d.encH = encH
        commitZones(cid, d.zones, { record: false })
      }
    } catch (e) {
      if (requestId !== frameRequestId.current) return
      setFrame({ imageUrl: null, encW: 0, encH: 0, origW: 0, origH: 0, status: 'error',
                 error: e.message || 'Could not load the live frame' })
      setStatus({ kind: 'error', text: `${cid}: ${e.message}` })
    }
  }, [commitZones])

  /* ---------- camera selection ---------- */
  const selectCamera = useCallback(async (cid) => {
    frameRequestId.current += 1
    setSelectedCameraId(cid)
    setSelectedZoneIndex(null)
    setEditorResetKey((key) => key + 1)
    setFrame(null)

    const cam = cameras.find((c) => c.camera_id === cid)
    const zones = (cam?.zones || []).map((z) => ({
      ...z,
      points: z.points && z.points.length ? [...z.points] : [],
      saved: Boolean(z.points && z.points.length >= MIN_POINTS),
    }))

    const draft = { zones, origW: 0, origH: 0, encW: 0, encH: 0 }
    draftRef.current[cid] = draft
    setDrafts((prev) => ({ ...prev, [cid]: draft }))
    undoStack.current[cid] = []
    redoStack.current[cid] = []
    zones.forEach((zone) => {
      undoStack.current[historyKey(cid, zone.zone_id)] = []
      redoStack.current[historyKey(cid, zone.zone_id)] = []
    })
    setSelectedZoneIndex(zones.length ? 0 : null)

    await loadFrame(cid)
  }, [cameras, loadFrame])

  useEffect(() => {
    if (!frame?.imageUrl) return undefined
    const imageUrl = frame.imageUrl
    return () => URL.revokeObjectURL(imageUrl)
  }, [frame?.imageUrl])

  useEffect(() => () => {
    frameRequestId.current += 1
  }, [])

  useEffect(() => {
    if (selectedCameraId && !draftRef.current[selectedCameraId]) {
      selectCamera(selectedCameraId)
    }
  }, [selectedCameraId, selectCamera])

  /* ---------- derived ---------- */
  const currentDraft = useMemo(() => {
    if (!selectedCameraId) return null
    return drafts[selectedCameraId] || draftRef.current[selectedCameraId] || null
  }, [drafts, selectedCameraId])

  const currentZone = useMemo(() => {
    if (!currentDraft || selectedZoneIndex == null) return null
    return currentDraft.zones[selectedZoneIndex] || null
  }, [drafts, currentDraft, selectedZoneIndex])

  const cam = useMemo(() => cameras.find((c) => c.camera_id === selectedCameraId) || {}, [cameras, selectedCameraId])
  const totalZoneCount = cameras.reduce((total, camera) => total + (camera.zones?.length || 0), 0)
  const savedZoneCount = cameras.reduce(
    (total, camera) => total + (camera.zones || []).filter((zone) => zone.saved).length,
    0,
  )
  const onlineCameraCount = cameras.filter((camera) =>
    ['ONLINE', 'STREAMING'].includes(String(cameraStatus[camera.camera_id]?.status || '').toUpperCase())
  ).length

  const encW = frame?.encW || 0
  const encH = frame?.encH || 0
  const origW = frame?.origW || encW || 1
  const origH = frame?.origH || encH || 1

  /* ---------- zone actions ---------- */
  const markZoneSaved = useCallback((cid, zoneId, savedPointsOriginal) => {
    const d = draftRef.current[cid]
    if (!d) return
    const z = d.zones.find((z) => z.zone_id === zoneId)
    if (!z) return
    const eW = d.encW || encW
    const eH = d.encH || encH
    const oW = d.origW || origW
    const oH = d.origH || origH
    z.points = toDisplay(savedPointsOriginal, oW, oH, eW, eH)
    z.saved = true
    z.version = (z.version || 0) + 1
    commitZones(cid, d.zones, { record: false, zoneId })
    setDrafts((prev) => ({ ...prev, [cid]: { ...prev[cid] } }))
  }, [encW, encH, origW, origH, commitZones])

  const saveZone = useCallback(async () => {
    if (!selectedCameraId || !currentZone || !frame) return
    const pts = currentZone.points || []
    if (pts.length < MIN_POINTS) {
      setStatus({ kind: 'error', text: `Draw at least ${MIN_POINTS} points before saving.` })
      return
    }
    const key = `${selectedCameraId}:${currentZone.zone_id}`
    if (saving[key]) return
    setSaving((prev) => ({ ...prev, [key]: true }))
    try {
      const saved = await api('/api/global-live/zones/config', {
        method: 'PUT',
        json: {
          camera_id: selectedCameraId,
          zone_id: currentZone.zone_id,
          name: currentZone.name,
          process: currentZone.process,
          seq: currentZone.seq,
          color: currentZone.color,
          points: toOriginal(pts, encW, encH, origW, origH),
          frame_width: origW,
          frame_height: origH,
        },
      })
      const config = saved.config || saved
      markZoneSaved(selectedCameraId, currentZone.zone_id, config.points || [])
      setCameras((rows) => rows.map((row) => {
        if (row.camera_id !== selectedCameraId) return row
        return {
          ...row,
          zones: row.zones.map((z) => z.zone_id === currentZone.zone_id
            ? { ...z, saved: true, points: config.points || [], version: config.version }
            : z),
        }
      }))
      setStatus({ kind: 'ok', text: `${currentZone.zone_id} saved for ${selectedCameraId} (v${config.version}). Stored in original frame coordinates.` })
    } catch (e) {
      setStatus({ kind: 'error', text: `Save failed: ${e.message}` })
    } finally {
      setSaving((prev) => ({ ...prev, [key]: false }))
    }
  }, [selectedCameraId, currentZone, frame, encW, encH, origW, origH, markZoneSaved, saving])

  const cancelZone = useCallback(() => {
    if (!selectedCameraId || !currentZone) return
    const saved = (cam.zones || []).find((z) => z.zone_id === currentZone.zone_id)
    const savedPts = saved?.points?.length
      ? toDisplay(saved.points, saved.frame_width || origW, saved.frame_height || origH, encW, encH)
      : []
    const unsaved = !pointsEqual(currentZone.points || [], savedPts)
    if (unsaved &&
        !window.confirm(`Discard unsaved changes to ${currentZone.zone_id} ${currentZone.name}?`)) return
    const d = draftRef.current[selectedCameraId]
    const z = d && d.zones.find((z) => z.zone_id === currentZone.zone_id)
    if (!saved || !z) return
    const eW = d?.encW || encW
    const eH = d?.encH || encH
    z.points = saved.points && saved.points.length
      ? toDisplay(saved.points, saved.frame_width || origW, saved.frame_height || origH, eW, eH)
      : []
    z.saved = Boolean(saved.points && saved.points.length >= MIN_POINTS)
    commitZones(selectedCameraId, d.zones, { record: false, zoneId: currentZone.zone_id })
    undoStack.current[historyKey(selectedCameraId, currentZone.zone_id)] = []
    redoStack.current[historyKey(selectedCameraId, currentZone.zone_id)] = []
    setEditorResetKey((key) => key + 1)
    setStatus({ kind: 'info', text: `${currentZone.zone_id} reverted to the last saved configuration.` })
  }, [selectedCameraId, currentZone, cam, encW, encH, origW, origH, commitZones])

  const deleteZone = useCallback(async () => {
    if (!selectedCameraId || !currentZone) return
    if (!window.confirm(`Delete the saved polygon for ${currentZone.zone_id} ${currentZone.name}?`)) return
    const key = `${selectedCameraId}:${currentZone.zone_id}`
    if (deleting[key]) return
    setDeleting((prev) => ({ ...prev, [key]: true }))
    try {
      await api(`/api/global-live/zones/${selectedCameraId}/${currentZone.zone_id}/clear`, { method: 'POST' })
      const d = draftRef.current[selectedCameraId]
      if (d) {
        const z = d.zones.find((zone) => zone.zone_id === currentZone.zone_id)
        if (z) {
          z.points = []
          z.saved = false
        }
        commitZones(selectedCameraId, d.zones, { record: false, zoneId: currentZone.zone_id })
      }
      setCameras((rows) => rows.map((row) => row.camera_id === selectedCameraId
        ? {
            ...row,
            zones: row.zones.map((zone) => zone.zone_id === currentZone.zone_id
              ? { ...zone, points: [], saved: false, version: 0 }
              : zone),
          }
        : row))
      undoStack.current[historyKey(selectedCameraId, currentZone.zone_id)] = []
      redoStack.current[historyKey(selectedCameraId, currentZone.zone_id)] = []
      setEditorResetKey((key) => key + 1)
      setStatus({ kind: 'ok', text: `${currentZone.zone_id} polygon deleted.` })
    } catch (e) {
      setStatus({ kind: 'error', text: `Delete failed: ${e.message}` })
    } finally {
      setDeleting((prev) => ({ ...prev, [key]: false }))
    }
  }, [selectedCameraId, currentZone, commitZones, deleting])

  const zoneUnsaved = useCallback((z) => {
    if (!selectedCameraId) return false
    const saved = (cam.zones || []).find((s) => s.zone_id === z.zone_id)
    const savedPts = saved && saved.points
      ? toDisplay(saved.points, saved.frame_width || origW, saved.frame_height || origH, encW, encH)
      : []
    return !pointsEqual(z.points || [], savedPts)
  }, [selectedCameraId, cam, origW, origH, encW, encH])

  const hasUnsavedAnywhere = useCallback(() => {
    return Object.values(drafts).some((d) =>
      d.zones.some((z) => (z.points || []).length >= MIN_POINTS && zoneUnsaved(z))
    )
  }, [drafts, zoneUnsaved])

  /* ---------- leave protection ---------- */
  useEffect(() => {
    const onBeforeUnload = (e) => {
      if (hasUnsavedAnywhere()) {
        e.preventDefault()
        e.returnValue = ''
        return ''
      }
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [hasUnsavedAnywhere])

  return (
    <div className="rd-dashboard zone-setup-page zone-setup-dashboard">
      {toast}
      <PageHeader
        eyebrow="PLANT MONITORING / CONFIGURATION"
        title="Zone & Tank Setup"
        subtitle="Select a camera, configure its tank zones and save polygon boundaries for live monitoring."
      >
        <div className="zone-header-badges">
          <span className="zone-header-badge">
            <Camera size={14} />
            {cameras.length} cameras
          </span>
          <span className="zone-header-badge">
            <Radio size={14} />
            {onlineCameraCount} online
          </span>
        </div>
      </PageHeader>
      {cameraLoadError && (
        <Banner kind="error">
          Could not load cameras: {cameraLoadError}{' '}
          <button type="button" className="btn btn-ghost !py-1" onClick={() => setCameraLoadAttempt(attempt => attempt + 1)}>
            Retry
          </button>
        </Banner>
      )}
      {cameraLoading && <div role="status" className="text-sm text-slate-500">Loading cameras...</div>}
      {!cameraLoading && !cameraLoadError && cameras.length === 0 && (
        <Banner kind="warn">No cameras are currently available for zone setup.</Banner>
      )}
      {status && <Banner kind={status.kind}>{status.text}</Banner>}

      <section className="rd-section zone-summary-section" aria-label="Zone setup summary">
        <div className="rd-section-heading zone-dashboard-heading">
          <div className="zone-heading-copy">
            <span className="rd-heading-icon"><Layers3 size={19} /></span>
            <div>
              <span className="rd-eyebrow">OVERVIEW</span>
              <h2>Configuration overview</h2>
              <p className="rd-section-note">Live status of assigned cameras and saved zone polygons.</p>
            </div>
          </div>
        </div>
        <div className="rd-metrics-grid zone-metrics-grid">
          <article className="rd-metric rd-tone-orange">
            <div className="zone-metric-top">
              <span className="rd-metric-icon"><Camera size={19} /></span>
              <span className="rd-metric-index">01</span>
            </div>
            <div className="zone-metric-content">
              <p className="rd-metric-label">Assigned cameras</p>
              <p className="rd-metric-value">{cameras.length}</p>
              <p className="rd-metric-note">Cameras available for zone setup</p>
            </div>
          </article>
          <article className="rd-metric rd-tone-green">
            <div className="zone-metric-top">
              <span className="rd-metric-icon"><Radio size={19} /></span>
              <span className="rd-metric-index">02</span>
            </div>
            <div className="zone-metric-content">
              <p className="rd-metric-label">Cameras online</p>
              <p className="rd-metric-value">{onlineCameraCount}</p>
              <p className="rd-metric-note">Connected and ready to preview</p>
            </div>
          </article>
          <article className="rd-metric rd-tone-blue">
            <div className="zone-metric-top">
              <span className="rd-metric-icon"><CheckCircle2 size={19} /></span>
              <span className="rd-metric-index">03</span>
            </div>
            <div className="zone-metric-content">
              <p className="rd-metric-label">Configured zones</p>
              <p className="rd-metric-value">{savedZoneCount}<span> / {totalZoneCount}</span></p>
              <p className="rd-metric-note">Saved polygon boundaries</p>
            </div>
          </article>
        </div>
      </section>

      <div className="zone-workspace-grid">
        {/* ---- camera cards ---- */}
        <div className="zone-camera-panel">
          <div className="zone-panel-header zone-dashboard-heading">
            <div className="zone-heading-copy">
              <span className="rd-heading-icon"><Camera size={19} /></span>
              <div>
                <span className="rd-eyebrow">CAMERA SELECTION</span>
                <h2>Cameras</h2>
                <p className="rd-section-note">Select a camera to edit its tank zones.</p>
              </div>
            </div>
            <span className="zone-camera-count">{cameras.length} CAMERAS</span>
          </div>
          <div className="zone-camera-grid">
            {cameras.map((c) => {
              const selected = selectedCameraId === c.camera_id
              const st = cameraStatus[c.camera_id] || {}
              const savedCount = c.zones.filter((z) => z.saved).length
              return (
                <div
                  key={c.camera_id}
                  onClick={() => selectCamera(c.camera_id)}
                  className={`zone-camera-card${selected ? ' is-selected' : ''}${st.status === 'ONLINE' ? ' is-online' : ''}${st.status === 'ERROR' || st.status === 'OFFLINE' ? ' is-offline' : ''}`}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => e.key === 'Enter' && selectCamera(c.camera_id)}
                >
                  <div className="zone-camera-header">
                    <span className="zone-camera-number">{c.camera_id.replace('CAM-', '')}</span>
                    <div className="zone-camera-name">
                      <strong>{c.name || c.camera_id}</strong>
                      <span className="zone-camera-id">{c.camera_id}</span>
                    </div>
                    <span className={`zone-status-dot is-${(st.status || '').toLowerCase()}`} />
                  </div>
                  <div className="zone-camera-zones">
                    {c.zones.map((z) => (
                      <span key={z.zone_id} className={`zone-chip ${z.saved ? 'zone-chip-saved' : 'zone-chip-unsaved'}`}>
                        {z.zone_id}
                      </span>
                    ))}
                  </div>
                  <div className="zone-camera-footer">
                    <span className="zone-saved-chip">{savedCount} of {c.zones.length} saved</span>
                    <span className="zone-status-text">{statusText(st.status)}{st.error ? ` &mdash; ${st.error}` : ''}</span>
                  </div>
                </div>
              )
            })}
          </div>
          {cameras.length === 0 && <div className="zone-empty">No cameras available.</div>}
        </div>

        {/* ---- frame + editor + zones ---- */}
        <div className="zone-frame-panel">
          <div className="zone-editor-heading zone-dashboard-heading">
            <div className="zone-heading-copy">
              <span className="rd-heading-icon"><Layers3 size={19} /></span>
              <div>
                <span className="rd-eyebrow">ZONE CONFIGURATION</span>
                <h2>Polygon editor</h2>
                <p className="rd-section-note">Draw, adjust and save the selected tank boundary.</p>
              </div>
            </div>
          </div>
          <div className="zone-frame-header">
            <div>
              {selectedCameraId ? (
                <>
                  <span className="zone-frame-cam">{selectedCameraId} &bull; {cam.name || ''}</span>
                  {frame && frame.origW && frame.origH && <span className="zone-frame-size">{frame.origW}&times;{frame.origH} original frame</span>}
                </>
              ) : <span className="zone-frame-cam">Select a camera</span>}
            </div>
            <div className="zone-frame-status">
              {frame?.status === 'loading' && <span className="zone-status-chip zone-status-loading">Loading live frame&hellip;</span>}
              {frame?.status === 'error' && <span className="zone-status-chip zone-status-error">{frame.error}</span>}
              {frame?.status === 'ready' && <span className="zone-status-chip zone-status-ready">Live frame</span>}
            </div>
          </div>

          <div className="zone-canvas-wrap">
            {!frame || frame.status === 'loading' ? (
              <div className="zone-empty-frame">Loading live camera frame&hellip;</div>
            ) : frame.status === 'error' ? (
              <div className="zone-empty-frame zone-empty-frame-error">
                {frame.error}<br />
                Configure the camera&rsquo;s IP and ONVIF credentials in Camera Management, then test the connection.
              </div>
            ) : (
              <ZoneEditor
                imageUrl={frame.imageUrl}
                zones={currentDraft?.zones || []}
                selectedIndex={selectedZoneIndex ?? 0}
                resetKey={editorResetKey}
                setZones={(next, options = {}) => commitZones(selectedCameraId, next, {
                  ...options,
                  zoneId: currentZone?.zone_id,
                })}
              />
            )}
          </div>

          {/* ---- editing toolbar ---- */}
          <div className="zone-editor-toolbar">
            {currentZone ? (
              <>
                <button
                  className="btn btn-ghost"
                  disabled={!undoStack.current[historyKey(selectedCameraId, currentZone.zone_id)]?.length &&
                            !undoStack.current[selectedCameraId]?.length}
                  onClick={undo}
                >
                  Undo
                </button>
                <button
                  className="btn btn-ghost"
                  disabled={!redoStack.current[historyKey(selectedCameraId, currentZone.zone_id)]?.length &&
                            !redoStack.current[selectedCameraId]?.length}
                  onClick={redo}
                >
                  Redo
                </button>
                <span className="zone-editor-hint">
                  Draw: click to add points &bull; double-click edge to add a point &bull; drag vertex to reshape &bull; drag inside to move &bull; Scale +/- to resize &bull; double-click vertex to delete
                </span>
              </>
            ) : (
              <span className="zone-editor-hint">Select a zone to draw or edit its polygon.</span>
            )}
            <div className="zone-save-controls">
              {currentZone && (
                <>
                  <button
                    className={`btn ${zoneUnsaved(currentZone) ? 'btn-primary' : 'btn-ghost'}`}
                    disabled={!zoneUnsaved(currentZone) || (currentZone.points || 0).length < MIN_POINTS || saving[`${selectedCameraId}:${currentZone.zone_id}`]}
                    onClick={saveZone}
                  >
                    {saving[`${selectedCameraId}:${currentZone.zone_id}`] ? 'Saving&hellip;' : `Save ${currentZone.zone_id} polygon`}
                  </button>
                  <button className="btn btn-ghost" disabled={!zoneUnsaved(currentZone)} onClick={cancelZone}>Cancel</button>
                  <button
                    className="btn btn-ghost"
                    disabled={!currentZone.saved || deleting[`${selectedCameraId}:${currentZone.zone_id}`]}
                    onClick={deleteZone}
                  >
                    {deleting[`${selectedCameraId}:${currentZone.zone_id}`] ? 'Deleting\u2026' : 'Delete Zone'}
                  </button>
                  <span className="zone-save-state">
                    {currentZone.saved ? `saved v${currentZone.version}` : 'not saved'}
                  </span>
                </>
              )}
            </div>
          </div>

          {/* ---- zone list ---- */}
          <div className="zone-list-panel">
            <div className="zone-panel-header zone-dashboard-heading">
              <div className="zone-heading-copy">
                <span className="rd-heading-icon"><Layers3 size={19} /></span>
                <div>
                  <span className="rd-eyebrow">SELECTED CAMERA</span>
                  <h2>
                    Assigned zones · {selectedCameraId || '—'}
                    {cam.zones?.length
                      ? ` · ${cam.zones.map(zone => `${zone.zone_id} ${zone.name}`).join(', ')}`
                      : ' · No assigned zones'}
                  </h2>
                </div>
              </div>
              <span className="zone-count-chip">{cam.zones?.length || 0} ZONES</span>
            </div>
            <div className="zone-color-legend" aria-label="Seven zone color legend">
              {Object.keys(ZONE_NAMES).map((zoneId) => (
                <span className="zone-color-legend-item" key={zoneId}>
                  <span className="zone-color-dot" style={{ backgroundColor: ZONE_COLORS[zoneId] }} />
                  {zoneId} — {ZONE_NAMES[zoneId]}
                </span>
              ))}
            </div>
            {(cam?.zones || []).map((z, i) => {
              const sel = i === selectedZoneIndex
              return (
                <div
                  key={z.zone_id}
                  onClick={() => {
                    if (sel) return
                    if (currentZone) {
                      const saved = (cam.zones || []).find((item) => item.zone_id === currentZone.zone_id)
                      const savedPts = saved?.points?.length
                        ? toDisplay(saved.points, saved.frame_width || origW, saved.frame_height || origH, encW, encH)
                        : []
                      if (!pointsEqual(currentZone.points || [], savedPts) &&
                          !window.confirm(`Discard unsaved changes to ${currentZone.zone_id} ${currentZone.name}?`)) return
                    }
                    if (currentZone) {
                      undoStack.current[historyKey(selectedCameraId, currentZone.zone_id)] = []
                      redoStack.current[historyKey(selectedCameraId, currentZone.zone_id)] = []
                    }
                    setEditorResetKey((key) => key + 1)
                    setSelectedZoneIndex(i)
                  }}
                  className={`zone-config-card${sel ? ' zone-config-selected' : ''}${z.saved ? ' zone-config-saved' : ''}`}
                >
                  <div className="zone-config-card-heading">
                    <span className="font-mono text-xs bg-slate-200 rounded px-1.5">{z.zone_id}</span>
                    <input className="input flex-1 min-w-0" readOnly value={z.name} />
                  </div>
                  <div className="zone-config-meta">
                    {z.process} &middot;
                    {z.saved ? (
                      <span className="zone-saved-badge">{z.points.length} points &bull; saved v{z.version}</span>
                    ) : (
                      <span className="zone-unsaved-badge">not drawn</span>
                    )}
                  </div>
                </div>
              )
            })}
            {cam?.zones?.length === 0 && <div className="zone-empty">No zones assigned to this camera.</div>}
          </div>
        </div>
      </div>
    </div>
  )
}
