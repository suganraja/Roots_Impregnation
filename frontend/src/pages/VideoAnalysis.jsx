import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Archive, BarChart3, CheckCircle2, Clock3, Copy, Download,
  FileSpreadsheet, FileText, FolderOpen, Layers, Maximize2, Minimize2,
  Pause, Play, RefreshCw, Search, Square, Trash2, Upload, Video, X, AlertTriangle,
} from 'lucide-react'
import { api, fmtDur } from '../api.jsx'
import { PageHeader } from '../components/common.jsx'
import { Banner, StatusBadge } from '../components/ui.jsx'

const CAMERAS = [
  { id: 'CAM-01', title: 'CAM-01 – VIDEO UPLOAD', zones: 'Z1 (VIP Tank), Z2 (Drain Tank 1)' },
  { id: 'CAM-02', title: 'CAM-02 – VIDEO UPLOAD', zones: 'Z3 (Drain Tank 2)' },
  { id: 'CAM-03', title: 'CAM-03 – VIDEO UPLOAD', zones: 'Z4 (Cold Water Washing 1)' },
  { id: 'CAM-04', title: 'CAM-04 – VIDEO UPLOAD', zones: 'Z5 (Hot Water Washing 1)' },
  { id: 'CAM-05', title: 'CAM-05 – VIDEO UPLOAD', zones: 'Z6 (Cold Water 2), Z7 (Hot Water 2)' },
]

const CAMERA_ZONE_TEMPLATES = {
  'CAM-01': [
    { zone_id: 'Z1', name: 'VIP Tank', color: '#EF4444', seq: 1 },
    { zone_id: 'Z2', name: 'Drain Tank 1', color: '#F97316', seq: 2 },
  ],
  'CAM-02': [
    { zone_id: 'Z3', name: 'Drain Tank 2', color: '#EAB308', seq: 3 },
  ],
  'CAM-03': [
    { zone_id: 'Z4', name: 'Cold Water Washing 1', color: '#22C55E', seq: 4 },
  ],
  'CAM-04': [
    { zone_id: 'Z5', name: 'Hot Water Washing 1', color: '#3B82F6', seq: 5 },
  ],
  'CAM-05': [
    { zone_id: 'Z6', name: 'Cold Water Washing 2', color: '#A855F7', seq: 6 },
    { zone_id: 'Z7', name: 'Hot Water Washing 2', color: '#EC4899', seq: 7 },
  ],
}

const TABS = [
  { id: 'upload', label: 'Overview & Upload', icon: Upload },
  { id: 'playback', label: 'Playback', icon: Video },
  { id: 'identity', label: 'Identity & Batches', icon: Layers },
  { id: 'analytics', label: 'Timeline & Analytics', icon: BarChart3 },
  { id: 'reports', label: 'Reports', icon: FileSpreadsheet },
  { id: 'sessions', label: 'Sessions', icon: FolderOpen },
]

const MAX_VIDEO_BYTES = 2 * 1024 * 1024 * 1024 // 2 GB per camera
const CHUNK_BYTES = 8 * 1024 * 1024 // 8 MB streaming chunks

const TABLE_COLS = [
  'Batch ID', 'Basket ID', 'Camera', 'Current Zone',
  'Entry Time', 'Exit Time', 'Actual Time / Duration',
  'Duration Limit', 'Process Status', 'Tracking Status',
]

function fmtBytes(bytes) {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let i = 0
  let v = bytes
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++ }
  return `${v.toFixed(1)} ${units[i]}`
}

const BLANK_GIF = 'data:image/gif;base64,R0lGODlhAQABAAAAACw='

function VideoOverlayPlayer({ upload, zones, detections, playbackRate = 1, registerRef }) {
  const videoRef = useRef(null)
  const mjpegImgRef = useRef(null)
  const containerRef = useRef(null)
  const [playTime, setPlayTime] = useState(0)
  const [nativeDuration, setNativeDuration] = useState(0)
  const [useMjpeg, setUseMjpeg] = useState(false)
  const [mjpegError, setMjpegError] = useState(false)
  const [streamErrorDetail, setStreamErrorDetail] = useState('')
  const [frameFailed, setFrameFailed] = useState(false)
  const [posterFailed, setPosterFailed] = useState(false)
  const [loadingVideo, setLoadingVideo] = useState(true)
  const [isPlaying, setIsPlaying] = useState(false)
  const [isFullscreen, setIsFullscreen] = useState(false)
  const [mjpegSeekS, setMjpegSeekS] = useState(0)
  const [mjpegKey, setMjpegKey] = useState(0)
  const [localSpeed, setLocalSpeed] = useState(playbackRate)

  const effectiveSpeed = localSpeed || 1
  const videoSrc = upload.preview_url || upload.stream_url
  const durationS = useMjpeg
    ? Number(upload.duration_s || 0)
    : Number(nativeDuration || upload.duration_s || 0)
  const mjpegSrc = `/api/video-analysis-5cam/sessions/${upload.session_id}/uploads/${upload.camera_id}/mjpeg?start_s=${mjpegSeekS.toFixed(1)}&speed=${effectiveSpeed}&k=${mjpegKey}`
  const frameSrc = `/api/video-analysis-5cam/sessions/${upload.session_id}/uploads/${upload.camera_id}/frame?t=${playTime.toFixed(1)}&max_width=960`

  useEffect(() => {
    setLocalSpeed(playbackRate)
  }, [playbackRate])

  useEffect(() => {
    setUseMjpeg(false)
    setMjpegError(false)
    setStreamErrorDetail('')
    setFrameFailed(false)
    setPosterFailed(false)
    setLoadingVideo(true)
    setIsPlaying(false)
    setPlayTime(0)
    setNativeDuration(0)
    setMjpegSeekS(0)
    if (videoRef.current) {
      try { videoRef.current.load() } catch { /* ignore */ }
    }
  }, [videoSrc])

  useEffect(() => {
    if (videoRef.current) {
      videoRef.current.playbackRate = effectiveSpeed
    }
  }, [effectiveSpeed])

  useEffect(() => {
    if (!useMjpeg || !isPlaying) return undefined
    const timer = setInterval(() => {
      setPlayTime(t => (durationS > 0 ? Math.min(durationS, t + 0.5 * effectiveSpeed) : t + 0.5 * effectiveSpeed))
    }, 500)
    return () => clearInterval(timer)
  }, [useMjpeg, isPlaying, durationS, effectiveSpeed])

  const activeImgSrc = isPlaying
    ? mjpegSrc
    : (!frameFailed ? frameSrc : (upload.has_poster && !posterFailed ? upload.poster_url : mjpegSrc))

  async function probeStreamError() {
    try {
      const res = await fetch(frameSrc, { credentials: 'include' })
      if (!res.ok) {
        const body = await res.json().catch(() => ({}))
        const detail = typeof body?.detail === 'string' ? body.detail : res.statusText
        setStreamErrorDetail(`HTTP ${res.status}: ${detail}`)
      } else {
        setStreamErrorDetail('Frame endpoint returned 200 OK; check /mjpeg stream or codec.')
      }
    } catch (e) {
      setStreamErrorDetail(e?.message || 'Network error')
    }
  }

  // Manage MJPEG / poster img.src imperatively (matches StreamImg.jsx) so React StrictMode
  // cleanup (BLANK_GIF) never leaves the stream stuck blank, and open HTTP streams abort cleanly.
  useEffect(() => {
    if (!useMjpeg) return undefined
    const img = mjpegImgRef.current
    if (!img) return undefined
    if (img.getAttribute('src') !== activeImgSrc) {
      img.src = activeImgSrc
    }
    return () => {
      img.src = BLANK_GIF
    }
  }, [useMjpeg, activeImgSrc])

  useEffect(() => {
    const onFsChange = () => setIsFullscreen(document.fullscreenElement === containerRef.current)
    document.addEventListener('fullscreenchange', onFsChange)
    return () => document.removeEventListener('fullscreenchange', onFsChange)
  }, [])

  useEffect(() => {
    if (registerRef) registerRef(videoRef.current)
    return () => { if (registerRef) registerRef(null) }
  }, [registerRef])

  function handleTogglePlay() {
    if (useMjpeg) {
      if (isPlaying) {
        setIsPlaying(false)
      } else {
        setMjpegSeekS(playTime)
        setMjpegKey(k => k + 1)
        setIsPlaying(true)
      }
      return
    }
    const v = videoRef.current
    if (!v) return
    if (v.paused || v.ended) {
      v.play().catch(() => {})
    } else {
      v.pause()
    }
  }

  function handleSeek(nextTime) {
    const clamped = Math.max(0, durationS > 0 ? Math.min(durationS, nextTime) : nextTime)
    setPlayTime(clamped)
    if (useMjpeg) {
      setMjpegSeekS(clamped)
      setMjpegKey(k => k + 1)
      setIsPlaying(true)
      return
    }
    const v = videoRef.current
    if (v && Number.isFinite(clamped)) {
      v.currentTime = clamped
    }
  }

  function handleToggleFullscreen() {
    if (document.fullscreenElement === containerRef.current) {
      document.exitFullscreen?.().catch(() => {})
    } else {
      containerRef.current?.requestFullscreen?.().catch(() => {})
    }
  }

  const activeDets = useMemo(() => {
    if (!detections?.length) return []
    const t = playTime + Number(upload?.start_offset_s || 0)
    return detections.filter(d => Math.abs(d.video_time_s - t) <= 0.6)
  }, [detections, playTime, upload?.start_offset_s])

  const viewW = upload?.width || 640
  const viewH = upload?.height || 360
  const sliderMax = Math.max(1, Math.round(durationS))
  const sliderVal = Math.min(Math.round(playTime), sliderMax)

  return (
    <div ref={containerRef} className="group relative aspect-video w-full overflow-hidden rounded-lg bg-slate-950">
      {!useMjpeg ? (
        <video
          key={videoSrc}
          ref={videoRef}
          src={videoSrc}
          poster={upload.has_poster ? upload.poster_url : undefined}
          preload="metadata"
          playsInline
          onClick={handleTogglePlay}
          className="h-full w-full cursor-pointer object-contain"
          onLoadStart={() => setLoadingVideo(true)}
          onWaiting={() => setLoadingVideo(true)}
          onPlay={() => setIsPlaying(true)}
          onPause={() => setIsPlaying(false)}
          onEnded={() => setIsPlaying(false)}
          onTimeUpdate={e => setPlayTime(e.currentTarget.currentTime)}
          onLoadedMetadata={e => {
            const el = e.currentTarget
            if (!el.videoWidth || !el.videoHeight) {
              // Chromium decoded metadata with zero video track (unsupported CCTV codec -> black screen)
              setUseMjpeg(true)
              setLoadingVideo(false)
              setIsPlaying(false)
              return
            }
            setNativeDuration(el.duration || 0)
            setUseMjpeg(false)
            setLoadingVideo(false)
          }}
          onCanPlay={e => {
            const el = e.currentTarget
            if (!el.videoWidth || !el.videoHeight) {
              setUseMjpeg(true)
              setLoadingVideo(false)
              setIsPlaying(false)
              return
            }
            setUseMjpeg(false)
            setLoadingVideo(false)
          }}
          onError={() => {
            setUseMjpeg(true)
            setLoadingVideo(false)
            setIsPlaying(false)
          }}
        />
      ) : (
        <img
          ref={mjpegImgRef}
          alt={`${upload.camera_id} stream`}
          onClick={() => { setMjpegError(false); handleTogglePlay() }}
          onLoad={() => { setMjpegError(false); setStreamErrorDetail('') }}
          onError={() => {
            if (!isPlaying && !frameFailed) {
              setFrameFailed(true)
              return
            }
            if (!isPlaying && upload.has_poster && !posterFailed) {
              setPosterFailed(true)
              return
            }
            setMjpegError(true)
            probeStreamError()
          }}
          className="h-full w-full cursor-pointer object-contain bg-slate-950"
        />
      )}

      {mjpegError && useMjpeg && (
        <div className="absolute inset-x-2 top-2 flex items-center justify-between gap-2 rounded bg-red-900/90 px-2.5 py-1.5 text-[10px] font-medium text-white">
          <span className="truncate">
            Stream failed for {upload.camera_id}{streamErrorDetail ? ` (${streamErrorDetail})` : '.'}
          </span>
          <button
            type="button"
            onClick={() => {
              setMjpegError(false)
              setStreamErrorDetail('')
              setFrameFailed(false)
              setPosterFailed(false)
              setMjpegSeekS(playTime)
              setMjpegKey(k => k + 1)
              setIsPlaying(true)
            }}
            className="inline-flex shrink-0 items-center gap-1 rounded bg-white/20 px-2 py-0.5 text-[10px] font-semibold hover:bg-white/30"
          >
            <RefreshCw size={10} /> Retry
          </button>
        </div>
      )}

      {loadingVideo && !useMjpeg && (
        <div className="pointer-events-none absolute top-2 left-2 rounded bg-black/70 px-2 py-0.5 text-[10px] font-medium text-white">
          Loading video…
        </div>
      )}

      <svg
        viewBox={`0 0 ${viewW} ${viewH}`}
        preserveAspectRatio="xMidYMid meet"
        className="pointer-events-none absolute inset-0 h-full w-full"
      >
        {(zones || []).map(z => (
          <polygon
            key={z.zone_id}
            points={(z.points || []).map(p => `${p[0]},${p[1]}`).join(' ')}
            fill="none"
            stroke={z.color || '#22c55e'}
            strokeWidth={Math.max(2, viewW / 320)}
          />
        ))}
        {activeDets.map((d, idx) => {
          const [x1, y1, x2, y2] = d.bbox
          const isLoaded = d.class_name === 'loaded_basket'
          return (
            <g key={`${d.tracker_id}-${idx}`}>
              <rect
                x={x1} y={y1} width={Math.max(2, x2 - x1)} height={Math.max(2, y2 - y1)}
                fill="none" stroke={isLoaded ? '#00DC00' : '#f59e0b'}
                strokeWidth={Math.max(2, viewW / 240)}
              />
              <text
                x={x1} y={Math.max(14, y1 - 4)}
                fill="#fff" stroke="#000" strokeWidth="2" paintOrder="stroke"
                fontSize={Math.max(11, Math.round(viewW / 48))}
              >
                {d.basket_id || `T${d.tracker_id}`} · {isLoaded ? 'LOADED' : 'EMPTY'} {Math.round(d.confidence * 100)}%
              </text>
            </g>
          )
        })}
      </svg>

      {/* Identical custom player control bar for ALL five cameras (MP4 & MJPEG) */}
      <div className="absolute inset-x-0 bottom-0 flex items-center gap-2 bg-gradient-to-t from-black/90 via-black/75 to-transparent px-2.5 py-2 text-white">
        <button
          type="button"
          onClick={handleTogglePlay}
          title={isPlaying ? 'Pause' : 'Play'}
          className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded bg-[#FC5C02] text-white transition hover:bg-orange-600"
        >
          {isPlaying ? <Pause size={12} /> : <Play size={12} />}
        </button>

        <input
          type="range"
          min={0}
          max={sliderMax}
          step={1}
          value={sliderVal}
          onChange={e => handleSeek(Number(e.target.value))}
          className="h-1.5 flex-1 cursor-pointer accent-[#FC5C02]"
        />

        <span className="shrink-0 font-mono text-[10px] text-slate-100 tabular-nums">
          {fmtDur(playTime)} / {durationS > 0 ? fmtDur(durationS) : '00:00:00'}
        </span>

        <select
          value={effectiveSpeed}
          onChange={e => {
            const next = Number(e.target.value)
            setLocalSpeed(next)
            if (useMjpeg && isPlaying) {
              setMjpegSeekS(playTime)
              setMjpegKey(k => k + 1)
            }
          }}
          title="Playback speed"
          className="h-6 shrink-0 rounded bg-white/15 px-1 text-[10px] font-mono text-white outline-none hover:bg-white/25"
        >
          {[0.5, 1, 2, 4].map(r => (
            <option key={r} value={r} className="bg-slate-900 text-white">{r}x</option>
          ))}
        </select>

        <button
          type="button"
          onClick={handleToggleFullscreen}
          title={isFullscreen ? 'Exit fullscreen' : 'Fullscreen'}
          className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded bg-white/15 text-white transition hover:bg-white/25"
        >
          {isFullscreen ? <Minimize2 size={12} /> : <Maximize2 size={12} />}
        </button>
      </div>
    </div>
  )
}

function ZoneDrawModal({ cameraId, upload, initialZones, onSave, onClose }) {
  const templates = CAMERA_ZONE_TEMPLATES[cameraId] || []
  const [selectedZoneId, setSelectedZoneId] = useState(templates[0]?.zone_id || '')
  const [drafts, setDrafts] = useState(() => {
    const map = {}
    for (const t of templates) {
      const found = (initialZones || []).find(z => z.zone_id === t.zone_id)
      map[t.zone_id] = found?.points ? found.points.map(p => [...p]) : []
    }
    return map
  })
  const [saving, setSaving] = useState(false)
  const svgRef = useRef(null)
  const viewW = upload?.width || 640
  const viewH = upload?.height || 360

  function handleCanvasClick(e) {
    if (!selectedZoneId || !svgRef.current) return
    const rect = svgRef.current.getBoundingClientRect()
    const scale = Math.min(rect.width / viewW, rect.height / viewH)
    const offsetX = (rect.width - viewW * scale) / 2
    const offsetY = (rect.height - viewH * scale) / 2
    const x = (e.clientX - rect.left - offsetX) / scale
    const y = (e.clientY - rect.top - offsetY) / scale
    if (x < 0 || y < 0 || x > viewW || y > viewH) return
    setDrafts(prev => ({
      ...prev,
      [selectedZoneId]: [...(prev[selectedZoneId] || []), [Math.round(x), Math.round(y)]],
    }))
  }

  function handleUndo() {
    if (!selectedZoneId) return
    setDrafts(prev => ({ ...prev, [selectedZoneId]: (prev[selectedZoneId] || []).slice(0, -1) }))
  }

  function handleClearZone() {
    if (!selectedZoneId) return
    setDrafts(prev => ({ ...prev, [selectedZoneId]: [] }))
  }

  async function handleSave() {
    setSaving(true)
    try {
      const zones = templates
        .filter(t => (drafts[t.zone_id] || []).length >= 3)
        .map(t => ({
          zone_id: t.zone_id,
          name: t.name,
          process: t.name,
          seq: t.seq,
          color: t.color,
          points: drafts[t.zone_id],
          frame_width: viewW,
          frame_height: viewH,
        }))
      await onSave(cameraId, { frame_width: viewW, frame_height: viewH, zones })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
      <div className="w-full max-w-4xl rounded-xl bg-white p-5 shadow-2xl space-y-4 max-h-[95vh] overflow-auto">
        <div className="flex items-center justify-between border-b border-slate-200 pb-3">
          <div>
            <h3 className="text-base font-bold text-slate-900">Draw Zones — {cameraId}</h3>
            <p className="text-xs text-slate-500">Pause the video on a clear frame, select a zone, and click to place polygon points.</p>
          </div>
          <button type="button" onClick={onClose} className="rounded p-1 hover:bg-slate-100"><X size={18} /></button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {templates.map(t => (
            <button
              key={t.zone_id}
              type="button"
              onClick={() => setSelectedZoneId(t.zone_id)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold ${
                selectedZoneId === t.zone_id ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-300 bg-white text-slate-700'
              }`}
            >
              <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ backgroundColor: t.color }} />
              {t.zone_id} – {t.name} ({(drafts[t.zone_id] || []).length} pts)
            </button>
          ))}
          <button type="button" onClick={handleUndo} className="ml-auto rounded border border-slate-300 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50">
            Undo Point
          </button>
          <button type="button" onClick={handleClearZone} className="rounded border border-red-200 px-2.5 py-1.5 text-xs font-medium text-red-700 hover:bg-red-50">
            Clear {selectedZoneId}
          </button>
        </div>

        <div className="relative aspect-video w-full overflow-hidden rounded-lg bg-slate-950">
          <video
            src={upload.preview_url || upload.stream_url}
            poster={upload.has_poster ? upload.poster_url : undefined}
            controls
            preload="metadata"
            className="h-full w-full object-contain"
          />
          <svg
            ref={svgRef}
            viewBox={`0 0 ${viewW} ${viewH}`}
            preserveAspectRatio="xMidYMid meet"
            onClick={handleCanvasClick}
            className="absolute inset-0 h-full w-full cursor-crosshair"
            style={{ pointerEvents: 'all', bottom: '42px', height: 'calc(100% - 42px)' }}
          >
            {templates.map(t => {
              const pts = drafts[t.zone_id] || []
              if (!pts.length) return null
              return (
                <g key={t.zone_id}>
                  <polygon
                    points={pts.map(p => `${p[0]},${p[1]}`).join(' ')}
                    fill={`${t.color}33`}
                    stroke={t.color}
                    strokeWidth={Math.max(2, viewW / 280)}
                  />
                  {pts.map((p, idx) => (
                    <circle key={idx} cx={p[0]} cy={p[1]} r={Math.max(5, viewW / 140)} fill={t.color} stroke="#fff" strokeWidth={2} />
                  ))}
                  {pts.length >= 1 && (
                    <text x={pts[0][0] + 8} y={pts[0][1] - 6} fill="#fff" stroke="#000" strokeWidth="2" paintOrder="stroke" fontSize={Math.max(14, Math.round(viewW / 44))}>
                      {t.zone_id}
                    </text>
                  )}
                </g>
              )
            })}
          </svg>
        </div>

        <div className="flex items-center justify-between pt-2">
          <span className="text-xs text-slate-500">Resolution: {viewW}×{viewH} · Saved independently inside this analysis session.</span>
          <div className="flex gap-2">
            <button type="button" onClick={onClose} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700">
              Cancel
            </button>
            <button type="button" disabled={saving} onClick={handleSave}
              className="rounded-lg bg-[#FC5C02] px-4 py-1.5 text-xs font-semibold text-white hover:bg-orange-600 disabled:opacity-50">
              {saving ? 'Saving…' : 'Save Zones'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

function CameraUploadPanel({
  cam, upload, zones, hasSavedZones, detections, offsetValue, onOffsetChange,
  onUpload, onRemove, onCancelUpload, onOpenZoneDrawer, onGeneratePreview, generatingPreview, disabled, uploading, stats,
}) {
  const inputRef = useRef(null)
  const [dragging, setDragging] = useState(false)

  const badgeLabel = uploading
    ? 'UPLOADING'
    : generatingPreview
      ? 'CONVERTING'
      : upload?.status === 'PROCESSING'
        ? 'PROCESSING'
        : upload?.status === 'COMPLETED'
          ? 'COMPLETED'
          : upload?.status === 'FAILED'
            ? 'FAILED'
            : upload?.has_preview_proxy
              ? 'PREVIEW READY'
              : (upload?.status || 'EMPTY')

  const isProcessingCard = upload?.status === 'PROCESSING'

  return (
    <article
      className={`rounded-xl border bg-white p-4 shadow-sm transition ${
        dragging
          ? 'border-orange-500 ring-2 ring-orange-200'
          : isProcessingCard
            ? 'border-[#FC5C02] ring-2 ring-orange-200'
            : 'border-slate-200'
      }`}
      onDragOver={e => { e.preventDefault(); if (!disabled) setDragging(true) }}
      onDragLeave={() => setDragging(false)}
      onDrop={e => {
        e.preventDefault()
        setDragging(false)
        if (disabled) return
        const f = e.dataTransfer.files?.[0]
        if (f) onUpload(cam.id, f)
      }}
    >
      <div className="mb-3 flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-bold text-slate-900">{cam.title}</h3>
          <p className="text-xs text-slate-500">{cam.zones}</p>
        </div>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
          badgeLabel === 'COMPLETED' || badgeLabel === 'PREVIEW READY' ? 'bg-emerald-100 text-emerald-800'
            : badgeLabel === 'PROCESSING' || badgeLabel === 'CONVERTING' ? 'bg-amber-100 text-amber-800'
              : badgeLabel === 'FAILED' ? 'bg-red-100 text-red-800'
                : badgeLabel === 'UPLOADING' ? 'bg-orange-100 text-orange-800'
                  : upload ? 'bg-blue-100 text-blue-800'
                    : 'bg-slate-100 text-slate-500'
        }`}>
          {badgeLabel}
        </span>
      </div>

      {uploading && stats && (
        <div className="mb-3 space-y-1.5 rounded-lg border border-orange-200 bg-orange-50 p-2.5 text-xs">
          <div className="flex items-center justify-between text-orange-900">
            <span className="font-semibold">Uploading… {stats.pct}%</span>
            <button
              type="button"
              onClick={() => onCancelUpload(cam.id)}
              className="inline-flex items-center gap-1 rounded border border-orange-300 bg-white px-2 py-0.5 text-[11px] font-medium text-red-700 hover:bg-red-50"
            >
              <X size={11} /> Cancel
            </button>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-orange-100">
            <div className="h-full bg-[#FC5C02] transition-all" style={{ width: `${stats.pct}%` }} />
          </div>
          <div className="flex justify-between text-[11px] text-orange-800">
            <span>{stats.speedMBs} MB/s</span>
            <span>ETA: {stats.etaS}s</span>
          </div>
        </div>
      )}

      {upload ? (
        <div className="space-y-2.5">
          <VideoOverlayPlayer
            upload={upload}
            zones={zones}
            detections={detections}
            onGeneratePreview={onGeneratePreview}
            generatingPreview={generatingPreview}
          />

          <div className="grid grid-cols-2 gap-1.5 rounded-lg bg-slate-50 p-2 text-[11px] text-slate-600">
            <div className="col-span-2 truncate font-medium text-slate-800" title={upload.filename}>
              {upload.filename}
            </div>
            <span>Duration: <strong>{fmtDur(upload.duration_s)}</strong></span>
            <span>Res: <strong>{upload.width}×{upload.height}</strong></span>
            <span>Size: <strong>{fmtBytes(upload.size_bytes)}</strong></span>
            <span>FPS: <strong>{upload.fps || '—'}</strong></span>
            <span>
              Frames:{' '}
              <strong>
                {upload.frames_processed > 0
                  ? `${upload.frames_processed} / ${upload.total_frames || '?'}`
                  : (upload.total_frames > 0 ? `0 / ${upload.total_frames}` : 'Pending')}
              </strong>
            </span>
            <span>Codec: <strong>{upload.codec || (upload.has_preview_proxy ? 'H.264 proxy' : 'MP4')}</strong></span>
            <span>Zones: <strong className={hasSavedZones ? 'text-emerald-700' : 'text-amber-600'}>{hasSavedZones ? `${zones.length} saved` : 'Default'}</strong></span>
            <span>Baskets: <strong>{upload.frames_processed > 0 ? (upload.baskets_detected || 0) : '—'}</strong></span>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex items-center gap-1.5 text-[11px] text-slate-600">
              Start offset (s)
              <input
                type="number"
                step="0.5"
                value={offsetValue}
                disabled={disabled}
                onChange={e => onOffsetChange(cam.id, e.target.value)}
                className="w-20 rounded border border-slate-300 px-1.5 py-0.5 text-xs"
              />
            </label>
            <div className="flex flex-wrap gap-1.5">
              <button
                type="button"
                disabled={disabled || uploading}
                onClick={() => onOpenZoneDrawer(cam.id)}
                className="inline-flex items-center gap-1 rounded border border-orange-300 bg-orange-50 px-2 py-1 text-[11px] font-semibold text-orange-800 hover:bg-orange-100 disabled:opacity-50"
              >
                <Layers size={12} /> Draw Zones
              </button>
              <button
                type="button"
                disabled={disabled || uploading}
                onClick={() => inputRef.current?.click()}
                className="inline-flex items-center gap-1 rounded border border-slate-300 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                <RefreshCw size={12} /> Replace
              </button>
              <button
                type="button"
                disabled={disabled || uploading}
                onClick={() => onRemove(cam.id)}
                className="inline-flex items-center gap-1 rounded border border-red-200 px-2 py-1 text-[11px] font-medium text-red-700 hover:bg-red-50 disabled:opacity-50"
              >
                <Trash2 size={12} /> Remove
              </button>
            </div>
          </div>
        </div>
      ) : (
        <button
          type="button"
          disabled={disabled || uploading}
          onClick={() => inputRef.current?.click()}
          className="flex aspect-video w-full flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed border-slate-300 bg-slate-50 text-slate-500 transition hover:border-orange-400 hover:bg-orange-50/40 disabled:opacity-50"
        >
          <Upload size={22} />
          <span className="text-xs font-semibold">
            {uploading ? 'Uploading…' : 'Drop video or click to upload'}
          </span>
          <span className="text-[11px] text-slate-400">MP4, AVI, MOV, MKV · Max 2 GB</span>
        </button>
      )}

      <input
        ref={inputRef}
        type="file"
        accept=".mp4,.avi,.mov,.mkv,video/*"
        className="hidden"
        onChange={e => {
          const f = e.target.files?.[0]
          if (f) onUpload(cam.id, f)
          e.target.value = ''
        }}
      />
    </article>
  )
}

export default function VideoAnalysis() {
  const [activeTab, setActiveTab] = useState('upload')
  const [session, setSession] = useState(null)
  const [results, setResults] = useState(null)
  const [analytics, setAnalytics] = useState(null)
  const [reportHistory, setReportHistory] = useState([])
  const [zonesByCam, setZonesByCam] = useState({})
  const [sessionZones, setSessionZones] = useState({})
  const [zoneDrawerCam, setZoneDrawerCam] = useState(null)
  const [generatingPreviewCam, setGeneratingPreviewCam] = useState('')
  const [monitorMode, setMonitorMode] = useState('grid') // 'grid' | 'focus'
  const [focusCamId, setFocusCamId] = useState('CAM-01')
  const [offsets, setOffsets] = useState({})
  const [uploadingCam, setUploadingCam] = useState('')
  const [sessionsList, setSessionsList] = useState([])
  const [sessionSearch, setSessionSearch] = useState('')
  const [sessionStatusFilter, setSessionStatusFilter] = useState('')
  const [includeArchived, setIncludeArchived] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [uploadStats, setUploadStats] = useState({})
  const uploadAbortRef = useRef({})
  const uploadIdRef = useRef({})
  const playbackRefs = useRef({})
  const [playbackRate, setPlaybackRate] = useState(1)
  const [config, setConfig] = useState({
    frame_stride: 3, conf_threshold: 0.35, iou_threshold: 0.5, start_time_s: 0, end_time_s: '',
  })
  const [banner, setBanner] = useState(null)
  const [busy, setBusy] = useState(false)

  const syncConfigFromSession = useCallback((s) => {
    if (!s) return
    setConfig({
      frame_stride: s.frame_stride ?? 3,
      conf_threshold: s.conf_threshold ?? 0.35,
      iou_threshold: s.iou_threshold ?? 0.5,
      start_time_s: s.start_time_s ?? 0,
      end_time_s: s.end_time_s ?? '',
    })
    const initOffsets = {}
    Object.values(s.uploads || {}).forEach(u => {
      initOffsets[u.camera_id] = String(u.start_offset_s ?? 0)
    })
    setOffsets(initOffsets)
    setSessionZones((s.summary && s.summary.session_zones) || {})
  }, [])

  async function handleGeneratePreview(cameraId) {
    if (!session?.id) return
    setGeneratingPreviewCam(cameraId)
    setBanner(null)
    try {
      const payload = await api(`/api/video-analysis-5cam/sessions/${session.id}/uploads/${cameraId}/generate-preview`, {
        method: 'POST',
      })
      const updated = await api(`/api/video-analysis-5cam/sessions/${session.id}`)
      setSession(updated)
      if (payload?.proxy_error) {
        setBanner({ kind: 'error', text: `${cameraId}: ${payload.proxy_error}` })
      } else {
        setBanner({ kind: 'success', text: `${cameraId}: Browser-compatible H.264 preview ready (codec: ${payload?.codec || 'h264'}).` })
      }
    } catch (err) {
      setBanner({ kind: 'error', text: `${cameraId} preview generation failed: ${err.message}` })
    } finally {
      setGeneratingPreviewCam('')
    }
  }

  async function handleSaveZones(cameraId, payload) {
    if (!session?.id) return
    try {
      const res = await api(`/api/video-analysis-5cam/sessions/${session.id}/zones/${cameraId}`, {
        method: 'PUT',
        json: payload,
      })
      setSessionZones(prev => ({ ...prev, [cameraId]: res.config }))
      setZoneDrawerCam(null)
      setBanner({ kind: 'success', text: `${cameraId}: Saved ${payload.zones.length} zone polygon(s) (v${res.config.version}) in session ${session.id}.` })
    } catch (err) {
      setBanner({ kind: 'error', text: `${cameraId} zone save failed: ${err.message}` })
    }
  }

  const loadSessionArtifacts = useCallback(async (sid) => {
    try {
      const [res, an, rep] = await Promise.all([
        api(`/api/video-analysis-5cam/sessions/${sid}/results`),
        api(`/api/video-analysis-5cam/sessions/${sid}/analytics`),
        api(`/api/video-analysis-5cam/sessions/${sid}/reports`),
      ])
      setResults(res)
      setAnalytics(an)
      setReportHistory(rep?.items || [])
    } catch {
      // ignore transient error
    }
  }, [])

  const ensureSession = useCallback(async () => {
    if (session?.id && session.status !== 'COMPLETED' && session.status !== 'CANCELLED') {
      return session.id
    }
    const created = await api('/api/video-analysis-5cam/sessions', {
      method: 'POST',
      json: {
        name: `5-Camera Analysis ${new Date().toLocaleString()}`,
        frame_stride: Number(config.frame_stride) || 3,
        conf_threshold: Number(config.conf_threshold) || 0.35,
        iou_threshold: Number(config.iou_threshold) || 0.5,
        start_time_s: Number(config.start_time_s) || 0,
        end_time_s: config.end_time_s === '' ? null : Number(config.end_time_s),
      },
    })
    setSession(created)
    setResults(null)
    setAnalytics(null)
    setReportHistory([])
    return created.id
  }, [session, config])

  const loadSessions = useCallback(async () => {
    try {
      const params = new URLSearchParams({ limit: '50' })
      if (sessionSearch.trim()) params.set('q', sessionSearch.trim())
      if (sessionStatusFilter) params.set('status', sessionStatusFilter)
      if (includeArchived) params.set('include_archived', 'true')
      const data = await api(`/api/video-analysis-5cam/sessions?${params.toString()}`)
      const items = data?.items || []
      setSessionsList(items)
      return items
    } catch {
      return []
    }
  }, [sessionSearch, sessionStatusFilter, includeArchived])

  useEffect(() => {
    api('/api/video-analysis-5cam/zones')
      .then(data => setZonesByCam(data?.cameras || {}))
      .catch(() => {})
    loadSessions().then(items => {
      const latest = items?.[0]
      if (latest && !session) {
        setSession(latest)
        syncConfigFromSession(latest)
        if (latest.status === 'COMPLETED' || latest.status === 'CANCELLED') {
          loadSessionArtifacts(latest.id)
        }
      }
    })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    loadSessions()
  }, [loadSessions])

  // Poll running/paused session progress & live identity/event artifacts
  useEffect(() => {
    if (!session?.id || !['RUNNING', 'PAUSED'].includes(session.status)) return undefined
    let lastEventCount = -1
    let inFlight = false
    let cancelled = false
    const timer = setInterval(async () => {
      if (inFlight) return
      inFlight = true
      try {
        const updated = await api(`/api/video-analysis-5cam/sessions/${session.id}`)
        if (cancelled) return
        setSession(updated)
        const evCount = Number(updated?.summary?.total_events ?? 0)
        if (
          updated.status === 'COMPLETED' ||
          updated.status === 'CANCELLED' ||
          evCount !== lastEventCount
        ) {
          lastEventCount = evCount
          loadSessionArtifacts(session.id)
        }
      } catch {
        // ignore transient poll error
      } finally {
        inFlight = false
      }
    }, 1500)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [session?.id, session?.status, loadSessionArtifacts])

  async function handleCancelUpload(cameraId) {
    const ctrl = uploadAbortRef.current[cameraId]
    if (ctrl) ctrl.abort()
    const uid = uploadIdRef.current[cameraId]
    if (session?.id && uid) {
      api(`/api/video-analysis-5cam/sessions/${session.id}/uploads/${cameraId}/chunk?upload_id=${encodeURIComponent(uid)}`, {
        method: 'DELETE',
      }).catch(() => {})
    }
  }

  async function handleUpload(cameraId, file) {
    setBanner(null)
    if (file.size > MAX_VIDEO_BYTES) {
      setBanner({ kind: 'error', text: `${cameraId}: File exceeds the maximum allowed size of 2 GB (${fmtBytes(file.size)}).` })
      return
    }
    setUploadingCam(cameraId)
    const uploadId = `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
    uploadIdRef.current[cameraId] = uploadId
    const controller = new AbortController()
    uploadAbortRef.current[cameraId] = controller
    const startedAt = Date.now()
    try {
      const sid = await ensureSession()
      let offset = 0
      while (offset < file.size) {
        if (controller.signal.aborted) throw new Error('Upload cancelled')
        const end = Math.min(file.size, offset + CHUNK_BYTES)
        const fd = new FormData()
        fd.append('file', file.slice(offset, end), file.name)
        const res = await fetch(
          `/api/video-analysis-5cam/sessions/${sid}/uploads/${cameraId}/chunk?upload_id=${encodeURIComponent(uploadId)}&offset=${offset}&total_size=${file.size}`,
          { method: 'POST', body: fd, credentials: 'include', signal: controller.signal },
        )
        if (!res.ok) {
          const err = await res.json().catch(() => ({}))
          throw new Error(err.detail || `Chunk upload failed (${res.status})`)
        }
        offset = end
        const elapsedS = Math.max(0.1, (Date.now() - startedAt) / 1000)
        const speedMBs = offset / (1024 * 1024) / elapsedS
        const remainingS = speedMBs > 0 ? ((file.size - offset) / (1024 * 1024)) / speedMBs : 0
        setUploadStats(prev => ({
          ...prev,
          [cameraId]: {
            pct: Math.round((offset / file.size) * 100),
            speedMBs: speedMBs.toFixed(1),
            etaS: Math.ceil(remainingS),
          },
        }))
      }
      const completed = await api(`/api/video-analysis-5cam/sessions/${sid}/uploads/${cameraId}/complete`, {
        method: 'POST',
        json: { upload_id: uploadId, filename: file.name, total_size: file.size },
      })
      const updated = await api(`/api/video-analysis-5cam/sessions/${sid}`)
      setSession(updated)
      setOffsets(prev => ({ ...prev, [cameraId]: String(updated.uploads?.[cameraId]?.start_offset_s ?? 0) }))
      setBanner({
        kind: completed?.duplicate_warning ? 'warning' : 'success',
        text: completed?.duplicate_warning
          ? `${cameraId} uploaded. Warning: ${completed.duplicate_warning}`
          : `${cameraId} video uploaded and validated successfully.`,
      })
      loadSessions()
    } catch (err) {
      const hint = err.status === 405
        ? ' (Backend route not loaded — restart the Uvicorn server on port 8000 to register /api/video-analysis-5cam/*)'
        : ''
      setBanner({ kind: 'error', text: `${cameraId}: ${err.message}${hint}` })
    } finally {
      delete uploadAbortRef.current[cameraId]
      delete uploadIdRef.current[cameraId]
      setUploadStats(prev => { const n = { ...prev }; delete n[cameraId]; return n })
      setUploadingCam('')
    }
  }

  async function handleRemove(cameraId) {
    if (!session?.id) return
    try {
      await api(`/api/video-analysis-5cam/sessions/${session.id}/uploads/${cameraId}`, { method: 'DELETE' })
      const updated = await api(`/api/video-analysis-5cam/sessions/${session.id}`)
      setSession(updated)
    } catch (err) {
      setBanner({ kind: 'error', text: err.message })
    }
  }

  async function handleOffsetChange(cameraId, value) {
    setOffsets(prev => ({ ...prev, [cameraId]: value }))
    const num = Number(value)
    if (!session?.id || !Number.isFinite(num)) return
    try {
      await api(`/api/video-analysis-5cam/sessions/${session.id}/uploads/${cameraId}/offset`, {
        method: 'PUT',
        json: { start_offset_s: num },
      })
    } catch {
      // keep local value for editing
    }
  }

  async function handleNewSession() {
    setSession(null)
    setResults(null)
    setAnalytics(null)
    setReportHistory([])
    setOffsets({})
    setBanner(null)
  }

  async function handleStart() {
    if (!session?.id) return
    setBusy(true)
    setBanner(null)
    try {
      await api(`/api/video-analysis-5cam/sessions/${session.id}`, {
        method: 'PUT',
        json: {
          frame_stride: Number(config.frame_stride) || 3,
          conf_threshold: Number(config.conf_threshold) || 0.35,
          iou_threshold: Number(config.iou_threshold) || 0.5,
          start_time_s: Number(config.start_time_s) || 0,
          end_time_s: config.end_time_s === '' ? null : Number(config.end_time_s),
        },
      })
      await api(`/api/video-analysis-5cam/sessions/${session.id}/start`, { method: 'POST' })
      const updated = await api(`/api/video-analysis-5cam/sessions/${session.id}`)
      setSession(updated)
    } catch (err) {
      setBanner({ kind: 'error', text: err.message })
    } finally {
      setBusy(false)
    }
  }

  async function handleControl(action) {
    if (!session?.id) return
    try {
      await api(`/api/video-analysis-5cam/sessions/${session.id}/${action}`, { method: 'POST' })
      const updated = await api(`/api/video-analysis-5cam/sessions/${session.id}`)
      setSession(updated)
    } catch (err) {
      setBanner({ kind: 'error', text: err.message })
    }
  }

  async function handleLoadSession(s) {
    setSession(s)
    syncConfigFromSession(s)
    setResults(null)
    setAnalytics(null)
    setReportHistory([])
    if (s.status === 'COMPLETED' || s.status === 'CANCELLED') {
      await loadSessionArtifacts(s.id)
    }
    setActiveTab('upload')
  }

  async function handleDuplicateSession(sid) {
    try {
      const clone = await api(`/api/video-analysis-5cam/sessions/${sid}/duplicate`, { method: 'POST' })
      setBanner({ kind: 'success', text: `Duplicated session configuration into ${clone.id}.` })
      loadSessions()
    } catch (err) {
      setBanner({ kind: 'error', text: err.message })
    }
  }

  async function handleArchiveSession(s) {
    try {
      await api(`/api/video-analysis-5cam/sessions/${s.id}/archive`, {
        method: 'POST',
        json: { archived: !s.archived },
      })
      setBanner({ kind: 'success', text: `Session ${s.id} ${s.archived ? 'restored' : 'archived'}.` })
      loadSessions()
    } catch (err) {
      setBanner({ kind: 'error', text: err.message })
    }
  }

  async function confirmDeleteSession() {
    if (!deleteTarget) return
    try {
      await api(`/api/video-analysis-5cam/sessions/${deleteTarget.id}?confirm=true`, { method: 'DELETE' })
      if (session?.id === deleteTarget.id) handleNewSession()
      setBanner({ kind: 'success', text: `Deleted session ${deleteTarget.id}.` })
      setDeleteTarget(null)
      loadSessions()
    } catch (err) {
      setBanner({ kind: 'error', text: err.message })
      setDeleteTarget(null)
    }
  }

  function stepAllVideos(deltaS) {
    Object.values(playbackRefs.current).forEach(v => {
      if (v && Number.isFinite(v.currentTime)) {
        v.currentTime = Math.max(0, Math.min(v.duration || 1e9, v.currentTime + deltaS))
      }
    })
  }

  function togglePlayAll(play) {
    Object.values(playbackRefs.current).forEach(v => {
      if (!v) return
      if (play) v.play().catch(() => {})
      else v.pause()
    })
  }

  const uploads = session?.uploads || {}
  const uploadCount = Object.keys(uploads).length
  const isRunning = session?.status === 'RUNNING'
  const isPaused = session?.status === 'PAUSED'
  const summary = session?.summary || {}
  const camProgress = summary.camera_progress || {}
  const detsByCam = useMemo(() => {
    const map = {}
    for (const d of results?.detections || []) {
      if (!map[d.camera_id]) map[d.camera_id] = []
      map[d.camera_id].push(d)
    }
    return map
  }, [results])

  return (
    <div className="space-y-5 pb-10">
      <PageHeader
        eyebrow="OFFLINE 5-CAMERA ANALYSIS"
        title="5-Camera Recorded Video Analysis"
        subtitle="Upload 1 to 5 recorded CCTV videos using the exact Live Camera YOLO, ByteTrack, zone polygon, LIFO, and Global Basket ID rules in an isolated session namespace."
        icon={Video}
      />

      {banner && <Banner kind={banner.kind === 'error' ? 'error' : 'info'}>{banner.text}</Banner>}

      {/* Tab Navigation */}
      <nav className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
        {TABS.map(tab => {
          const Icon = tab.icon
          const active = activeTab === tab.id
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                active ? 'bg-[#FC5C02] text-white' : 'bg-white text-slate-600 hover:bg-slate-100 border border-slate-200'
              }`}
            >
              <Icon size={14} /> {tab.label}
            </button>
          )
        })}
      </nav>

      {/* TAB 1: Overview & Upload */}
      {activeTab === 'upload' && (
        <div className="space-y-5">
          <section className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
            <div className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-500">
              Sequential Analysis Pipeline (Persistent Global Basket ID)
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {CAMERAS.map((c, idx) => {
                const u = uploads[c.id]
                const st = u?.status || 'EMPTY'
                const cls = st === 'COMPLETED' ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
                  : st === 'PROCESSING' ? 'border-orange-400 bg-orange-50 text-orange-900 ring-2 ring-orange-200'
                    : st === 'FAILED' ? 'border-red-300 bg-red-50 text-red-800'
                      : st === 'READY' ? 'border-blue-200 bg-blue-50 text-blue-800'
                        : 'border-slate-200 bg-slate-50 text-slate-400'
                return (
                  <div key={c.id} className="flex items-center gap-2">
                    <span className={`rounded-lg border px-2.5 py-1 text-xs font-semibold ${cls}`}>
                      {c.id} · {st}
                    </span>
                    {idx < CAMERAS.length - 1 && <span className="text-slate-300 font-bold">→</span>}
                  </div>
                )
              })}
            </div>
          </section>

          <section className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setMonitorMode('grid')}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${
                  monitorMode === 'grid' ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-300 bg-white text-slate-700'
                }`}
              >
                Five-Camera Grid (3 + 2)
              </button>
              <button
                type="button"
                onClick={() => setMonitorMode('focus')}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${
                  monitorMode === 'focus' ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-300 bg-white text-slate-700'
                }`}
              >
                Single Camera Focus
              </button>
            </div>
            {monitorMode === 'focus' && (
              <div className="flex flex-wrap gap-1">
                {CAMERAS.map(c => (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => setFocusCamId(c.id)}
                    className={`rounded border px-2.5 py-1 text-xs font-semibold ${
                      focusCamId === c.id ? 'border-[#FC5C02] bg-[#FC5C02] text-white' : 'border-slate-300 bg-white text-slate-700'
                    }`}
                  >
                    {c.id}
                  </button>
                ))}
              </div>
            )}
          </section>

          <section className={monitorMode === 'grid' ? 'grid gap-4 grid-cols-1 md:grid-cols-2 lg:grid-cols-3' : 'grid gap-4 grid-cols-1'}>
            {(monitorMode === 'focus' ? CAMERAS.filter(c => c.id === focusCamId) : CAMERAS).map(cam => {
              const savedEntry = sessionZones[cam.id]
              const effectiveZones = savedEntry?.zones?.length ? savedEntry.zones : (zonesByCam[cam.id] || [])
              return (
                <CameraUploadPanel
                  key={cam.id}
                  cam={cam}
                  upload={uploads[cam.id]}
                  zones={effectiveZones}
                  hasSavedZones={Boolean(savedEntry?.zones?.length)}
                  detections={detsByCam[cam.id] || []}
                  offsetValue={offsets[cam.id] ?? '0'}
                  onOffsetChange={handleOffsetChange}
                  onUpload={handleUpload}
                  onRemove={handleRemove}
                  onCancelUpload={handleCancelUpload}
                  onOpenZoneDrawer={setZoneDrawerCam}
                  onGeneratePreview={handleGeneratePreview}
                  generatingPreview={generatingPreviewCam === cam.id}
                  disabled={isRunning || isPaused}
                  uploading={uploadingCam === cam.id}
                  stats={uploadStats[cam.id]}
                />
              )
            })}
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div className="flex flex-wrap items-end gap-3">
                <label className="text-xs font-semibold text-slate-600">
                  Frame Stride
                  <input type="number" min={1} max={30} value={config.frame_stride}
                    disabled={isRunning || isPaused}
                    onChange={e => setConfig(c => ({ ...c, frame_stride: e.target.value }))}
                    className="mt-1 block w-20 rounded border border-slate-300 px-2 py-1 text-sm" />
                </label>
                <label className="text-xs font-semibold text-slate-600">
                  Confidence
                  <input type="number" min={0.05} max={0.95} step={0.05} value={config.conf_threshold}
                    disabled={isRunning || isPaused}
                    onChange={e => setConfig(c => ({ ...c, conf_threshold: e.target.value }))}
                    className="mt-1 block w-20 rounded border border-slate-300 px-2 py-1 text-sm" />
                </label>
                <label className="text-xs font-semibold text-slate-600">
                  IoU
                  <input type="number" min={0.1} max={0.95} step={0.05} value={config.iou_threshold}
                    disabled={isRunning || isPaused}
                    onChange={e => setConfig(c => ({ ...c, iou_threshold: e.target.value }))}
                    className="mt-1 block w-20 rounded border border-slate-300 px-2 py-1 text-sm" />
                </label>
                <label className="text-xs font-semibold text-slate-600">
                  Range Start (s)
                  <input type="number" min={0} step={1} value={config.start_time_s}
                    disabled={isRunning || isPaused}
                    onChange={e => setConfig(c => ({ ...c, start_time_s: e.target.value }))}
                    className="mt-1 block w-24 rounded border border-slate-300 px-2 py-1 text-sm" />
                </label>
                <label className="text-xs font-semibold text-slate-600">
                  Range End (s)
                  <input type="number" min={1} step={1} placeholder="Full" value={config.end_time_s}
                    disabled={isRunning || isPaused}
                    onChange={e => setConfig(c => ({ ...c, end_time_s: e.target.value }))}
                    className="mt-1 block w-24 rounded border border-slate-300 px-2 py-1 text-sm" />
                </label>
              </div>

              <div className="flex flex-wrap gap-2">
                {!isRunning && !isPaused && (
                  <button type="button" disabled={uploadCount === 0 || busy} onClick={handleStart}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#FC5C02] px-4 py-2 text-sm font-semibold text-white hover:bg-orange-600 disabled:opacity-50">
                    <Play size={15} /> Start Analysis ({uploadCount}/5)
                  </button>
                )}
                {isRunning && (
                  <button type="button" onClick={() => handleControl('pause')}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm font-semibold text-amber-800">
                    <Pause size={15} /> Pause
                  </button>
                )}
                {isPaused && (
                  <button type="button" onClick={() => handleControl('resume')}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-sm font-semibold text-white">
                    <Play size={15} /> Resume
                  </button>
                )}
                {(isRunning || isPaused) && (
                  <button type="button" onClick={() => handleControl('cancel')}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-sm font-semibold text-red-700">
                    <Square size={15} /> Cancel
                  </button>
                )}
                <button type="button" onClick={handleNewSession} disabled={isRunning}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                  New Session
                </button>
              </div>
            </div>

            {session && (
              <div className="mt-4 space-y-2">
                <div className="flex justify-between text-xs text-slate-600">
                  <span>Session <strong>{session.id}</strong> · Status: <strong>{session.status}</strong></span>
                  <span className="font-mono">{Math.round((session.progress || 0) * 100)}%</span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                  <div className="h-full bg-[#FC5C02] transition-all" style={{ width: `${Math.round((session.progress || 0) * 100)}%` }} />
                </div>
                {summary.checkpoint?.last_camera_id && (
                  <p className="text-[11px] text-slate-500">
                    Checkpoint: {summary.checkpoint.last_camera_id} frame #{summary.checkpoint.last_frame_idx}
                  </p>
                )}
              </div>
            )}
          </section>

          {session && (
            <section className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-x-auto">
              <div className="border-b border-slate-100 px-4 py-3 text-sm font-bold text-slate-900">
                Camera-wise Processing Status
              </div>
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 uppercase text-slate-600">
                  <tr>
                    <th className="px-3 py-2">Camera</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2">Frames</th>
                    <th className="px-3 py-2">Proc FPS</th>
                    <th className="px-3 py-2">ETA</th>
                    <th className="px-3 py-2">Raw Dets</th>
                    <th className="px-3 py-2">Local Tracks</th>
                    <th className="px-3 py-2">Confirmed Baskets</th>
                    <th className="px-3 py-2">Loaded</th>
                    <th className="px-3 py-2">Empty</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {CAMERAS.map(c => {
                    const u = uploads[c.id]
                    const cp = camProgress[c.id]
                    return (
                      <tr key={c.id}>
                        <td className="px-3 py-2 font-semibold">{c.id}</td>
                        <td className="px-3 py-2">{u?.status || 'EMPTY'}</td>
                        <td className="px-3 py-2 font-mono">{u?.frames_processed || 0}</td>
                        <td className="px-3 py-2 font-mono">{cp?.processing_fps ?? '—'}</td>
                        <td className="px-3 py-2 font-mono">{cp?.eta_s != null ? `${cp.eta_s}s` : '—'}</td>
                        <td className="px-3 py-2 font-mono">{cp?.raw_detections ?? ((u?.loaded_count || 0) + (u?.empty_count || 0))}</td>
                        <td className="px-3 py-2 font-mono">{cp?.unique_local_tracks ?? '—'}</td>
                        <td className="px-3 py-2 font-mono font-semibold">{cp?.confirmed_baskets ?? u?.baskets_detected ?? 0}</td>
                        <td className="px-3 py-2 font-mono">{u?.loaded_count || 0}</td>
                        <td className="px-3 py-2 font-mono">{u?.empty_count || 0}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </section>
          )}

          {results && (
            <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-6">
              {[
                ['Total Batches', summary.total_batches ?? 0],
                ['Global Baskets', summary.total_baskets ?? 0],
                ['Loaded Dets', summary.loaded_detections ?? 0],
                ['Empty Dets', summary.empty_detections ?? 0],
                ['Identity Conflicts', summary.identity_conflicts ?? 0],
                ['Process Violations', summary.process_violations ?? 0],
              ].map(([label, value]) => (
                <div key={label} className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</p>
                  <p className="mt-1 text-2xl font-bold text-slate-900">{value}</p>
                </div>
              ))}
            </section>
          )}
        </div>
      )}

      {/* TAB 2: Synchronized Playback */}
      {activeTab === 'playback' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
            <button type="button" onClick={() => togglePlayAll(true)}
              className="inline-flex items-center gap-1 rounded bg-[#FC5C02] px-3 py-1.5 text-xs font-semibold text-white">
              <Play size={13} /> Play All
            </button>
            <button type="button" onClick={() => togglePlayAll(false)}
              className="inline-flex items-center gap-1 rounded border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700">
              <Pause size={13} /> Pause All
            </button>
            {[-5, -1, -0.07, 0.07, 1, 5].map(step => (
              <button key={step} type="button" onClick={() => stepAllVideos(step)}
                className="rounded border border-slate-300 px-2 py-1 text-xs font-mono text-slate-700 hover:bg-slate-50">
                {step > 0 ? `+${step}s` : `${step}s`}
              </button>
            ))}
            <label className="ml-auto flex items-center gap-1.5 text-xs text-slate-600">
              Speed
              <select value={playbackRate} onChange={e => setPlaybackRate(Number(e.target.value))}
                className="rounded border border-slate-300 px-2 py-1 text-xs">
                {[0.5, 1, 2, 4].map(r => <option key={r} value={r}>{r}x</option>)}
              </select>
            </label>
          </div>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {CAMERAS.filter(c => uploads[c.id]).map(c => (
              <div key={c.id} className="rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
                <div className="mb-2 flex justify-between text-xs font-bold text-slate-800">
                  <span>{c.id}</span>
                  <span className="font-mono text-slate-500">offset {offsets[c.id] ?? 0}s</span>
                </div>
                <VideoOverlayPlayer
                  upload={uploads[c.id]}
                  zones={zonesByCam[c.id] || []}
                  detections={detsByCam[c.id] || []}
                  playbackRate={playbackRate}
                  onGeneratePreview={handleGeneratePreview}
                  generatingPreview={generatingPreviewCam === c.id}
                  registerRef={el => { playbackRefs.current[c.id] = el }}
                />
              </div>
            ))}
            {uploadCount === 0 && (
              <p className="text-sm text-slate-500">Upload at least one video in Overview & Upload to enable playback.</p>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: Identity & Batches */}
      {activeTab === 'identity' && (
        <div className="space-y-4">
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="mb-3 text-base font-bold text-slate-900">Batch Summary ({analytics?.batch_summary?.length || 0})</h2>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {(analytics?.batch_summary || []).map(b => (
                <div key={b.batch_id} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                  <div className="flex items-center justify-between">
                    <strong className="font-mono text-slate-900">{b.batch_id}</strong>
                    <StatusBadge status={b.status} />
                  </div>
                  <p className="mt-1 text-slate-600">Baskets ({b.basket_count}/2): {b.basket_ids.join(', ')}</p>
                  <p className="text-slate-500">Completed: {b.completed_count}/{b.basket_count}</p>
                </div>
              ))}
              {!analytics?.batch_summary?.length && <p className="text-xs text-slate-400">No batches created in this session.</p>}
            </div>
          </section>
          <section className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-x-auto">
            <div className="border-b border-slate-100 px-4 py-3 text-sm font-bold text-slate-900">
              Global Basket Identities ({results?.baskets?.length || 0})
            </div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 uppercase text-slate-600">
                <tr>
                  <th className="px-3 py-2">Basket ID</th>
                  <th className="px-3 py-2">Batch ID</th>
                  <th className="px-3 py-2">Slot</th>
                  <th className="px-3 py-2">Current Zone</th>
                  <th className="px-3 py-2">Visited Zones</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Tracking</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(results?.baskets || []).map(b => (
                  <tr key={b.basket_id}>
                    <td className="px-3 py-2 font-mono font-semibold">{b.basket_id}</td>
                    <td className="px-3 py-2 font-mono">{b.batch_id}</td>
                    <td className="px-3 py-2">{b.slot}</td>
                    <td className="px-3 py-2">{b.current_zone || '—'}</td>
                    <td className="px-3 py-2">{(b.visited_zones || []).join(' → ') || '—'}</td>
                    <td className="px-3 py-2"><StatusBadge status={b.status} /></td>
                    <td className="px-3 py-2">{b.tracking_status}</td>
                  </tr>
                ))}
                {!results?.baskets?.length && <tr><td colSpan={7} className="px-4 py-6 text-center text-slate-400">No baskets tracked yet.</td></tr>}
              </tbody>
            </table>
          </section>
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="mb-1 text-base font-bold text-slate-900">Confirmed Event Summary (Metadata Only)</h2>
            <p className="mb-3 text-xs text-slate-500">
              Detection image &amp; evidence snapshot saving is disabled for Recorded Video Analysis. All identities, zone transitions, and durations are persisted as database metadata.
            </p>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
              {[
                ['Total Events', results?.events?.length ?? 0],
                ['Zone Entries', (results?.events || []).filter(e => e.event_type === 'ZONE_ENTER').length],
                ['Zone Exits', (results?.events || []).filter(e => e.event_type === 'ZONE_EXIT').length],
                ['Basket IDs', results?.baskets?.length ?? 0],
                ['Batches', analytics?.batch_summary?.length ?? 0],
                ['Conflicts', (results?.events || []).filter(e => e.event_type === 'IDENTITY_CONFLICT').length],
                ['Violations', (results?.events || []).filter(e => e.event_type === 'LIFO_VIOLATION' || e.event_type === 'TARGET_ZONE_FULL').length],
              ].map(([label, value]) => (
                <div key={label} className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</p>
                  <p className="mt-1 text-xl font-bold text-slate-900">{value}</p>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}

      {/* TAB 4: Timeline & Analytics */}
      {activeTab === 'analytics' && (
        <div className="space-y-4">
          {analytics && (
            <div className="grid gap-4 md:grid-cols-2">
              <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <h3 className="mb-3 text-sm font-bold text-slate-900">Loaded vs Empty Detections</h3>
                <div className="flex gap-6 text-xs">
                  <div><p className="text-slate-500">Loaded</p><p className="text-2xl font-bold text-emerald-700">{analytics.loaded_vs_empty.loaded}</p></div>
                  <div><p className="text-slate-500">Empty</p><p className="text-2xl font-bold text-amber-600">{analytics.loaded_vs_empty.empty}</p></div>
                  <div><p className="text-slate-500">Continuity</p><p className="text-2xl font-bold text-slate-900">{analytics.tracking_continuity.continuity_pct}%</p></div>
                </div>
              </section>
              <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <h3 className="mb-3 text-sm font-bold text-slate-900">Confidence Distribution</h3>
                <div className="space-y-1.5 text-xs">
                  {Object.entries(analytics.confidence_distribution || {}).map(([bin, cnt]) => {
                    const max = Math.max(1, ...Object.values(analytics.confidence_distribution || {}))
                    return (
                      <div key={bin} className="flex items-center gap-2">
                        <span className="w-16 font-mono text-slate-600">{bin}</span>
                        <div className="h-2.5 flex-1 overflow-hidden rounded bg-slate-100">
                          <div className="h-full bg-[#FC5C02]" style={{ width: `${Math.round((cnt / max) * 100)}%` }} />
                        </div>
                        <span className="w-10 text-right font-mono">{cnt}</span>
                      </div>
                    )
                  })}
                </div>
              </section>
            </div>
          )}
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="mb-3 flex items-center gap-2 text-base font-bold text-slate-900">
              <Clock3 size={17} /> Tank Process & Identity Timeline ({results?.events?.length || 0})
            </h2>
            <div className="max-h-80 space-y-2 overflow-auto">
              {(results?.events || []).map((ev, i) => (
                <div key={i} className={`flex flex-wrap items-center justify-between gap-2 rounded border px-3 py-2 text-xs ${
                  ev.event_type === 'IDENTITY_CONFLICT' || ev.event_type === 'LIFO_VIOLATION'
                    ? 'border-red-200 bg-red-50 text-red-900'
                    : ev.event_type === 'BATCH_COMPLETED' || ev.event_type === 'PROCESS_COMPLETED'
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                      : 'border-slate-200 bg-slate-50 text-slate-700'
                }`}>
                  <div className="flex items-center gap-2">
                    {ev.event_type === 'IDENTITY_CONFLICT' || ev.event_type === 'LIFO_VIOLATION'
                      ? <AlertTriangle size={13} />
                      : <CheckCircle2 size={13} />}
                    <strong className="font-mono">{ev.event_type}</strong>
                    <span>{ev.camera_id} {ev.zone_id ? `· ${ev.zone_id}` : ''}</span>
                    {ev.basket_id && <span className="font-mono">{ev.basket_id}</span>}
                  </div>
                  <span className="font-mono text-[11px]">{ev.occurred_at}</span>
                </div>
              ))}
              {!results?.events?.length && <p className="text-xs text-slate-400">No events recorded.</p>}
            </div>
          </section>
        </div>
      )}

      {/* TAB 5: Reports */}
      {activeTab === 'reports' && (
        <div className="space-y-4">
          <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 p-4">
              <div>
                <h2 className="text-base font-bold text-slate-900">Consolidated 10-Column Production Table</h2>
                <p className="text-xs text-slate-500">
                  {session ? `Isolated session ${session.id} — zero impact on live production records.` : 'Select or run a session to view reports.'}
                </p>
              </div>
              {session && (
                <div className="flex flex-wrap gap-2">
                  <a className="inline-flex items-center gap-1 rounded border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    href={`/api/video-analysis-5cam/sessions/${session.id}/export.pdf`}>
                    <FileText size={14} /> PDF
                  </a>
                  <a className="inline-flex items-center gap-1 rounded bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                    href={`/api/video-analysis-5cam/sessions/${session.id}/export.xlsx`}>
                    <FileSpreadsheet size={14} /> XLSX (7 Sheets)
                  </a>
                  <a className="inline-flex items-center gap-1 rounded border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    href={`/api/video-analysis-5cam/sessions/${session.id}/export.csv`}>
                    <Download size={14} /> CSV
                  </a>
                </div>
              )}
            </div>
            <div className="overflow-x-auto">
              <table className="min-w-[1000px] w-full text-left text-xs">
                <thead className="bg-slate-50 uppercase text-slate-600">
                  <tr>{TABLE_COLS.map(col => <th key={col} className="px-3 py-2.5">{col}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(results?.rows || []).map((row, idx) => (
                    <tr key={idx}>
                      <td className="px-3 py-2 font-mono font-semibold">{row['Batch ID']}</td>
                      <td className="px-3 py-2 font-mono font-semibold">{row['Basket ID']}</td>
                      <td className="px-3 py-2">{row.Camera}</td>
                      <td className="px-3 py-2">{row['Current Zone']}</td>
                      <td className="px-3 py-2 font-mono">{row['Entry Time'] || '—'}</td>
                      <td className="px-3 py-2 font-mono">{row['Exit Time'] || 'In Progress'}</td>
                      <td className="px-3 py-2 font-mono">{row['Actual Time / Duration'] != null ? fmtDur(row['Actual Time / Duration']) : '—'}</td>
                      <td className="px-3 py-2">{row['Duration Limit']}</td>
                      <td className="px-3 py-2"><StatusBadge status={row['Process Status']} /></td>
                      <td className="px-3 py-2">{row['Tracking Status']}</td>
                    </tr>
                  ))}
                  {!results?.rows?.length && (
                    <tr><td colSpan={10} className="px-4 py-6 text-center text-slate-400">No confirmed zone visits in this session.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h3 className="mb-2 text-sm font-bold text-slate-900">Report Export History ({reportHistory.length})</h3>
            <div className="space-y-1 text-xs">
              {reportHistory.map((h, i) => (
                <div key={i} className="flex justify-between rounded bg-slate-50 px-3 py-1.5 font-mono text-slate-700">
                  <span>{h.format} · {h.filename}</span>
                  <span>{h.generated_at}</span>
                </div>
              ))}
              {!reportHistory.length && <p className="text-slate-400">No exports generated for this session yet.</p>}
            </div>
          </section>
        </div>
      )}

      {/* TAB 6: Sessions History */}
      {activeTab === 'sessions' && (
        <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative flex-1 min-w-[200px]">
              <Search size={14} className="absolute left-2.5 top-2.5 text-slate-400" />
              <input
                type="text"
                placeholder="Search by session ID or name…"
                value={sessionSearch}
                onChange={e => setSessionSearch(e.target.value)}
                className="w-full rounded-lg border border-slate-300 pl-8 pr-3 py-1.5 text-xs"
              />
            </div>
            <select value={sessionStatusFilter} onChange={e => setSessionStatusFilter(e.target.value)}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
              <option value="">All Statuses</option>
              {['DRAFT', 'RUNNING', 'PAUSED', 'COMPLETED', 'CANCELLED', 'FAILED'].map(st => (
                <option key={st} value={st}>{st}</option>
              ))}
            </select>
            <label className="flex items-center gap-1.5 text-xs text-slate-600">
              <input type="checkbox" checked={includeArchived} onChange={e => setIncludeArchived(e.target.checked)} />
              Show archived
            </label>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 uppercase text-slate-600">
                <tr>
                  <th className="px-3 py-2">Session ID</th>
                  <th className="px-3 py-2">Name</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Videos</th>
                  <th className="px-3 py-2">Created</th>
                  <th className="px-3 py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {sessionsList.map(s => (
                  <tr key={s.id} className={s.archived ? 'opacity-60' : ''}>
                    <td className="px-3 py-2 font-mono font-semibold">{s.id}</td>
                    <td className="px-3 py-2">{s.name}</td>
                    <td className="px-3 py-2"><StatusBadge status={s.status} /></td>
                    <td className="px-3 py-2">{Object.keys(s.uploads || {}).length}/5</td>
                    <td className="px-3 py-2 font-mono">{s.created_at?.slice(0, 19).replace('T', ' ')}</td>
                    <td className="px-3 py-2">
                      <div className="flex justify-end gap-1.5">
                        <button type="button" onClick={() => handleLoadSession(s)}
                          className="rounded border border-slate-300 px-2 py-1 text-[11px] font-medium hover:bg-slate-50">
                          Load
                        </button>
                        <button type="button" onClick={() => handleDuplicateSession(s.id)}
                          className="inline-flex items-center gap-1 rounded border border-slate-300 px-2 py-1 text-[11px] hover:bg-slate-50">
                          <Copy size={11} /> Duplicate
                        </button>
                        <button type="button" onClick={() => handleArchiveSession(s)}
                          className="inline-flex items-center gap-1 rounded border border-amber-200 px-2 py-1 text-[11px] text-amber-800 hover:bg-amber-50">
                          <Archive size={11} /> {s.archived ? 'Restore' : 'Archive'}
                        </button>
                        <button type="button" onClick={() => setDeleteTarget(s)} disabled={s.status === 'RUNNING'}
                          className="inline-flex items-center gap-1 rounded border border-red-200 px-2 py-1 text-[11px] text-red-700 hover:bg-red-50 disabled:opacity-40">
                          <Trash2 size={11} /> Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {!sessionsList.length && <tr><td colSpan={6} className="px-4 py-6 text-center text-slate-400">No sessions match the current filters.</td></tr>}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Interactive Per-Camera Zone Drawing Modal */}
      {zoneDrawerCam && uploads[zoneDrawerCam] && (
        <ZoneDrawModal
          cameraId={zoneDrawerCam}
          upload={uploads[zoneDrawerCam]}
          initialZones={sessionZones[zoneDrawerCam]?.zones || zonesByCam[zoneDrawerCam] || []}
          onSave={handleSaveZones}
          onClose={() => setZoneDrawerCam(null)}
        />
      )}

      {/* Explicit Delete Confirmation Modal */}
      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-md rounded-xl bg-white p-5 shadow-xl space-y-4">
            <h3 className="text-base font-bold text-slate-900">Delete Analysis Session?</h3>
            <p className="text-xs text-slate-600">
              Permanently delete session <strong className="font-mono">{deleteTarget.id}</strong> and all its uploaded videos and isolated results? Live production records are unaffected.
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setDeleteTarget(null)}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700">
                Cancel
              </button>
              <button type="button" onClick={confirmDeleteSession}
                className="rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700">
                Confirm Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
