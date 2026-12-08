import { useEffect, useRef, useState } from 'react'
import { Maximize2, Minimize2 } from 'lucide-react'
import { api } from '../api.jsx'
import Params, { useParams } from '../components/Params.jsx'
import SessionViewer from '../components/SessionViewer.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'

export default function Camera() {
  const [cameras, setCameras] = useState([])
  const [selectedCam, setSelectedCam] = useState('')

  const [status, setStatus] = useState(null)
  const [session, setSession] = useState(null)
  const [p, setP] = useParams()
  const [previewStatuses, setPreviewStatuses] = useState({})
  const [streamVersion, setStreamVersion] = useState({})
  const [expandedCameraId, setExpandedCameraId] = useState(null)
  const [testBusy, setTestBusy] = useState(false)
  const retryTimers = useRef({})
  const retryAttempts = useRef({})
  const cameraIds = cameras.map(camera => camera.id)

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
    setSession(null)
    if (!selectedCam) return () => { cancelled = true }

    api('/api/sessions')
      .then(rows => {
        const active = rows.find(x =>
          x.kind === 'live' &&
          x.camera_id === selectedCam &&
          ['RUNNING', 'PAUSED', 'DISCONNECTED'].includes(x.state)
        )
        if (active) {
          return api(`/api/sessions/${active.id}`).then(detail => {
            if (!cancelled) setSession(detail)
          })
        }
      })
      .catch(e => {
        if (!cancelled) setStatus({ kind: 'error', text: e.message })
      })

    return () => { cancelled = true }
  }, [selectedCam])


  const test = async () => {
    setTestBusy(true)
    setStatus({ kind: 'info', text: `Testing ${selectedCam} connection...` })
    try {
      const result = await api(`/api/cameras/${selectedCam}/test`, { method: 'POST' })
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
        subtitle="View camera live streams, select a camera and start live impregnation analysis."
      />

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
            <p>Select a camera tile to configure or start its analysis.</p>
          </div>
          <span className="live-grid-count">{cameraIds.length} CHANNELS</span>
        </div>

        <div className="live-camera-grid">
          {cameraIds.map((id, index) => {
            const cam = cameras.find(c => c.id === id)
            const selected = selectedCam === id
            const configured = Boolean(cam?.connection_configured ?? cam?.rtsp_configured)
            const preview = previewStatuses[id] || {
              status: configured ? 'CONFIGURED' : 'OFFLINE',
              error: configured ? null : 'Camera is not configured'
            }
            const previewMessage = preview.error || ({
              CONFIGURED: 'Configuration is saved; waiting for the first live frame.',
              CONNECTING: 'Opening an independent camera connection...',
              ONLINE: 'Receiving live frames.',
              RECONNECTING: 'Connection interrupted; retrying automatically.',
              OFFLINE: 'No live frames are currently available.',
              ERROR: 'The camera configuration or stream could not be opened.'
            }[preview.status] || 'Waiting for camera status.')
            const expanded = expandedCameraId === id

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
                  onClick={() => setSelectedCam(id)}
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
                      <img
                        key={`${id}-${streamVersion[id] || 0}`}
                        src={`/api/cameras/${id}/stream`}
                        alt={`${id} live camera preview`}
                        className="live-camera-image"
                        onError={() => retryPreview(id)}
                        onLoad={() => {
                          retryAttempts.current[id] = 0
                          setPreviewStatuses(previous => ({
                            ...previous,
                            [id]: { ...previous[id], camera_id: id, status: 'ONLINE', error: null }
                          }))
                        }}
                      />
                    ) : null}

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
                    setExpandedCameraId(current => current === id ? null : id)
                  }}
                >
                  {expanded ? <Minimize2 size={20} aria-hidden="true" /> : <Maximize2 size={20} aria-hidden="true" />}
                </button>
              </article>
            )
          })}
        </div>
        {expandedCameraId && <div className="live-camera-modal-backdrop" aria-hidden="true" />}

        <p className="live-preview-note">
          Each configured camera uses its own continuous browser-compatible stream. ONLINE is shown only
          after the backend or browser receives a live frame.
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
    </div>
  )
}



