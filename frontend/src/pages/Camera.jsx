import { useEffect, useState } from 'react'
import { api } from '../api.jsx'
import Params, { useParams } from '../components/Params.jsx'
import SessionViewer from '../components/SessionViewer.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'

const cameraIds = Array.from({ length: 5 }, (_, i) => `CAM-${String(i + 1).padStart(2, '0')}`)

export default function Camera() {
  const [cameras, setCameras] = useState([])
  const [selectedCam, setSelectedCam] = useState('CAM-01')

  const [status, setStatus] = useState(null)
  const [session, setSession] = useState(null)
  const [p, setP] = useParams()
  const [refreshKey, setRefreshKey] = useState(Date.now())
  const [testBusy, setTestBusy] = useState(false)

  async function loadCameras() {
    const rows = await api('/api/cameras')
    setCameras(rows)
  }

  useEffect(() => {
    loadCameras().catch(e => setStatus({ kind: 'error', text: e.message }))
    const timer = setInterval(() => setRefreshKey(Date.now()), 5000)
    return () => clearInterval(timer)
  }, [])

  useEffect(() => {
    let cancelled = false
    setSession(null)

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
        subtitle="Monitor camera snapshots, select a camera and start live impregnation analysis."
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

            return (
              <button
                type="button"
                key={id}
                onClick={() => setSelectedCam(id)}
                aria-pressed={selected}
                className={`live-camera-tile ${selected ? 'is-selected' : ''}`}
              >
                <div className="live-camera-top">
                  <div className="live-camera-name">
                    <span className="live-camera-number">{String(index + 1).padStart(2, '0')}</span>
                    <span>
                      <strong>{cam?.name || id}</strong>
                      <small>{id}</small>
                    </span>
                  </div>
                  <span className={`live-camera-status ${configured ? 'is-configured' : 'is-unconfigured'}`}>
                    <span className="live-status-dot" />
                    {configured ? 'CONFIGURED' : 'NOT CONFIGURED'}
                  </span>
                </div>

                <div className="live-camera-preview">
                  {configured ? (
                    <img
                      key={`${id}-${refreshKey}`}
                      src={`/api/cameras/${id}/snapshot?refresh=${refreshKey}`}
                      alt={`${id} camera snapshot`}
                      className="live-camera-image"
                      onError={e => {
                        e.currentTarget.style.display = 'none'
                        const fallback = e.currentTarget.parentElement?.querySelector('[data-live-fallback]')
                        if (fallback) fallback.style.display = 'flex'
                      }}
                      onLoad={e => {
                        const fallback = e.currentTarget.parentElement?.querySelector('[data-live-fallback]')
                        if (fallback) fallback.style.display = 'none'
                      }}
                    />
                  ) : null}

                  <div data-live-fallback className="live-camera-fallback">
                    <span className="live-camera-placeholder-icon">CAM</span>
                    <strong>{configured ? 'Preview unavailable' : 'No camera source'}</strong>
                    <small>{configured ? 'Check camera connection' : 'Camera IP not configured'}</small>
                  </div>

                  <span className="live-preview-channel">{id}</span>
                  {selected && <span className="live-preview-selected">SELECTED</span>}
                </div>

                <div className="live-camera-footer">
                  <span>{selected ? 'Selected for analysis' : 'Choose this camera'}</span>
                  <span className="live-camera-action">{selected ? 'ACTIVE SELECTION' : 'SELECT CAMERA \u2192'}</span>
                </div>
              </button>
            )
          })}
        </div>

        <p className="live-preview-note">
          Camera previews refresh periodically using snapshots. This is not continuous video playback.
          A configured URL does not confirm an active connection.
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



