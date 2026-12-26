import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import VideoZoneEditor, { VideoZoneOverlaySvg } from '../components/VideoZoneEditor.jsx'
import VideoTrackingReportModal from '../components/VideoTrackingReportModal.jsx'
import { formatDateTime } from '../time.js'
import './VideoAnalysis.css'

const MAX_MEMORY_BYTES = 2 * 1024 * 1024 * 1024 // 2 GiB exact limit
const ALLOWED_EXTS = ['.mp4', '.mov', '.avi', '.mkv', '.webm']

function makeRequestId() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID()
  }
  return `va-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

function hasAllowedExtension(name) {
  const lower = String(name || '').toLowerCase()
  return ALLOWED_EXTS.some((ext) => lower.endsWith(ext))
}

function formatFileSize(bytes) {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`
  return `${(bytes / 1024 ** 2).toFixed(2)} MB`
}

function formatVideoClock(sec) {
  const total = Math.max(0, Math.round(Number(sec) || 0))
  const hrs = Math.floor(total / 3600)
  const mins = Math.floor((total % 3600) / 60)
  const secs = total % 60
  return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

export function formatAnalyzeError(status, detail) {
  const msg = typeof detail === 'string' && detail.trim() ? detail.trim() : ''
  if (status === 401 || status === 403) return msg || 'Authentication required or permission denied. Please sign in again.'
  if (status === 404) return 'Video analysis endpoint unavailable (404) — backend service may need restart.'
  if (status === 413) return msg || 'Video exceeds the 2 GB (2 GiB) memory-only upload limit.'
  if (status === 415) return msg || 'Unsupported video format.'
  if (status === 422) return msg || 'Invalid or unreadable video stream.'
  if (status === 429) return msg || 'Another video analysis is already in progress. Please retry shortly.'
  if (status === 504) return msg || 'Video analysis timed out.'
  if (status === 507) return msg || 'Insufficient server memory available for in-memory video processing.'
  if (status >= 500) return msg || `Backend processing failure (${status}).`
  return msg || `Video analysis failed (${status}).`
}

export function formatReportsLoadError(err) {
  if (err?.status === 404) {
    return 'Video analysis report history endpoint unavailable (404) — backend service may need restart.'
  }
  if (err?.status === 401 || err?.status === 403) {
    return 'Authentication required to load video analysis reports.'
  }
  return err?.message || 'Could not load video analysis reports'
}

export function findSynchronizedDetections(buffer, currentTimeSec, toleranceSec = 0.25) {
  if (!Array.isArray(buffer) || buffer.length === 0) return null
  let best = null
  let bestDiff = Infinity
  for (let i = 0; i < buffer.length; i++) {
    const diff = Math.abs(buffer[i].video_timestamp_s - currentTimeSec)
    if (diff < bestDiff) {
      bestDiff = diff
      best = buffer[i]
    }
  }
  return bestDiff <= toleranceSec ? best : null
}

export function noReportReason(report) {
  if (!report) return 'No report available'
  if (report.unregistered_review_events?.length) {
    return 'No report available: baskets were seen only in later tanks, never confirmed in Tank 1.'
  }
  if (!report.detection_summary?.loaded_basket_count) {
    return 'No report available: no loaded basket was detected.'
  }
  return 'No report available: no loaded basket was confirmed in Tank 1 (2 s at 80% confidence or more). Check the Tank 1 polygon.'
}

export const MIN_PLAYBACK_RATE = 0.25   // slower than this is unwatchable; AI lag is shown instead
const MAX_RATE_STEP = 0.1                // per progress update, so the speed never jumps
const AI_SPEED_WINDOW_MS = 10000
const AI_SPEED_MIN_SPAN_MS = 3000

// AI speed in video-seconds per second over the recent samples; null until measurable.
export function measureAiSpeed(samples) {
  if (!samples || samples.length < 2) return null
  const first = samples[0]
  const last = samples[samples.length - 1]
  const span = last.at - first.at
  if (span < AI_SPEED_MIN_SPAN_MS || last.done <= first.done) return null
  return ((last.done - first.done) / span) * 1000
}

// Speed that makes the video and the AI finish together. Only the speed changes: never pause or seek.
export function syncPlaybackRate(videoTime, aiTime, duration, aiSpeed, currentRate = 1) {
  if (!aiSpeed || !duration) return currentRate   // neutral until AI speed is measured
  const aiSecondsLeft = (duration - aiTime) / aiSpeed
  const target = aiSecondsLeft > 0
    ? Math.min(1, Math.max(MIN_PLAYBACK_RATE, (duration - videoTime) / aiSecondsLeft))
    : 1
  const step = Math.max(-MAX_RATE_STEP, Math.min(MAX_RATE_STEP, target - currentRate))
  return Math.round((currentRate + step) * 100) / 100
}

const DIAGNOSTIC_LABELS = {
  IDENTITY_RECOVERED: 'Identity recovered',
  IDENTITY_UNRESOLVED: 'Identity unresolved',
  IDENTITY_CONFLICT: 'Suspected identity conflict',
  TRACK_LOST: 'Track lost / occluded',
  EXIT_NOT_CONFIRMED: 'Exit not confirmed',
  CONFIRMED_MOVEMENT: 'Confirmed movement',
  CAPACITY_BLOCKED: 'Z1 capacity blocked',
}

const videoFileKey = (file) => `${file.name}|${file.size}|${file.lastModified}`

export function batchOccupancy(rows) {
  const counts = new Map()
  for (const r of rows || []) counts.set(r['Batch ID'], (counts.get(r['Batch ID']) || 0) + 1)
  return Array.from(counts, ([id, n]) => `${id}: ${n}/2`)
}

const DEFAULT_TRACKING_FILTERS = {
  batchId: '',
  basketId: '',
  zone: 'all',
  processStatus: 'all',
  trackingStatus: 'all',
  visitStatus: 'all',
  sort: 'Entry Time',
  direction: 'desc',
}

export function filterAndSortTrackingRows(rows, filters) {
  const f = filters || DEFAULT_TRACKING_FILTERS
  const bq = (f.batchId || '').trim().toLowerCase()
  const kq = (f.basketId || '').trim().toLowerCase()
  const zq = (f.zone || 'all').toLowerCase()
  const pq = (f.processStatus || 'all').toLowerCase()
  const tq = (f.trackingStatus || 'all').toLowerCase()
  const vq = (f.visitStatus || 'all').toLowerCase()

  const filtered = (rows || []).filter((row) => {
    if (bq && !String(row['Batch ID'] || '').toLowerCase().includes(bq)) return false
    if (kq && !String(row['Basket ID'] || '').toLowerCase().includes(kq)) return false
    if (zq !== 'all' && !String(row['Current Zone'] || '').toLowerCase().includes(zq)) return false
    if (pq !== 'all' && String(row['Process Status'] || '').toLowerCase() !== pq) return false
    if (tq !== 'all' && String(row['Tracking Status'] || '').toLowerCase() !== tq) return false
    if (vq === 'open' && row['Exit Time'] !== 'In Progress') return false
    if (vq === 'closed' && row['Exit Time'] === 'In Progress') return false
    return true
  })

  const sortCol = f.sort || 'Entry Time'
  const dir = f.direction === 'asc' ? 1 : -1
  return [...filtered].sort((a, b) => String(a[sortCol] || '').localeCompare(String(b[sortCol] || '')) * dir)
}

export default function VideoAnalysis() {
  const [selectedFile, setSelectedFile] = useState(null)
  const [videoSessionId, setVideoSessionId] = useState('')
  const [objectUrl, setObjectUrl] = useState(null)
  const [playbackError, setPlaybackError] = useState(null)
  const [isPlaying, setIsPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [videoDims, setVideoDims] = useState({ width: 0, height: 0 })

  const [zones, setZones] = useState([])
  const [drawingMode, setDrawingMode] = useState(false)
  const [draftPoints, setDraftPoints] = useState([])
  const [showOverlays, setShowOverlays] = useState(true)
  const [detailSelection, setDetailSelection] = useState(null)

  const [analyzing, setAnalyzing] = useState(false)
  const [uploadPct, setUploadPct] = useState(null)
  const [stageProgress, setStageProgress] = useState(null)
  const [liveTrackingRows, setLiveTrackingRows] = useState([])
  const [liveUnregisteredEvents, setLiveUnregisteredEvents] = useState([])
  const [msg, setMsg] = useState(null)
  const [drag, setDrag] = useState(false)
  const [report, setReport] = useState(null)
  const [reportOpen, setReportOpen] = useState(false)

  const [draftFilters, setDraftFilters] = useState(DEFAULT_TRACKING_FILTERS)
  const [appliedFilters, setAppliedFilters] = useState(DEFAULT_TRACKING_FILTERS)
  const [tablePage, setTablePage] = useState(1)
  const tablePageSize = 25
  const [serverRecords, setServerRecords] = useState(null)

  const [reports, setReports] = useState([])
  const [reportsLoading, setReportsLoading] = useState(false)
  const [reportsError, setReportsError] = useState(null)
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState('')

  const inputRef = useRef(null)
  const videoRef = useRef(null)
  const canvasRef = useRef(null)
  const xhrRef = useRef(null)
  const esRef = useRef(null)
  const pollRef = useRef(null)
  const reconnectTimerRef = useRef(null)
  const reqIdRef = useRef('')
  const objectUrlRef = useRef(null)
  const detectionsBufferRef = useRef([])
  const aiSamplesRef = useRef([])   // recent AI progress samples, used to measure AI speed
  const sessionIdsRef = useRef(new Map())   // same file selected again keeps its session
  const zonesCacheRef = useRef(new Map())   // ...and its analysed zones, so replay is recognised
  const boxCacheRef = useRef(new Map())     // report ID -> its detection boxes, for replay
  const [playbackRate, setPlaybackRate] = useState(1)
  const [historyReport, setHistoryReport] = useState(null)   // saved report being viewed only
  const [liveDiagnostics, setLiveDiagnostics] = useState([])
  const [liveOccupancy, setLiveOccupancy] = useState(null)
  const [syncWithAi, setSyncWithAi] = useState(false)

  const stopStreams = useCallback(() => {
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current)
      reconnectTimerRef.current = null
    }
    if (pollRef.current) {
      clearInterval(pollRef.current)
      pollRef.current = null
    }
    if (esRef.current) {
      try {
        esRef.current.close()
      } catch {
        // ignore
      }
      esRef.current = null
    }
  }, [])

  const revokeObjectUrl = useCallback(() => {
    if (objectUrlRef.current) {
      try {
        URL.revokeObjectURL(objectUrlRef.current)
      } catch {
        // ignore
      }
      objectUrlRef.current = null
    }
    setObjectUrl(null)
  }, [])

  const clearCanvas = useCallback(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height)
  }, [])

  const clearSelectedVideo = useCallback(() => {
    stopStreams()
    revokeObjectUrl()
    setReport(null)
    setHistoryReport(null)
    setReportOpen(false)
    setDetailSelection(null)
    setServerRecords(null)
    setStageProgress(null)
    setUploadPct(null)
    setTablePage(1)
    setLiveDiagnostics([])
    setLiveOccupancy(null)
    setPlaybackRate(1)
    setSelectedFile(null)
    setVideoSessionId('')
    setPlaybackError(null)
    setIsPlaying(false)
    setCurrentTime(0)
    setDuration(0)
    setVideoDims({ width: 0, height: 0 })
    setZones([])
    setDrawingMode(false)
    setDraftPoints([])
    detectionsBufferRef.current = []
    setLiveTrackingRows([])
    setLiveUnregisteredEvents([])
    clearCanvas()
    if (inputRef.current) {
      inputRef.current.value = ''
    }
  }, [stopStreams, revokeObjectUrl, clearCanvas])

  const drawOverlayForTime = useCallback((tSec) => {
    const canvas = canvasRef.current
    const video = videoRef.current
    if (!canvas || !video) return
    const w = video.clientWidth || video.videoWidth || 640
    const h = video.clientHeight || video.videoHeight || 360
    if (canvas.width !== w) canvas.width = w
    if (canvas.height !== h) canvas.height = h
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.clearRect(0, 0, w, h)

    const match = findSynchronizedDetections(detectionsBufferRef.current, tSec)
    if (!match || !Array.isArray(match.boxes)) return

    const sx = w / (match.frame_width || w)
    const sy = h / (match.frame_height || h)
    for (const box of match.boxes) {
      if (!Array.isArray(box.bbox) || box.bbox.length < 4) continue
      const [x1, y1, x2, y2] = box.bbox
      const rx = x1 * sx
      const ry = y1 * sy
      const rw = (x2 - x1) * sx
      const rh = (y2 - y1) * sy
      const isRejected = Boolean(box.rejected)
      const isUnreg = Boolean(box.unregistered_review)
      const color = (isRejected || isUnreg) ? '#f59e0b' : (box.class_name === 'loaded_basket' ? '#22c55e' : '#3b82f6')

      ctx.save()
      ctx.strokeStyle = color
      ctx.lineWidth = 2.5
      if (isRejected || isUnreg) ctx.setLineDash([6, 4])
      ctx.strokeRect(rx, ry, rw, rh)
      const unknownTag = box.identity_unresolved ? 'IDENTITY UNRESOLVED · ' : 'UNREGISTERED (REVIEW) · '
      const idTag = box.basket_id ? `${box.basket_id} · ` : (isUnreg ? unknownTag : '')
      const zoneTag = box.zone_id ? ` [${box.zone_id}]` : ''
      const label = `${isRejected ? 'REJECTED: ' : idTag}${box.class_name} (${Math.round((box.confidence || 0) * 100)}%)${zoneTag}`
      ctx.font = '12px sans-serif'
      const textW = ctx.measureText(label).width + 10
      ctx.fillStyle = color
      ctx.fillRect(rx, Math.max(0, ry - 20), textW, 20)
      ctx.fillStyle = '#ffffff'
      ctx.fillText(label, rx + 5, Math.max(14, ry - 6))
      ctx.restore()
    }
  }, [])

  const loadReports = async (qVal = searchQuery, statusVal = statusFilter) => {
    setReportsLoading(true)
    setReportsError(null)
    try {
      const params = new URLSearchParams({ page: '1', page_size: '50' })
      if (qVal.trim()) params.set('q', qVal.trim())
      if (statusVal) params.set('status', statusVal)
      const data = await api(`/api/video-analysis/reports?${params.toString()}`)
      setReports(Array.isArray(data?.items) ? data.items : [])
    } catch (e) {
      setReportsError(formatReportsLoadError(e))
    } finally {
      setReportsLoading(false)
    }
  }

  useEffect(() => {
    loadReports('', '').catch(() => {})
    return () => {
      stopStreams()
      revokeObjectUrl()
      detectionsBufferRef.current = []
      if (xhrRef.current) {
        try {
          xhrRef.current.abort()
        } catch {
          // ignore
        }
        xhrRef.current = null
      }
    }
  }, [stopStreams, revokeObjectUrl])

  useEffect(() => {
    if (!isPlaying) return undefined
    let rafId = 0
    const tick = () => {
      if (videoRef.current) {
        drawOverlayForTime(videoRef.current.currentTime)
      }
      rafId = requestAnimationFrame(tick)
    }
    rafId = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(rafId)
  }, [isPlaying, drawOverlayForTime])


  useEffect(() => {
    const v = videoRef.current
    if (!v) return
    if (!analyzing || !syncWithAi) {
      v.playbackRate = 1
      setPlaybackRate(1)
      return
    }
    const done = stageProgress?.processed_duration_s || 0
    if (done > 0) {
      const now = Date.now()
      const samples = aiSamplesRef.current
      samples.push({ at: now, done })
      while (samples.length > 2 && now - samples[0].at > AI_SPEED_WINDOW_MS) samples.shift()
    }
    const rate = syncPlaybackRate(
      v.currentTime, done, v.duration || 0, measureAiSpeed(aiSamplesRef.current), v.playbackRate || 1,
    )
    v.playbackRate = rate
    setPlaybackRate(rate)
  }, [analyzing, syncWithAi, stageProgress])

  const handleSelectFile = (files) => {
    const file = files && files[0]
    if (!file || analyzing) return   // a running analysis must be stopped first
    setMsg(null)
    if (!hasAllowedExtension(file.name)) {
      clearSelectedVideo()
      setMsg({ kind: 'error', text: `Unsupported file type. Accepted formats: ${ALLOWED_EXTS.join(', ')}` })
      return
    }
    if (file.size === 0) {
      clearSelectedVideo()
      setMsg({ kind: 'error', text: 'Selected video file is empty.' })
      return
    }
    if (file.size > MAX_MEMORY_BYTES) {
      clearSelectedVideo()
      setMsg({
        kind: 'error',
        text: `File (${formatFileSize(file.size)}) exceeds the 2 GB (2 GiB) memory-only upload limit.`,
      })
      return
    }
    clearSelectedVideo()
    const url = URL.createObjectURL(file)
    objectUrlRef.current = url
    setObjectUrl(url)
    const fileKey = videoFileKey(file)
    setZones(zonesCacheRef.current.get(fileKey) || [])
    if (!sessionIdsRef.current.has(fileKey)) sessionIdsRef.current.set(fileKey, makeRequestId())
    setVideoSessionId(sessionIdsRef.current.get(fileKey))
    setSelectedFile(file)
  }

  const togglePlayPause = () => {
    const v = videoRef.current
    if (!v) return
    if (v.paused || v.ended) {
      v.play().catch(() => {})
    } else {
      v.pause()
    }
  }

  const replayVideo = () => {
    const v = videoRef.current
    if (!v) return
    v.currentTime = 0
    drawOverlayForTime(0)
    v.play().catch(() => {})
  }

  const [stopping, setStopping] = useState(false)

  const openSseStream = useCallback((requestId) => {
    if (typeof EventSource === 'undefined') return
    if (esRef.current) {
      try {
        esRef.current.close()
      } catch {
        // ignore
      }
      esRef.current = null
    }
    const es = new EventSource(`/api/video-analysis/stream/${encodeURIComponent(requestId)}`, { withCredentials: true })
    esRef.current = es
    es.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data)
        if (data.type === 'detections') {
          const last = detectionsBufferRef.current[detectionsBufferRef.current.length - 1]
          if (last && data.frame_index <= last.frame_index) return   // re-sent after a reconnect
          detectionsBufferRef.current.push(data)
          if (videoRef.current) {
            drawOverlayForTime(videoRef.current.currentTime)
          }
        } else if (data.type === 'tracking_update') {
          if (Array.isArray(data.tracking_rows)) {
            setLiveTrackingRows(data.tracking_rows)
          }
          if (Array.isArray(data.unregistered_review_events)) {
            setLiveUnregisteredEvents(data.unregistered_review_events)
          }
          if (Array.isArray(data.identity_diagnostics)) setLiveDiagnostics(data.identity_diagnostics)
          if (data.occupancy) setLiveOccupancy(data.occupancy)
        } else if (data.type === 'progress') {
          setStageProgress(data)
        } else if (data.type === 'complete' || data.type === 'error') {
          stopStreams()
        }
      } catch {
        // ignore malformed SSE chunk
      }
    }
    es.onerror = () => {
      try {
        es.close()
      } catch {
        // ignore
      }
      esRef.current = null
      if (xhrRef.current && !reconnectTimerRef.current) {
        reconnectTimerRef.current = setTimeout(() => {
          reconnectTimerRef.current = null
          if (xhrRef.current) {
            openSseStream(requestId)
          }
        }, 1500)
      }
    }
  }, [drawOverlayForTime, stopStreams])

  const startLiveListeners = (requestId) => {
    stopStreams()
    openSseStream(requestId)

    pollRef.current = setInterval(async () => {
      try {
        const prog = await api(`/api/video-analysis/progress/${encodeURIComponent(requestId)}`)
        if (prog && prog.stage) {
          setStageProgress(prog)
        }
      } catch {
        // ignore transient polling errors
      }
    }, 750)
  }

  const startAnalysis = () => {
    if (!selectedFile || analyzing) return
    if (zones.length === 0) {
      setMsg({ kind: 'error', text: 'Draw and save at least one tank zone on the video before starting analysis.' })
      return
    }
    setMsg(null)
    setReport(null)
    setDrawingMode(false)
    setAnalyzing(true)
    setUploadPct(0)
    detectionsBufferRef.current = []
    setReportOpen(false)
    setHistoryReport(null)
    aiSamplesRef.current = []
    zonesCacheRef.current.set(videoFileKey(selectedFile), zones)
    setLiveDiagnostics([])
    setLiveOccupancy(null)
    setLiveTrackingRows([])
    setLiveUnregisteredEvents([])
    clearCanvas()
    setStageProgress({ stage: 'uploading', decode_pct: 0, inference_pct: 0, processed_frames: 0 })

    const requestId = makeRequestId()
    reqIdRef.current = requestId
    startLiveListeners(requestId)

    if (videoRef.current && !playbackError) {
      videoRef.current.currentTime = 0
      Promise.resolve(videoRef.current.play()).catch(() => {})
    }

    const form = new FormData()
    form.append('file', selectedFile)
    form.append('client_request_id', requestId)
    form.append('video_session_id', videoSessionId || requestId)
    form.append('zones_json', JSON.stringify(zones))

    const xhr = new XMLHttpRequest()
    xhrRef.current = xhr
    xhr.open('POST', `/api/video-analysis/analyze?client_request_id=${encodeURIComponent(requestId)}`)
    xhr.withCredentials = true
    xhr.timeout = 0

    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && ev.total > 0) {
        setUploadPct(Math.min(100, Math.round((ev.loaded / ev.total) * 100)))
      }
    }

    xhr.onload = () => {
      // Keep the event stream open: it closes itself on "complete", after the last boxes arrive.
      if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null }
      if (!(xhr.status >= 200 && xhr.status < 300)) stopStreams()
      xhrRef.current = null
      setAnalyzing(false)
      setStopping(false)
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          const parsed = JSON.parse(xhr.responseText)
          const isPartial = parsed.status === 'PARTIAL'
          const pctDone = parsed.ai_details?.percent_processed ?? (isPartial ? 0 : 100)
          setUploadPct(100)
          setStageProgress({
            stage: isPartial ? 'partial' : 'completed',
            decode_pct: pctDone,
            inference_pct: pctDone,
            video_duration_s: parsed.video_metadata?.duration_s,
            processed_duration_s: parsed.ai_details?.last_processed_timestamp_s ?? parsed.video_metadata?.duration_s,
            processed_frames: parsed.ai_details?.frames_analyzed,
            total_frames: parsed.ai_details?.total_frames_estimated ?? ((parsed.ai_details?.frames_analyzed ?? 0) + (parsed.ai_details?.frames_skipped ?? 0)),
            effective_inference_fps: parsed.ai_details?.effective_inference_fps,
            elapsed_s: parsed.ai_details?.processing_duration_s,
            frames_decoded: parsed.ai_details?.frames_decoded,
            frames_inferred: parsed.ai_details?.frames_inferred,
            frames_skipped: parsed.ai_details?.frames_skipped,
            frames_failed: parsed.ai_details?.frames_without_inference,
            basket_detections: parsed.detection_summary?.total_detections,
            confirmed_entries: parsed.movement_events?.filter((e) => e.type === 'zone_entry').length,
            confirmed_exits: parsed.movement_events?.filter((e) => e.type === 'zone_exit').length,
          })
          setReport(parsed)
          if (parsed.replayed) {
            detectionsBufferRef.current = boxCacheRef.current.get(parsed.report_id) || []
          } else {
            if (boxCacheRef.current.size >= 3) boxCacheRef.current.clear()
            boxCacheRef.current.set(parsed.report_id, detectionsBufferRef.current)
          }
          setMsg({
            kind: 'ok',
            text: isPartial
              ? `Analysis Stopped (${parsed.report_id}, ${pctDone}% processed). Click Report to view.`
              : `Analysis Completed (${parsed.report_id}). Click Report to view.`,
            ...(parsed.tracking_rows?.length ? {} : { text: `Analysis finished. ${noReportReason(parsed)}` }),
            ...(parsed.replayed ? { text: `Same video and zones: showing the saved result ${parsed.report_id}. No new IDs created.` } : {}),
          })
          loadReports().catch(() => {})
        } catch {
          setUploadPct(null)
          setStageProgress(null)
          clearSelectedVideo()
          setMsg({ kind: 'error', text: 'Invalid JSON response from memory-only analysis endpoint.' })
        }
      } else {
        setUploadPct(null)
        setStageProgress(null)
        clearSelectedVideo()
        let detail = ''
        try {
          const errJson = JSON.parse(xhr.responseText)
          if (typeof errJson.detail === 'string') detail = errJson.detail
        } catch {
          // ignore
        }
        setMsg({ kind: 'error', text: formatAnalyzeError(xhr.status, detail) })
      }
    }

    xhr.onerror = () => {
      stopStreams()
      xhrRef.current = null
      setAnalyzing(false)
      setUploadPct(null)
      setStageProgress(null)
      clearSelectedVideo()
      setMsg({
        kind: 'error',
        text: 'Network or proxy connection failure while uploading to the backend. Verify the backend service is running.',
      })
    }

    xhr.ontimeout = () => {
      stopStreams()
      xhrRef.current = null
      setAnalyzing(false)
      setUploadPct(null)
      setStageProgress(null)
      clearSelectedVideo()
      setMsg({ kind: 'error', text: 'Upload timed out before the server responded.' })
    }

    xhr.onabort = () => {
      stopStreams()
      xhrRef.current = null
      setAnalyzing(false)
      setUploadPct(null)
      setStageProgress(null)
      clearSelectedVideo()
      setMsg({ kind: 'info', text: 'Video analysis cancelled. All buffers were released and no video was saved.' })
    }

    xhr.send(form)
  }

  const cancelAnalysis = async () => {
    const reqId = reqIdRef.current
    setStopping(true)
    if (reqId) {
      try {
        const res = await api(`/api/video-analysis/cancel/${encodeURIComponent(reqId)}`, { method: 'POST' })
        // If backend job was already active, keep XHR open so it returns the finalized PARTIAL report JSON
        if (res?.cancelled && xhrRef.current) {
          return
        }
      } catch {
        // fall through to abort if cancel call failed
      }
    }
    if (xhrRef.current) {
      xhrRef.current.abort()
    }
  }

  const openReport = async (reportId) => {
    setMsg(null)
    try {
      const data = await api(`/api/video-analysis/reports/${encodeURIComponent(reportId)}`)
      setHistoryReport(data)
      setReportOpen(true)
    } catch (e) {
      setMsg({ kind: 'error', text: `Could not load report ${reportId}: ${e.message}` })
    }
  }

  useEffect(() => {
    if (!report?.report_id || analyzing) {
      setServerRecords(null)
      return
    }
    let cancelled = false
    const qs = new URLSearchParams()
    if (appliedFilters.batchId.trim()) qs.set('batch_id', appliedFilters.batchId.trim())
    if (appliedFilters.basketId.trim()) qs.set('basket_id', appliedFilters.basketId.trim())
    if (appliedFilters.zone !== 'all') qs.set('zone', appliedFilters.zone)
    if (appliedFilters.processStatus !== 'all') qs.set('process_status', appliedFilters.processStatus)
    if (appliedFilters.trackingStatus !== 'all') qs.set('tracking_status', appliedFilters.trackingStatus)
    if (appliedFilters.visitStatus !== 'all') qs.set('visit_status', appliedFilters.visitStatus)
    qs.set('sort', appliedFilters.sort)
    qs.set('direction', appliedFilters.direction)
    qs.set('page', String(tablePage))
    qs.set('page_size', String(tablePageSize))

    api(`/api/video-analysis/reports/${encodeURIComponent(report.report_id)}/records?${qs.toString()}`)
      .then((res) => {
        if (!cancelled && Array.isArray(res?.rows)) {
          setServerRecords(res)
        }
      })
      .catch(() => {
        if (!cancelled) setServerRecords(null)
      })
    return () => { cancelled = true }
  }, [report?.report_id, analyzing, appliedFilters, tablePage])

  const exportUrl = (reportId, ext) => `/api/video-analysis/reports/${encodeURIComponent(reportId)}.${ext}`

  const modalReport = historyReport || report
  const closeReport = () => { setReportOpen(false); setHistoryReport(null) }
  const occupancy = analyzing ? liveOccupancy : report?.occupancy
  const diagnostics = (analyzing ? liveDiagnostics : report?.identity_diagnostics) || []

  const stageLabelMap = {
    uploading: 'Running live AI basket detection...',
    decoding: 'Running live AI basket detection...',
    inference: 'Running live AI basket detection...',
    report: 'Running live AI basket detection...',
    partial: 'Analysis Stopped',
    completed: 'Analysis Completed',
    cancelled: 'Analysis Stopped',
    error: 'Analysis failed',
  }

  return (
    <div className="video-analysis-page">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / MEMORY-ONLY VIDEO ANALYSIS"
        title="Video Analysis"
        subtitle="Play recorded video locally in RAM with synchronized live AI detection overlays (up to 2 GB). Uploaded videos are never stored on disk; only structured reports are saved."
      />

      <section className="va-summary-grid">
        <div className="va-summary-card">
          <div className="va-summary-icon"><span>01</span></div>
          <div>
            <div className="va-summary-label">Storage Mode</div>
            <div className="va-summary-value va-summary-value-text">Memory-Only</div>
            <div className="va-summary-note">Zero video persistence policy (max 2 GB)</div>
          </div>
        </div>
        <div className="va-summary-card">
          <div className="va-summary-icon"><span>02</span></div>
          <div>
            <div className="va-summary-label">Selected File</div>
            <div className="va-summary-value va-summary-value-text">{selectedFile ? 'Ready' : 'None'}</div>
            <div className="va-summary-note">{selectedFile ? selectedFile.name : 'Choose a video up to 2 GB'}</div>
          </div>
        </div>
        <div className="va-summary-card">
          <div className="va-summary-icon"><span>03</span></div>
          <div>
            <div className="va-summary-label">Saved Reports</div>
            <div className="va-summary-value">{reports.length}</div>
            <div className="va-summary-note">Structured analysis reports</div>
          </div>
        </div>
      </section>

      {msg && <div className="va-message"><Banner kind={msg.kind}>{msg.text}</Banner></div>}

      <section className="va-workspace">
        <div className="va-panel va-upload-panel">
          <div className="va-section-heading">
            <div>
              <div className="va-kicker">STEP 01</div>
              <h2>Select video for memory-only analysis</h2>
              <p>Video plays from browser RAM and is decoded in backend RAM via PyAV</p>
            </div>
            <div className="va-heading-mark">RAM</div>
          </div>

          <div
            className={`va-dropzone ${drag ? 'is-dragging' : ''} ${analyzing ? 'is-uploading' : ''}`}
            onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); handleSelectFile(e.dataTransfer.files) }}
            onClick={() => !analyzing && inputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => { if (!analyzing && (e.key === 'Enter' || e.key === ' ')) inputRef.current?.click() }}
          >
            <input
              ref={inputRef}
              type="file"
              accept=".mp4,.mov,.avi,.mkv,.webm,video/*"
              hidden
              onChange={(e) => handleSelectFile(e.target.files)}
            />
            <div className="va-upload-icon"><span>↑</span></div>
            <h3>Drag and drop your video here</h3>
            <p>or <span className="va-browse-text">browse files</span> from your computer</p>
            <div className="va-file-rules">
              <span>MP4 / MOV / AVI / MKV / WEBM</span>
              <span>Maximum 2 GB</span>
              <span>Never saved to disk</span>
            </div>
          </div>

          {uploadPct !== null && (
            <div className="va-progress-block space-y-2">
              <div className="va-progress-heading">
                <span>Upload progress</span>
                <strong>{uploadPct}%</strong>
              </div>
              <div className="va-progress-track">
                <div className="va-progress-fill" style={{ width: `${uploadPct}%` }} />
              </div>

              {stageProgress && (
                <div className="pt-2 border-t border-slate-200 text-xs text-slate-700 space-y-1">
                  <div className="flex justify-between font-medium">
                    <span data-testid="live-detection-status">
                      {analyzing ? 'Running live AI basket detection...' : (stageLabelMap[stageProgress.stage] || stageProgress.stage)}
                    </span>
                    <span>{stageProgress.inference_pct ?? 0}%</span>
                  </div>
                  <div className="va-progress-track">
                    <div className="va-progress-fill" style={{ width: `${stageProgress.inference_pct ?? 0}%` }} />
                  </div>
                  <div className="flex flex-wrap gap-3 text-slate-600">
                    <span data-testid="video-playback-metrics">
                      Video: {formatVideoClock(currentTime)} / {formatVideoClock(duration || stageProgress.video_duration_s || 0)}
                      {' '}({(duration || stageProgress.video_duration_s) ? Math.min(100, Math.round((currentTime / (duration || stageProgress.video_duration_s)) * 100)) : 0}%)
                      {' · '}{isPlaying ? 'Playing' : 'Paused'}
                    </span>
                    <span>
                      AI Processed: {formatVideoClock(stageProgress.processed_duration_s ?? 0)} / {formatVideoClock(stageProgress.video_duration_s ?? duration ?? 0)}
                    </span>
                    <span>
                      Sync Lag: {formatVideoClock(Math.abs(currentTime - (stageProgress.processed_duration_s ?? 0)))}
                    </span>
                    {stageProgress.processed_frames != null && (
                      <span>
                        Frames: {stageProgress.processed_frames}
                        {stageProgress.total_frames ? ` / ${stageProgress.total_frames}` : ''}
                      </span>
                    )}
                    {stageProgress.frames_decoded != null && (
                      <span>
                        Decoded: {stageProgress.frames_decoded} · YOLO: {stageProgress.frames_inferred} · Skipped: {stageProgress.frames_skipped} · Failed: {stageProgress.frames_failed}
                      </span>
                    )}
                    {stageProgress.confirmed_entries != null && (
                      <span>
                        Detections: {stageProgress.basket_detections} · Entries: {stageProgress.confirmed_entries} · Exits: {stageProgress.confirmed_exits}
                      </span>
                    )}
                    {stageProgress.effective_inference_fps != null && (
                      <span>Speed: {Math.round(stageProgress.effective_inference_fps)} inf FPS</span>
                    )}
                    {stageProgress.elapsed_s != null && (
                      <span>Elapsed: {formatVideoClock(stageProgress.elapsed_s)}</span>
                    )}
                    {stageProgress.eta_s != null && (
                      <span>ETA: {formatVideoClock(stageProgress.eta_s)}</span>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="va-upload-footnote">
            Uploaded video files and decoded frames are never written to disk, database BLOBs, or logs.
          </div>
        </div>

        <div className="va-panel va-config-panel">
          <div className="va-section-heading">
            <div>
              <div className="va-kicker">STEP 02</div>
              <h2>Analysis & playback controls</h2>
              <p>Control local playback, run live AI analysis, or clear the in-memory video</p>
            </div>
            <div className="va-heading-mark">AI</div>
          </div>

          <div className="va-selected-file">
            <div className="va-file-icon">VID</div>
            <div className="va-selected-file-info">
              <strong>{selectedFile?.name || 'No video selected'}</strong>
              <span>
                {selectedFile
                  ? `${formatFileSize(selectedFile.size)} · In-memory processing only`
                  : 'Select a video file to begin'}
              </span>
            </div>
            <div className={`va-file-status ${selectedFile ? 'ready' : ''}`}>
              {selectedFile ? 'Ready' : 'Waiting'}
            </div>
          </div>

          <div className="flex flex-wrap gap-2 mt-4">
            <button
              type="button"
              className="va-start-button"
              disabled={!selectedFile || analyzing || zones.length === 0}
              onClick={startAnalysis}
            >
              {analyzing ? 'Analyzing in memory...' : 'Analyze video in memory'}
              <span>→</span>
            </button>
            {objectUrl && !playbackError && (
              <>
                <button type="button" className="btn btn-ghost" onClick={togglePlayPause}>
                  {isPlaying ? 'Pause' : 'Play'}
                </button>
                <button type="button" className="btn btn-ghost" onClick={replayVideo}>
                  Replay
                </button>
              </>
            )}
            {selectedFile && !analyzing && (
              <button type="button" className="btn btn-ghost" onClick={clearSelectedVideo}>
                Clear selected video
              </button>
            )}
            {analyzing && (
              <button type="button" className="btn btn-danger" onClick={cancelAnalysis} disabled={stopping}>
                {stopping ? 'Stopping & saving report...' : 'Stop Analysis'}
              </button>
            )}
          </div>
          {selectedFile && zones.length === 0 && !analyzing && (
            <p className="text-xs text-amber-700 mt-2">
              Step required: Draw and save at least one tank zone on the video below before starting analysis.
            </p>
          )}
        </div>
      </section>

      {objectUrl && (
        <section className="va-panel space-y-4" data-testid="live-video-playback-section">
          <div className="va-section-heading">
            <div>
              <div className="va-kicker">MANUAL ZONE EDITOR & LIVE PLAYBACK</div>
              <h2>{selectedFile?.name || 'In-memory video player'}</h2>
              <p>
                Time: {formatVideoClock(currentTime)} / {formatVideoClock(duration)} ·{' '}
                {videoDims.width > 0 ? `${videoDims.width}×${videoDims.height} · ` : ''}
                {analyzing ? 'Analysis running — live detections streaming' : (report ? 'Analysis complete — detections synchronized for replay' : 'Draw tank zones over the video, then start analysis')}
              </p>
              <label className="text-xs text-slate-600 flex items-center gap-2">
                <input type="checkbox" checked={syncWithAi} onChange={(e) => setSyncWithAi(e.target.checked)} />
                Match video speed to AI, so both finish together (slower playback, no pauses)
              </label>
              <p data-testid="playback-and-ai-status">
                Mode: {syncWithAi ? 'Match AI' : 'Normal'} · Speed: {playbackRate.toFixed(2)}x · Video: {duration > 0 ? Math.round((currentTime / duration) * 100) : 0}% ·{' '}
                {isPlaying ? 'Playing' : (duration > 0 && currentTime >= duration - 0.1 ? 'Completed' : 'Paused')}
                {analyzing && currentTime > (stageProgress?.processed_duration_s || 0) + 0.5
                  ? ` · AI is ${Math.round(currentTime - (stageProgress?.processed_duration_s || 0))}s behind the video (entries appear in the table; boxes appear on replay)`
                  : ''}
                {analyzing && syncWithAi && playbackRate <= MIN_PLAYBACK_RATE
                  ? ' · AI is slower than the minimum playback speed, so they are not synchronized'
                  : ''}
              </p>
            </div>
          </div>

          <VideoZoneEditor
            zones={zones}
            setZones={setZones}
            videoDimensions={videoDims}
            drawingMode={drawingMode}
            setDrawingMode={setDrawingMode}
            draftPoints={draftPoints}
            setDraftPoints={setDraftPoints}
            showOverlays={showOverlays}
            setShowOverlays={setShowOverlays}
            disabled={analyzing}
          />

          {playbackError ? (
            <Banner kind="info">{playbackError}</Banner>
          ) : (
            <div className="space-y-2">
              {/* Box has the video's own shape (no black bars), so zone points and AI boxes map 1:1 to frame pixels. */}
              <div
                className="relative w-full mx-auto bg-black rounded-lg overflow-hidden"
                style={videoDims.width > 0 ? {
                  aspectRatio: `${videoDims.width} / ${videoDims.height}`,
                  maxWidth: `${Math.round((420 * videoDims.width) / videoDims.height)}px`,
                } : undefined}
              >
                <video
                  ref={videoRef}
                  src={objectUrl}
                  controls={!drawingMode}
                  playsInline
                  className="w-full h-full block"
                  onPlay={() => setIsPlaying(true)}
                  onPause={() => setIsPlaying(false)}
                  onEnded={() => setIsPlaying(false)}
                  onLoadedMetadata={(e) => {
                    const v = e.currentTarget
                    setDuration(v.duration || 0)
                    setVideoDims({ width: v.videoWidth || 640, height: v.videoHeight || 360 })
                  }}
                  onTimeUpdate={(e) => {
                    const t = e.currentTarget.currentTime || 0
                    setCurrentTime(t)
                    drawOverlayForTime(t)
                  }}
                  onSeeked={(e) => {
                    const t = e.currentTarget.currentTime || 0
                    setCurrentTime(t)
                    drawOverlayForTime(t)
                  }}
                  onError={() => setPlaybackError('Browser cannot natively play this codec inline; memory-only backend PyAV analysis remains supported.')}
                />
                <VideoZoneOverlaySvg
                  zones={zones}
                  draftPoints={draftPoints}
                  showOverlays={showOverlays}
                  drawingMode={drawingMode}
                  onAddPoint={(pt) => setDraftPoints((prev) => [...prev, pt])}
                />
                <canvas
                  ref={canvasRef}
                  data-testid="live-detection-canvas"
                  className="absolute inset-0 w-full h-full pointer-events-none"
                />
              </div>
              <div className="flex items-center gap-3 text-xs text-slate-600">
                <span>Seek:</span>
                <input
                  type="range"
                  min={0}
                  max={duration || 0}
                  step={0.05}
                  value={currentTime}
                  onChange={(e) => {
                    const next = Number(e.target.value)
                    if (videoRef.current) videoRef.current.currentTime = next
                    setCurrentTime(next)
                    drawOverlayForTime(next)
                  }}
                  className="flex-1"
                />
                <span>{formatVideoClock(currentTime)} / {formatVideoClock(duration)}</span>
              </div>
            </div>
          )}
        </section>
      )}

      <section className="va-panel space-y-3" data-testid="video-tracking-table-section">
        <div className="va-section-heading">
          <div>
            <div className="va-kicker">
              {analyzing ? 'LIVE TRACKING TABLE (IN PROGRESS)' : (report ? 'Report' : 'GLOBAL LIVE-STYLE TRACKING TABLE')}
            </div>
            <h2>Batch & Basket Tank Tracking</h2>
            <p>Permanent Batch & Basket IDs are created in Tank 1 only and carried across all subsequent tanks. Click Batch ID or Basket ID for movement history.</p>
          </div>
          {(analyzing ? Boolean(stageProgress?.saved_report_id) : report?.tracking_rows?.length > 0) && (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                className="btn btn-primary"
                data-testid="open-report-button"
                onClick={() => {
                  if (analyzing) { openReport(stageProgress.saved_report_id); return }
                  setHistoryReport(null)
                  setReportOpen(true)
                }}
              >
                Report
              </button>
            </div>
          )}
        </div>

        {!(report?.tracking_rows?.length > 0) && !(analyzing && liveTrackingRows.length > 0) && (
          <div className="text-xs text-amber-700" data-testid="no-report-available">
            {analyzing ? 'No report available' : noReportReason(report)}
          </div>
        )}

        {batchOccupancy(analyzing ? liveTrackingRows : report?.tracking_rows).length > 0 && (
          <div className="text-xs font-semibold text-slate-700" data-testid="batch-occupancy">
            Batch occupancy · {batchOccupancy(analyzing ? liveTrackingRows : report?.tracking_rows).join(' · ')}
          </div>
        )}

        {occupancy && (
          <div
            className={`text-xs font-semibold ${occupancy.unresolved_exit ? 'text-amber-700' : 'text-slate-700'}`}
            data-testid="z1-occupancy"
          >
            {occupancy.zone_id} occupancy {occupancy.last_known}/{occupancy.capacity} · Seen now: {occupancy.confirmed}
            {' · '}Exit not confirmed: {occupancy.unresolved_exit} · Free: {occupancy.available}
            {' · '}Confirmed downstream: {occupancy.downstream_confirmed}
            {occupancy.message ? ` · ${occupancy.message}` : ''}
          </div>
        )}

        {!analyzing && report && (
          <div className="text-xs text-slate-600 flex flex-wrap items-center gap-3" data-testid="analysis-status-summary">
            <span className="font-semibold text-slate-900">
              {report.status === 'PARTIAL' ? 'Analysis Stopped' : 'Analysis Completed'}
            </span>
            <span>· {report.report_id}</span>
            {report.ai_details?.percent_processed != null && (
              <span>· Processed: {Math.round(report.ai_details.percent_processed)}% ({formatVideoClock(report.ai_details.last_processed_timestamp_s ?? report.video_metadata?.duration_s)})</span>
            )}
          </div>
        )}

        {(() => {
          const sourceRows = analyzing ? liveTrackingRows : (report?.tracking_rows || [])
          const distinctZones = Array.from(new Set(sourceRows.map((r) => r['Current Zone']).filter(Boolean)))
          const distinctProc = Array.from(new Set(sourceRows.map((r) => r['Process Status']).filter(Boolean)))
          const distinctTrk = Array.from(new Set(sourceRows.map((r) => r['Tracking Status']).filter(Boolean)))
          const clientFiltered = filterAndSortTrackingRows(sourceRows, appliedFilters)
          const useServer = !analyzing && serverRecords && Array.isArray(serverRecords.rows)
          const totalRows = useServer ? serverRecords.total : clientFiltered.length
          const totalPages = useServer ? serverRecords.pages : Math.max(1, Math.ceil(totalRows / tablePageSize))
          const safePage = Math.min(tablePage, totalPages)
          const pagedRows = useServer
            ? serverRecords.rows
            : clientFiltered.slice((safePage - 1) * tablePageSize, safePage * tablePageSize)

          return (
            <>
              <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-8 gap-2 p-3 rounded border border-slate-200 bg-slate-50 text-xs" data-testid="video-tracking-filters">
                <input
                  type="text"
                  aria-label="Filter Batch ID"
                  placeholder="Batch ID..."
                  value={draftFilters.batchId}
                  onChange={(e) => setDraftFilters((prev) => ({ ...prev, batchId: e.target.value }))}
                  className="px-2 py-1.5 rounded border border-slate-300 bg-white"
                />
                <input
                  type="text"
                  aria-label="Filter Basket ID"
                  placeholder="Basket ID..."
                  value={draftFilters.basketId}
                  onChange={(e) => setDraftFilters((prev) => ({ ...prev, basketId: e.target.value }))}
                  className="px-2 py-1.5 rounded border border-slate-300 bg-white"
                />
                <select
                  aria-label="Filter Zone"
                  value={draftFilters.zone}
                  onChange={(e) => setDraftFilters((prev) => ({ ...prev, zone: e.target.value }))}
                  className="px-2 py-1.5 rounded border border-slate-300 bg-white"
                >
                  <option value="all">All Zones</option>
                  {distinctZones.map((z) => <option key={z} value={z}>{z}</option>)}
                </select>
                <select
                  aria-label="Filter Process"
                  value={draftFilters.processStatus}
                  onChange={(e) => setDraftFilters((prev) => ({ ...prev, processStatus: e.target.value }))}
                  className="px-2 py-1.5 rounded border border-slate-300 bg-white"
                >
                  <option value="all">All Process</option>
                  {distinctProc.map((p) => <option key={p} value={p}>{p}</option>)}
                </select>
                <select
                  aria-label="Filter Tracking"
                  value={draftFilters.trackingStatus}
                  onChange={(e) => setDraftFilters((prev) => ({ ...prev, trackingStatus: e.target.value }))}
                  className="px-2 py-1.5 rounded border border-slate-300 bg-white"
                >
                  <option value="all">All Tracking</option>
                  {distinctTrk.map((t) => <option key={t} value={t}>{t}</option>)}
                </select>
                <select
                  aria-label="Filter Visit Status"
                  value={draftFilters.visitStatus}
                  onChange={(e) => setDraftFilters((prev) => ({ ...prev, visitStatus: e.target.value }))}
                  className="px-2 py-1.5 rounded border border-slate-300 bg-white"
                >
                  <option value="all">All Visits</option>
                  <option value="open">In Progress</option>
                  <option value="closed">Completed</option>
                </select>
                <select
                  aria-label="Sort Column"
                  value={draftFilters.sort}
                  onChange={(e) => setDraftFilters((prev) => ({ ...prev, sort: e.target.value }))}
                  className="px-2 py-1.5 rounded border border-slate-300 bg-white"
                >
                  <option value="Entry Time">Sort: Entry Time</option>
                  <option value="Batch ID">Sort: Batch ID</option>
                  <option value="Basket ID">Sort: Basket ID</option>
                  <option value="Current Zone">Sort: Zone</option>
                  <option value="Actual Time / Duration">Sort: Duration</option>
                  <option value="Process Status">Sort: Process</option>
                  <option value="Tracking Status">Sort: Tracking</option>
                </select>
                <div className="flex gap-1">
                  <select
                    aria-label="Sort Direction"
                    value={draftFilters.direction}
                    onChange={(e) => setDraftFilters((prev) => ({ ...prev, direction: e.target.value }))}
                    className="px-2 py-1.5 rounded border border-slate-300 bg-white flex-1"
                  >
                    <option value="desc">Desc</option>
                    <option value="asc">Asc</option>
                  </select>
                </div>
                <div className="col-span-2 md:col-span-4 lg:col-span-8 flex flex-wrap items-center justify-between gap-2 pt-1">
                  <div className="flex gap-2">
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => { setAppliedFilters({ ...draftFilters }); setTablePage(1) }}
                    >
                      Apply Filters
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      onClick={() => {
                        setDraftFilters(DEFAULT_TRACKING_FILTERS)
                        setAppliedFilters(DEFAULT_TRACKING_FILTERS)
                        setTablePage(1)
                      }}
                    >
                      Reset Filters
                    </button>
                  </div>
                  <div className="flex items-center gap-2 text-slate-600" data-testid="video-tracking-pagination">
                    <span>Showing {pagedRows.length} of {totalRows} records</span>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      disabled={safePage <= 1}
                      onClick={() => setTablePage((p) => Math.max(1, p - 1))}
                    >
                      Prev
                    </button>
                    <span>Page {safePage} / {totalPages}</span>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      disabled={safePage >= totalPages}
                      onClick={() => setTablePage((p) => Math.min(totalPages, p + 1))}
                    >
                      Next
                    </button>
                  </div>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-xs border-collapse" data-testid="video-tracking-table">
                  <thead>
                    <tr className="border-b border-orange-200 bg-orange-50 text-left text-orange-950">
                      {[
                        'Batch ID', 'Basket ID', 'Camera', 'Current Zone', 'Entry Time',
                        'Exit Time', 'Actual Time / Duration', 'Duration Limit',
                        'Process Status', 'Tracking Status',
                        'Slot', 'Occupancy', 'Identity Status', 'Exit Status',
                      ].map((col) => (
                        <th key={col} className="py-2 px-2 font-semibold whitespace-nowrap">{col}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {pagedRows.length === 0 ? (
                      <tr>
                        <td colSpan={14} className="py-4 px-2 text-center text-slate-500">
                          {sourceRows.length === 0
                            ? (analyzing ? 'Waiting for confirmed Tank 1 Batch/Basket entry...' : 'No Batch/Basket movements recorded yet. Upload a video, draw tank zones, and start analysis.')
                            : 'No records match the selected filters.'}
                        </td>
                      </tr>
                    ) : (
                      pagedRows.map((row, rIdx) => (
                        <tr key={`${row['Basket ID']}-${row['Entry Time']}-${rIdx}`} className="border-b border-slate-100 hover:bg-orange-50/40">
                          <td className="py-1.5 px-2 whitespace-nowrap">
                            {report ? (
                              <button
                                type="button"
                                className="text-blue-700 font-medium hover:underline"
                                onClick={() => setDetailSelection({ kind: 'batch', id: row['Batch ID'] })}
                              >
                                {row['Batch ID']}
                              </button>
                            ) : (
                              <span className="text-blue-700 font-medium">{row['Batch ID']}</span>
                            )}
                          </td>
                          <td className="py-1.5 px-2 whitespace-nowrap">
                            {report ? (
                              <button
                                type="button"
                                className="text-blue-700 font-medium hover:underline"
                                onClick={() => setDetailSelection({ kind: 'basket', id: row['Basket ID'] })}
                              >
                                {row['Basket ID']}
                              </button>
                            ) : (
                              <span className="text-blue-700 font-medium">{row['Basket ID']}</span>
                            )}
                          </td>
                          <td className="py-1.5 px-2 whitespace-nowrap">{row['Camera']}</td>
                          <td className="py-1.5 px-2 whitespace-nowrap">{row['Current Zone']}</td>
                          <td className="py-1.5 px-2 whitespace-nowrap">{row['Entry Time']}</td>
                          <td className="py-1.5 px-2 whitespace-nowrap">{row['Exit Time']}</td>
                          <td className="py-1.5 px-2 whitespace-nowrap">{row['Actual Time / Duration']}</td>
                          <td className="py-1.5 px-2 whitespace-nowrap">{row['Duration Limit']}</td>
                          <td className="py-1.5 px-2 whitespace-nowrap">{row['Process Status']}</td>
                          <td className="py-1.5 px-2 whitespace-nowrap">{row['Tracking Status']}</td>
                          {['Slot', 'Occupancy', 'Identity Status', 'Exit Status'].map((col) => (
                            <td key={col} className="py-1.5 px-2 whitespace-nowrap">{row[col] ?? '—'}</td>
                          ))}
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </>
          )
        })()}

        {diagnostics.length > 0 && (
          <details className="text-xs text-slate-700" data-testid="identity-diagnostics">
            <summary className="font-semibold cursor-pointer">Identity diagnostics ({diagnostics.length})</summary>
            {diagnostics.slice(-20).map((d, i) => (
              <div key={`${d.type}-${d.video_timestamp_s}-${i}`}>
                {formatVideoClock(d.video_timestamp_s)} · {DIAGNOSTIC_LABELS[d.type] || d.type}
                {d.basket_id ? ` · ${d.basket_id}` : ''} — {d.message}
              </div>
            ))}
          </details>
        )}

        {((analyzing ? liveUnregisteredEvents : report?.unregistered_review_events) || []).length > 0 && (
          <div className="p-3 rounded border border-amber-300 bg-amber-50 text-xs text-amber-900 space-y-1">
            <strong>Unregistered Non-First-Zone Detections (Operator Review Required):</strong>
            {((analyzing ? liveUnregisteredEvents : report?.unregistered_review_events) || []).map((ev, idx) => (
              <div key={idx}>
                Frame {ev.frame_index} ({formatVideoClock(ev.video_timestamp_s)}) · {ev.tank_name} ({ev.zone_id}) · {ev.class_name} ({ev.confidence}) — {ev.reason}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="va-panel va-history-panel">
        <div className="va-section-heading va-history-heading">
          <div>
            <div className="va-kicker">SAVED REPORTS</div>
            <h2>Video analysis report history</h2>
            <p>Only structured analysis reports are retained; original videos are never stored</p>
          </div>
          <div className="flex flex-wrap gap-2 items-center">
            <input
              type="search"
              placeholder="Search report ID..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="px-3 py-1.5 rounded border border-slate-300 text-sm"
            />
            <button
              type="button"
              className="va-refresh-button"
              onClick={() => loadReports(searchQuery, '')}
              disabled={reportsLoading}
            >
              <span>{reportsLoading ? '↻' : '⟳'}</span>
              {reportsLoading ? 'Loading...' : 'Refresh'}
            </button>
          </div>
        </div>

        {reportsError && <Banner kind="error">{reportsError}</Banner>}

        {reportsLoading && reports.length === 0 ? (
          <div className="va-history-empty">Loading saved reports...</div>
        ) : reports.length === 0 ? (
          <div className="va-history-empty">
            <strong>No saved video analysis reports yet</strong>
            <span>Run a memory-only video analysis above to generate a structured report.</span>
          </div>
        ) : (
          <div className="va-history-list">
            {reports.map((item) => (
              <div key={item.report_id} className="va-history-row">
                <div className="va-history-main">
                  <div className="va-history-file-icon">RPT</div>
                  <div className="va-history-details">
                    <strong>{item.report_id}</strong>
                    <span>{formatDateTime(item.generated_at)}</span>
                    <small>
                      Duration: {formatVideoClock(item.duration_s ?? 0)} · Detections: {item.total_detections ?? 0}
                    </small>
                  </div>
                </div>
                {item.report_available === false ? (
                  <div className="va-history-meta"><small>No report available</small></div>
                ) : (<>
                <div className="va-history-meta">
                  <span className="va-state-pill completed">
                    Report
                  </span>
                </div>
                <div className="flex gap-2">
                  <button type="button" className="va-report-button" onClick={() => openReport(item.report_id)}>
                    View report <span>→</span>
                  </button>
                </div>
                </>)}
              </div>
            ))}
          </div>
        )}
      </section>
      {modalReport && reportOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/50 flex items-center justify-center p-4"
          data-testid="video-full-report-modal"
        >
          <div className="bg-white rounded-xl shadow-2xl max-w-6xl w-full max-h-[90vh] overflow-y-auto p-6 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-3" data-testid="memory-video-report-preview">
              <div>
                <h2 className="text-xl font-bold text-slate-900">Report</h2>
                <div className="text-xs text-slate-600 mt-1 space-x-2">
                  <span className="font-semibold text-slate-800">{modalReport.report_id}</span>
                  <span>· Generated: {formatDateTime(modalReport.generated_at)}</span>
                  {modalReport.video_metadata?.filename && <span>· File: {modalReport.video_metadata.filename}</span>}
                  {modalReport.video_metadata?.duration_s != null && <span>· Duration: {formatVideoClock(modalReport.video_metadata.duration_s)}</span>}
                  {modalReport.ai_details?.percent_processed != null && (
                    <span>· Processed: {Math.round(modalReport.ai_details.percent_processed)}% ({formatVideoClock(modalReport.ai_details.last_processed_timestamp_s ?? modalReport.video_metadata?.duration_s)})</span>
                  )}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <a className="btn btn-primary" href={exportUrl(modalReport.report_id, 'pdf')} target="_blank" rel="noreferrer">
                  Download PDF
                </a>
                <a className="btn btn-ghost" href={exportUrl(modalReport.report_id, 'xlsx')} target="_blank" rel="noreferrer">
                  Download Excel
                </a>
                <a className="btn btn-ghost" href={exportUrl(modalReport.report_id, 'csv')} target="_blank" rel="noreferrer">
                  Download CSV
                </a>
                <button type="button" className="btn btn-ghost" onClick={closeReport}>
                  Close
                </button>
              </div>
            </div>

            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
              <div className="p-3 rounded bg-slate-50 border border-slate-200">
                <div className="text-slate-500">Batches</div>
                <div className="text-base font-bold text-slate-900">{(modalReport.batches || []).length}</div>
              </div>
              <div className="p-3 rounded bg-slate-50 border border-slate-200">
                <div className="text-slate-500">Baskets</div>
                <div className="text-base font-bold text-slate-900">{(modalReport.baskets || []).length}</div>
              </div>
              <div className="p-3 rounded bg-slate-50 border border-slate-200">
                <div className="text-slate-500">Total Detections</div>
                <div className="text-base font-bold text-slate-900">{modalReport.detection_summary?.total_detections ?? 0}</div>
              </div>
              <div className="p-3 rounded bg-slate-50 border border-slate-200">
                <div className="text-slate-500">Frames Processed</div>
                <div className="text-base font-bold text-slate-900">{modalReport.ai_details?.frames_analyzed ?? 0}</div>
              </div>
            </div>

            <div className="overflow-x-auto">
              <div className="text-xs font-semibold text-slate-700 pb-1">
                Batch occupancy · {batchOccupancy(modalReport.tracking_rows).join(' · ')}
              </div>
              <table className="w-full text-xs border-collapse" data-testid="report-tracking-table">
                <thead>
                  <tr className="border-b border-orange-200 bg-orange-50 text-left text-orange-950">
                    {[
                      'Batch ID', 'Basket ID', 'Camera', 'Current Zone', 'Entry Time',
                      'Exit Time', 'Actual Time / Duration', 'Duration Limit',
                      'Process Status', 'Tracking Status',
                    ].map((col) => (
                      <th key={col} className="py-2 px-2 font-semibold whitespace-nowrap">{col}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {filterAndSortTrackingRows(modalReport.tracking_rows || [], appliedFilters).length === 0 ? (
                    <tr>
                      <td colSpan={10} className="py-4 px-2 text-center text-slate-500">
                        No Batch/Basket records in this report.
                      </td>
                    </tr>
                  ) : (
                    filterAndSortTrackingRows(modalReport.tracking_rows || [], appliedFilters).map((row, rIdx) => (
                      <tr key={`rpt-${row['Basket ID']}-${rIdx}`} className="border-b border-slate-100 hover:bg-orange-50/40">
                        <td className="py-1.5 px-2 whitespace-nowrap">
                          <button
                            type="button"
                            className="text-blue-700 font-medium hover:underline"
                            onClick={() => setDetailSelection({ kind: 'batch', id: row['Batch ID'] })}
                          >
                            {row['Batch ID']}
                          </button>
                        </td>
                        <td className="py-1.5 px-2 whitespace-nowrap">
                          <button
                            type="button"
                            className="text-blue-700 font-medium hover:underline"
                            onClick={() => setDetailSelection({ kind: 'basket', id: row['Basket ID'] })}
                          >
                            {row['Basket ID']}
                          </button>
                        </td>
                        <td className="py-1.5 px-2 whitespace-nowrap">{row['Camera']}</td>
                        <td className="py-1.5 px-2 whitespace-nowrap">{row['Current Zone']}</td>
                        <td className="py-1.5 px-2 whitespace-nowrap">{row['Entry Time']}</td>
                        <td className="py-1.5 px-2 whitespace-nowrap">{row['Exit Time']}</td>
                        <td className="py-1.5 px-2 whitespace-nowrap">{row['Actual Time / Duration']}</td>
                        <td className="py-1.5 px-2 whitespace-nowrap">{row['Duration Limit']}</td>
                        <td className="py-1.5 px-2 whitespace-nowrap">{row['Process Status']}</td>
                        <td className="py-1.5 px-2 whitespace-nowrap">{row['Tracking Status']}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            {(() => {
              const historyRows = (modalReport.baskets || []).flatMap((b) =>
                (b.visits || []).map((v) => ({
                  batchId: v.batch_id || b.batch_id,
                  basketId: v.basket_id || b.basket_id,
                  zone: `${v.tank_name} (${v.zone_id})`,
                  entry: formatVideoClock(v.entry_timestamp_s),
                  exit: v.exit_timestamp_s != null ? formatVideoClock(v.exit_timestamp_s) : 'In Progress',
                  duration: v.duration_s != null ? formatVideoClock(v.duration_s) : 'In Progress',
                  limit: v.duration_limit_s != null ? formatVideoClock(v.duration_limit_s) : 'Not Set',
                  status: v.status,
                }))
              )
              if (historyRows.length === 0) return null
              return (
                <div className="space-y-2 pt-2 border-t border-slate-200" data-testid="report-movement-history">
                  <h3 className="text-sm font-semibold text-slate-900">Chronological Movement History</h3>
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs border-collapse">
                      <thead>
                        <tr className="border-b border-slate-200 bg-slate-50 text-left text-slate-700">
                          <th className="py-1.5 px-2 font-semibold">Batch ID</th>
                          <th className="py-1.5 px-2 font-semibold">Basket ID</th>
                          <th className="py-1.5 px-2 font-semibold">Zone</th>
                          <th className="py-1.5 px-2 font-semibold">Entry Time</th>
                          <th className="py-1.5 px-2 font-semibold">Exit Time</th>
                          <th className="py-1.5 px-2 font-semibold">Duration</th>
                          <th className="py-1.5 px-2 font-semibold">Duration Limit</th>
                          <th className="py-1.5 px-2 font-semibold">Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {historyRows.map((h, i) => (
                          <tr key={`mh-${h.basketId}-${i}`} className="border-b border-slate-100">
                            <td className="py-1 px-2 whitespace-nowrap">{h.batchId}</td>
                            <td className="py-1 px-2 whitespace-nowrap">{h.basketId}</td>
                            <td className="py-1 px-2 whitespace-nowrap">{h.zone}</td>
                            <td className="py-1 px-2 whitespace-nowrap">{h.entry}</td>
                            <td className="py-1 px-2 whitespace-nowrap">{h.exit}</td>
                            <td className="py-1 px-2 whitespace-nowrap">{h.duration}</td>
                            <td className="py-1 px-2 whitespace-nowrap">{h.limit}</td>
                            <td className="py-1 px-2 whitespace-nowrap">{h.status}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )
            })()}
          </div>
        </div>
      )}
      <VideoTrackingReportModal
        selection={detailSelection}
        report={modalReport}
        onClose={() => setDetailSelection(null)}
      />
    </div>
  )
}
