import StreamImg from '../StreamImg.jsx'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Maximize2, Minimize2 } from 'lucide-react'
import { api, CAMERA_REQUEST_TIMEOUT_MS, createPollRunner, useLive } from '../api.jsx'
import { useLiveMonitoringState } from '../liveMonitoringState.jsx'
import Params, { useParams } from '../components/Params.jsx'
import SessionViewer from '../components/SessionViewer.jsx'
import LiveZoneOverlay from '../components/LiveZoneOverlay.jsx'
import GlobalLiveDashboard from '../components/GlobalLiveDashboard.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'

const ZONE_POLL_MS = 5000

/* ---- one camera tile: independent stream + independent zone overlay ---- */
function CameraTile({ id, index, cam, selected, onSelect, expanded, setExpanded, preview, setPreviewStatuses,
                      streamVersion, retryPreview, retryAttempts, retryTimers, test, start, activeSession,
                      tileZones, setTileZones, setStatus, subscribeZoneConfig }) {
  const imgRef = useRef(null)
  const zonePollerRef = useRef(null)
  const zoneErrorRef = useRef(false)

  useEffect(() => {
    let running = true
    const poller = createPollRunner(
      signal => api(`/api/global-live/cameras/${id}/zones`, { signal }),
      data => {
        if (!running) return
        setTileZones(previous => ({
          ...previous,
          [id]: (data.zones || []).filter(zone => zone.points && zone.points.length >= 3),
        }))
        if (zoneErrorRef.current) {
          zoneErrorRef.current = false
          setStatus(previous => previous?.text?.startsWith(`Could not refresh zones for ${id}:`) ? null : previous)
        }
      },
      error => {
        if (running && !zoneErrorRef.current) {
          zoneErrorRef.current = true
          setStatus({ kind: 'error', text: `Could not refresh zones for ${id}: ${error.message}` })
        }
      },
    )
    zonePollerRef.current = poller
    poller.run()
    const timer = setInterval(poller.run, ZONE_POLL_MS)
    return () => {
      running = false
      clearInterval(timer)
      poller.cancel()
      if (zonePollerRef.current === poller) zonePollerRef.current = null
    }
  }, [id, setStatus, setTileZones])

  useEffect(() => {
    return subscribeZoneConfig('zone_config', (m) => {
      if (m.camera_id === id) {
        zonePollerRef.current?.run()
      }
    })
  }, [id, subscribeZoneConfig])

  const configured = Boolean(cam?.connection_configured ?? cam?.rtsp_configured)
  const previewMessage = preview.error || ({
    CONFIGURED: 'Configuration is saved; waiting for the first live frame.',
    CONNECTING: 'Opening an independent camera connection...',
    ONLINE: 'Receiving live frames.',
    RECONNECTING: 'Connection interrupted; retrying automatically.',
    OFFLINE: 'No live frames are currently available.',
    ERROR: 'The camera configuration or stream could not be opened.'
  }[preview.status] || 'Waiting for camera status.')

  return (
    <article
      key={id}
      className={`live-camera-card${expanded ? ' is-expanded' : ''}`}
      role={expanded ? 'dialog' : undefined}
      aria-modal={expanded ? 'true' : undefined}
      aria-labelledby={expanded ? `live-camera-title-${id}` : undefined}
    >
      <button
        type="button"
        onClick={() => onSelect(id)}
        aria-pressed={selected}
        className={`live-camera-tile ${selected ? 'is-selected' : ''}`}
      >
        <div className="live-camera-top">
          <div className="live-camera-name">
            <span className="live-camera-number">{String(index + 1).padStart(2, '0')}</span>
            <span>
              <strong id={`live-camera-title-${id}`}>{cam?.name || id}</strong>
              <small>{id}</small>
            </span>
          </div>
          <span className={`live-camera-status is-${preview.status.toLowerCase()}`}>
            <span className="live-status-dot" />
            {preview.status}
          </span>
        </div>

        <div className="live-camera-preview">
          {configured ? (
            <StreamImg
              ref={imgRef}
              key={`${id}-${streamVersion[id] || 0}`}
              src={`/api/cameras/${id}/stream`}
              alt={`${id} live camera preview`}
              className="live-camera-image"
              onError={() => retryPreview(id)}
              onLoad={() => {
                retryAttempts.current[id] = 0
                setPreviewStatuses((previous) => ({
                  ...previous,
                  [id]: { ...previous[id], camera_id: id, status: 'ONLINE', error: null }
                }))
              }}
            />
          ) : null}

          <LiveZoneOverlay imageRef={imgRef} zones={tileZones[id] || []} />

          <div
            className="live-camera-fallback"
            style={{ display: preview.status === 'ONLINE' ? 'none' : 'flex' }}
          >
            <span className="live-camera-placeholder-icon">CAM</span>
            <strong>{configured ? preview.status : 'Camera offline'}</strong>
            <small>{previewMessage}</small>
          </div>

          <span className="live-preview-channel">{id}</span>
          {selected && <span className="live-preview-selected">SELECTED</span>}
          {tileZones[id]?.length && (
            <span className="live-preview-zones">
              {tileZones[id].map((z) => z.zone_id).join(', ')} saved
            </span>
          )}
        </div>

        <div className="live-camera-footer">
          <span>{selected ? 'Selected for analysis' : 'Choose this camera'}</span>
          <span className="live-camera-action">{selected ? 'ACTIVE SELECTION' : 'SELECT CAMERA \u2192'}</span>
        </div>
      </button>
      <button
        type="button"
        className="live-camera-expand-button"
        title={expanded ? 'Close expanded camera view' : 'Expand Camera'}
        aria-label={expanded ? `Close expanded view for ${cam?.name || id}` : `Expand ${cam?.name || id} camera`}
        onClick={event => {
          event.stopPropagation()
          setExpanded(current => current === id ? null : id)
        }}
      >
        {expanded ? <Minimize2 size={20} aria-hidden="true" /> : <Maximize2 size={20} aria-hidden="true" />}
      </button>
    </article>
  )
}

export default function Camera() {
  const { cameraState, updateCameraState } = useLiveMonitoringState()
  const { cameras, selectedCam, session, previewStatuses, tileZones } = cameraState
  const setCameras = useCallback(value => updateCameraState('cameras', value), [updateCameraState])
  const setSelectedCam = useCallback(value => updateCameraState('selectedCam', value), [updateCameraState])
  const setSession = useCallback(value => updateCameraState('session', value), [updateCameraState])
  const setPreviewStatuses = useCallback(value => updateCameraState('previewStatuses', value), [updateCameraState])
  const setTileZones = useCallback(value => updateCameraState('tileZones', value), [updateCameraState])
  const [status, setStatus] = useState(null)
  const [p, setP] = useParams()
  const [streamVersion, setStreamVersion] = useState({})
  const [expandedCameraId, setExpandedCameraId] = useState(null)
  const [testBusy, setTestBusy] = useState(false)
  const retryTimers = useRef({})
  const retryAttempts = useRef({})
  const sessionCameraId = useRef(selectedCam)
  const cameraIds = cameras.map(camera => camera.id)
  const { subscribe: subscribeLive } = useLive()

  async function loadCameras() {
    const rows = await api('/api/cameras')
    setCameras(rows)
    setSelectedCam(current => rows.some(camera => camera.id === current) ? current : (rows[0]?.id || ''))
  }

  useEffect(() => {
    loadCameras().catch(e => setStatus({ kind: 'error', text: e.message }))
    return () => {
      Object.values(retryTimers.current).forEach(clearTimeout)
      retryTimers.current = {}
    }
  }, [])

  useEffect(() => {
    if (!expandedCameraId) return undefined

    const handleKeyDown = event => {
      if (event.key === 'Escape') setExpandedCameraId(null)
    }
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    document.addEventListener('keydown', handleKeyDown)

    return () => {
      document.body.style.overflow = previousOverflow
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [expandedCameraId])

  useEffect(() => {
    let active = true
    let polling = false

    async function refreshPreviewStatuses() {
      if (polling) return
      polling = true
      try {
        const results = await Promise.all(cameraIds.map(async id => {
          const camera = cameras.find(item => item.id === id)
          const configured = Boolean(camera?.connection_configured ?? camera?.rtsp_configured)
          if (!configured) {
            return [id, { camera_id: id, status: 'OFFLINE', error: 'Camera is not configured' }]
          }
          try {
            return [id, await api(`/api/cameras/${id}/live-status`)]
          } catch (error) {
            return [id, { camera_id: id, status: 'OFFLINE', error: error.message }]
          }
        }))
        if (active) {
          results.forEach(([id, preview]) => {
            if (preview.status === 'ONLINE') {
              retryAttempts.current[id] = 0
              clearTimeout(retryTimers.current[id])
              delete retryTimers.current[id]
            } else if (preview.status === 'ERROR') {
              clearTimeout(retryTimers.current[id])
              delete retryTimers.current[id]
            }
          })
          setPreviewStatuses(previous => ({ ...previous, ...Object.fromEntries(results) }))
        }
      } finally {
        polling = false
      }
    }

    refreshPreviewStatuses()
    const timer = setInterval(refreshPreviewStatuses, 2000)
    return () => {
      active = false
      clearInterval(timer)
    }
  }, [cameras])

  function retryPreview(id, error = 'Stream connection interrupted') {
    if (previewStatuses[id]?.status === 'ERROR') return
    setPreviewStatuses(previous => ({
      ...previous,
      [id]: { ...previous[id], camera_id: id, status: 'RECONNECTING', error }
    }))
    if (retryTimers.current[id]) return
    const attempts = retryAttempts.current[id] || 0
    const delay = Math.min(1000 * (2 ** attempts), 15000)
    retryAttempts.current[id] = Math.min(attempts + 1, 4)
    retryTimers.current[id] = setTimeout(() => {
      delete retryTimers.current[id]
      setStreamVersion(previous => ({ ...previous, [id]: (previous[id] || 0) + 1 }))
    }, delay)
  }

  useEffect(() => {
    let cancelled = false
    if (sessionCameraId.current !== selectedCam) {
      sessionCameraId.current = selectedCam
      setSession(null)
    }
    if (!selectedCam) return () => { cancelled = true }

    api('/api/sessions')
      .then(rows => {
        const active = rows.find(x =>
          x.kind === 'live' &&
          x.camera_id === selectedCam &&
          ['RUNNING', 'PAUSED', 'DISCONNECTED'].includes(x.state)
        )
        if (!active) {
          if (!cancelled) setSession(null)
          return
        }
        return api(`/api/sessions/${active.id}`).then(detail => {
          if (!cancelled) setSession(detail)
        })
      })
      .catch(e => {
        if (!cancelled) setStatus({ kind: 'error', text: e.message })
      })

    return () => { cancelled = true }
  }, [selectedCam, setSession])


  const test = async () => {
    setTestBusy(true)
    setStatus({ kind: 'info', text: `Testing ${selectedCam} connection...` })
    try {
      const result = await api(`/api/cameras/${selectedCam}/test`, {
        method: 'POST',
        timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
      })
      setStatus({
        kind: 'ok',
        text: `${selectedCam}: Connection verified - ${result.width} x ${result.height}.`
      })
    } catch (e) {
      setStatus({ kind: 'error', text: `${selectedCam}: Connection failed - ${e.message}` })
    } finally {
      setTestBusy(false)
    }
  }

  const start = async () => {
    try {
      const created = await api('/api/sessions', {
        json: { kind: 'live', camera_id: selectedCam, ...p }
      })
      setSession(created)
      setStatus({ kind: 'ok', text: `Live analysis started for ${selectedCam}.` })
    } catch (e) {
      setStatus({ kind: 'error', text: e.message })
    }
  }

  const selectedCamera = cameras.find(c => c.id === selectedCam)
  const configuredCount = cameras.filter(c => c.connection_configured ?? c.rtsp_configured).length
  const selectedConfigured = Boolean(selectedCamera?.connection_configured ?? selectedCamera?.rtsp_configured)
  const activeSession = session && !['COMPLETED', 'STOPPED', 'FAILED'].includes(session.state)

  return (
    <div id="rcpl-live-monitor-typography" className="live-monitor-page space-y-5">
      <PageHeader
        title="Live Monitoring"
        subtitle="View camera live streams, select a camera and start live impregnation analysis. Saved zone polygons are overlaid on each camera&rsquo;s live frame automatically."
      />
      <a href="#global-live-dashboard" className="btn btn-ghost inline-flex">
        Open Global LIVE AI dashboard
      </a>

      <div className="live-monitor-summary">
        <div className="live-summary-card">
          <span className="live-summary-label">TOTAL CAMERAS</span>
          <strong>{cameraIds.length}</strong>
          <span className="live-summary-caption">Available camera slots</span>
        </div>
        <div className="live-summary-card">
          <span className="live-summary-label">URL CONFIGURED</span>
          <strong>{configuredCount}</strong>
          <span className="live-summary-caption">Camera sources configured</span>
        </div>
        <div className="live-summary-card live-summary-selected">
          <span className="live-summary-label">SELECTED CAMERA</span>
          <strong>{selectedCam}</strong>
          <span className="live-summary-caption">{selectedCamera?.name || 'Ready for selection'}</span>
        </div>
      </div>

      {status && <Banner kind={status.kind}>{status.text}</Banner>}

      <section className="live-section">
        <div className="live-section-heading">
          <div>
            <h2>Camera Monitoring</h2>
            <p>Select a camera tile to configure or start its analysis. Zone polygons saved in Zone Setup
               are overlaid on the matching live frame for every configured camera.</p>
          </div>
          <span className="live-grid-count">{cameraIds.length} CHANNELS</span>
        </div>

        <div className="live-camera-grid">
          {cameraIds.map((id, index) => {
            const cam = cameras.find(c => c.id === id)
            const selected = selectedCam === id
            const preview = previewStatuses[id] || {
              status: Boolean(cam?.connection_configured ?? cam?.rtsp_configured) ? 'CONFIGURED' : 'OFFLINE',
              error: Boolean(cam?.connection_configured ?? cam?.rtsp_configured) ? null : 'Camera is not configured'
            }
            const expanded = expandedCameraId === id

            return (
              <CameraTile
                key={id}
                id={id}
                index={index}
                tileOrder={index + 1}
                cam={cam}
                selected={selected}
                onSelect={setSelectedCam}
                expanded={expandedCameraId === id}
                setExpanded={setExpandedCameraId}
                preview={preview}
                setPreviewStatuses={setPreviewStatuses}
                streamVersion={streamVersion}
                retryPreview={retryPreview}
                retryAttempts={retryAttempts}
                retryTimers={retryTimers}
                test={test}
                start={start}
                activeSession={activeSession}
                tileZones={tileZones}
                setTileZones={setTileZones}
                setStatus={setStatus}
                subscribeZoneConfig={subscribeLive}
              />
            )
          })}
        </div>
        {expandedCameraId && <div className="live-camera-modal-backdrop" aria-hidden="true" />}

        <p className="live-preview-note">
          Each configured camera uses its own continuous browser-compatible stream. ONLINE is shown only
          after the backend or browser receives a live frame. Zone overlays load from the saved backend
          configuration and refresh without restarting any camera stream.
        </p>
      </section>

      <section className="live-config-panel">
        <div className="live-config-heading">
          <div>
            <h2>Live Analysis Configuration</h2>
            <p>Manage the selected camera source and analysis session.</p>
          </div>
          <span className={`live-selected-chip ${selectedConfigured ? 'is-configured' : 'is-unconfigured'}`}>
            <span className="live-status-dot" />
            {selectedCam} / {selectedConfigured ? 'SOURCE CONFIGURED' : 'SOURCE NOT CONFIGURED'}
          </span>
        </div>

        <div className="live-config-body">
          <div className="live-config-camera">
            <span className="live-config-label">SELECTED CAMERA</span>
            <strong>{selectedCamera?.name || selectedCam}</strong>
            <span className="live-config-id">{selectedCam}</span>
            <p>Camera IP and ONVIF credentials are managed securely in Camera Management.</p>
          </div>

          <div className="live-config-controls">
            <div className="live-config-source-info">
              <span className="live-config-label">CAMERA CONNECTION</span>
              <strong>{selectedConfigured ? 'IP / ONVIF CONFIGURED' : 'NOT CONFIGURED'}</strong>
              <p>
                {selectedConfigured
                  ? 'Connection details are securely stored. Use Test Connection to verify the camera.'
                  : 'Configure the camera IP address, username and password in Camera Management first.'}
              </p>
            </div>

            <div className="live-action-row">
              <button
                className="btn btn-ghost live-action-button"
                disabled={!selectedConfigured || testBusy}
                onClick={test}
              >
                {testBusy ? 'Testing...' : 'Test Connection'}
              </button>
              <button
                className="btn btn-primary live-action-button live-start-button"
                disabled={!selectedConfigured || activeSession}
                onClick={start}
              >
                {activeSession ? 'Session Already Active' : `Start Analysis - ${selectedCam}`}
              </button>
            </div>
          </div>
        </div>
      </section>

      <section className="live-params-section">
        <Params p={p} setP={setP} />
      </section>

      <section className="live-session-section">
        {session
          ? <SessionViewer session={session} onChange={setSession} />
          : <Banner kind="info"><span className="live-session-info-banner">
              Select a configured camera and start analysis to view its annotated analysis stream.
              Existing session and batch tracking behavior is retained.</span>
            </Banner>
        }
      </section>
      <GlobalLiveDashboard />
    </div>
  )
}
