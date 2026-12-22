import StreamImg from '../StreamImg.jsx'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Maximize2, Minimize2 } from 'lucide-react'
import { api, CAMERA_REQUEST_TIMEOUT_MS } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import { formatISTTime } from '../time.js'
import './CameraManagement.css'

export default function CameraManagement() {
  const [cameras, setCameras] = useState([])
  const [forms, setForms] = useState({})
  const [status, setStatus] = useState(null)
  const [testing, setTesting] = useState({})
  const [saving, setSaving] = useState({})
  const [clearing, setClearing] = useState({})
  const [testResults, setTestResults] = useState({})
  const [previewStatuses, setPreviewStatuses] = useState({})
  const [streamVersion, setStreamVersion] = useState({})
  const [expandedCameraId, setExpandedCameraId] = useState(null)
  const retryTimers = useRef({})
  const retryAttempts = useRef({})
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('all')
  const [loading, setLoading] = useState(true)
  const cameraIds = cameras.map(camera => camera.id)

  async function load() {
    const rows = await api('/api/cameras')
    setCameras(rows)
    setForms(old => {
      const next = { ...old }
      rows.forEach(cam => {
        next[cam.id] = {
          ...(next[cam.id] || {}),
          name: next[cam.id]?.name ?? cam.name ?? cam.id,
          ip_address: next[cam.id]?.ip_address ?? '',
          username: next[cam.id]?.username ?? '',
          password: '',
          onvif_port: next[cam.id]?.onvif_port ?? 80
        }
      })
      return next
    })
  }

  useEffect(() => {
    load()
      .catch(e => setStatus({ kind: 'error', text: e.message }))
      .finally(() => setLoading(false))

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
          const configured = !!(camera?.connection_configured ?? camera?.rtsp_configured)
          if (!configured) return [id, { camera_id: id, status: 'OFFLINE', error: 'Camera is not configured' }]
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

  function restartPreview(id) {
    setPreviewStatuses(previous => ({
      ...previous,
      [id]: { camera_id: id, status: 'CONNECTING', error: null }
    }))
    setStreamVersion(previous => ({ ...previous, [id]: (previous[id] || 0) + 1 }))
  }

  function retryPreview(id) {
    if (previewStatuses[id]?.status === 'ERROR') return
    setPreviewStatuses(previous => ({
      ...previous,
      [id]: { ...previous[id], camera_id: id, status: 'RECONNECTING', error: 'Stream connection interrupted' }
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

  function updateForm(id, field, value) {
    setForms(old => ({
      ...old,
      [id]: { ...(old[id] || {}), [field]: value }
    }))
  }

  async function save(id) {
    const form = forms[id] || {}
    if (!form.name?.trim()) {
      setStatus({ kind: 'error', text: `${id}: Camera name is required.` })
      return
    }

    setSaving(old => ({ ...old, [id]: true }))
    try {
      await api(`/api/cameras/${id}`, {
        method: 'PUT',
        json: {
          name: form.name.trim(),
          ip_address: form.ip_address?.trim() || null,
          username: form.username?.trim() || null,
          password: form.password || null,
          onvif_port: Number(form.onvif_port || 80)
        }
      })
      updateForm(id, 'password', '')
      setStatus({
        kind: 'ok',
        text: `${id}: Camera IP and ONVIF configuration saved securely.`
      })
      restartPreview(id)
      await load()
    } catch (e) {
      setStatus({ kind: 'error', text: `${id}: ${e.message}` })
    } finally {
      setSaving(old => ({ ...old, [id]: false }))
    }
  }

  async function clearConnection(id) {
    setClearing(old => ({ ...old, [id]: true }))
    try {
      await api(`/api/cameras/${id}`, {
        method: 'PUT',
        json: { clear_credentials: true }
      })
      setTestResults(old => ({ ...old, [id]: null }))
      setStatus({ kind: 'ok', text: `${id}: Camera connection credentials cleared.` })
      restartPreview(id)
      await load()
    } catch (e) {
      setStatus({ kind: 'error', text: `${id}: ${e.message}` })
    } finally {
      setClearing(old => ({ ...old, [id]: false }))
    }
  }

  async function test(id) {
    setTesting(old => ({ ...old, [id]: true }))
    setTestResults(old => ({
      ...old,
      [id]: { kind: 'info', text: 'Testing camera connection...' }
    }))

    try {
      const result = await api(`/api/cameras/${id}/test`, {
        method: 'POST',
        timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
      })
      setTestResults(old => ({
        ...old,
        [id]: {
          kind: 'ok',
          text: `Connection verified — ${result.width} × ${result.height}`,
          checkedAt: formatISTTime(new Date())
        }
      }))
    } catch (e) {
      setTestResults(old => ({
        ...old,
        [id]: { kind: 'error', text: `Connection failed: ${e.message}` }
      }))
    } finally {
      setTesting(old => ({ ...old, [id]: false }))
    }
  }

  const configuredCount = cameras.filter(c => c.connection_configured ?? c.rtsp_configured).length
  const testedCount = Object.values(testResults).filter(r => r?.kind === 'ok').length
  const filteredCameras = useMemo(() => {
    return cameraIds.filter(id => {
      const cam = cameras.find(c => c.id === id)
      const name = forms[id]?.name || cam?.name || id
      const matchesSearch = `${id} ${name}`.toLowerCase().includes(search.toLowerCase())
      const matchesFilter =
        filter === 'all' ||
        (filter === 'configured' && !!(cam?.connection_configured ?? cam?.rtsp_configured)) ||
        (filter === 'unconfigured' && !(cam?.connection_configured ?? cam?.rtsp_configured))
      return matchesSearch && matchesFilter
    })
  }, [cameras, forms, search, filter])

  return (
    <div className="camera-management-page">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / CONFIGURATION"
        title="Camera Management"
        subtitle="Manage camera identities, IP addresses, secure ONVIF credentials and verify camera connectivity."
      />

      {status && (
        <div className="cm-global-message">
          <Banner kind={status.kind}>{status.text}</Banner>
        </div>
      )}

      <section className="cm-overview" aria-label="Camera overview">
        <div className="cm-overview-heading">
          <div>
            <span className="cm-eyebrow">CAMERA INFRASTRUCTURE</span>
            <h2>Camera overview</h2>
            <p>Five configured camera slots for the impregnation monitoring area</p>
          </div>
          <div className="cm-total-chip">
            <span className="cm-total-dot" />
            {cameras.length || 5} camera slots
          </div>
        </div>

        <div className="cm-stats-grid">
          <article className="cm-stat-card cm-stat-total">
            <div className="cm-stat-top">
              <span className="cm-stat-label">TOTAL CAMERAS</span>
              <span className="cm-stat-symbol">CAM</span>
            </div>
            <strong>{cameras.length || 5}</strong>
            <span className="cm-stat-caption">Available camera slots</span>
          </article>

          <article className="cm-stat-card cm-stat-configured">
            <div className="cm-stat-top">
              <span className="cm-stat-label">CONFIGURED</span>
              <span className="cm-stat-symbol">CFG</span>
            </div>
            <strong>{configuredCount}</strong>
            <span className="cm-stat-caption">Camera connections configured</span>
          </article>

          <article className="cm-stat-card cm-stat-tested">
            <div className="cm-stat-top">
              <span className="cm-stat-label">VERIFIED THIS SESSION</span>
              <span className="cm-stat-symbol">CHK</span>
            </div>
            <strong>{testedCount}</strong>
            <span className="cm-stat-caption">Successful connection tests</span>
          </article>

          <article className="cm-stat-card cm-stat-pending">
            <div className="cm-stat-top">
              <span className="cm-stat-label">NOT CONFIGURED</span>
              <span className="cm-stat-symbol">SET</span>
            </div>
            <strong>{Math.max(0, 5 - configuredCount)}</strong>
            <span className="cm-stat-caption">Awaiting camera IP configuration</span>
          </article>
        </div>
      </section>

      <section className="cm-camera-section">
        <div className="cm-section-heading">
          <div>
            <span className="cm-eyebrow">DEVICE CONFIGURATION</span>
            <h2>Camera devices</h2>
            <p>Configure and test each camera independently</p>
          </div>
          <button
            type="button"
            className="cm-refresh-button"
            onClick={() => {
              setLoading(true)
              load()
                .then(() => setStatus({ kind: 'ok', text: 'Camera list refreshed.' }))
                .catch(e => setStatus({ kind: 'error', text: e.message }))
                .finally(() => setLoading(false))
            }}
            disabled={loading}
          >
            <span className={loading ? 'cm-spin' : ''}>↻</span>
            Refresh cameras
          </button>
        </div>

        <div className="cm-toolbar">
          <div className="cm-search-wrap">
            <span className="cm-search-icon">⌕</span>
            <input
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="Search camera name or ID..."
              aria-label="Search cameras"
            />
            {search && (
              <button type="button" onClick={() => setSearch('')} aria-label="Clear search">×</button>
            )}
          </div>

          <div className="cm-filter-group" aria-label="Filter cameras">
            {[
              ['all', 'All cameras'],
              ['configured', 'Configured'],
              ['unconfigured', 'Not configured']
            ].map(([value, label]) => (
              <button
                key={value}
                type="button"
                className={filter === value ? 'cm-filter-active' : ''}
                onClick={() => setFilter(value)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {loading && cameras.length === 0 ? (
          <div className="cm-empty-state">
            <span className="cm-loading-ring" />
            <strong>Loading camera configuration</strong>
            <p>Retrieving camera details from the server...</p>
          </div>
        ) : filteredCameras.length === 0 ? (
          <div className="cm-empty-state">
            <strong>No matching cameras</strong>
            <p>Try another search term or change the selected filter.</p>
            <button type="button" onClick={() => { setSearch(''); setFilter('all') }}>
              Clear filters
            </button>
          </div>
        ) : (
          <div className="cm-camera-grid">
            {filteredCameras.map(id => {
              const cam = cameras.find(c => c.id === id)
              const form = forms[id] || {}
              const result = testResults[id]
              const configured = !!(cam?.connection_configured ?? cam?.rtsp_configured)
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
              const isExpanded = expandedCameraId === id

              return (
                <article
                  key={id}
                  className={`cm-camera-card${isExpanded ? ' cm-camera-card-expanded' : ''}`}
                  role={isExpanded ? 'dialog' : undefined}
                  aria-modal={isExpanded ? 'true' : undefined}
                  aria-labelledby={isExpanded ? `cm-camera-title-${id}` : undefined}
                >
                  <div className="cm-card-header">
                    <div className="cm-camera-identity">
                      <div className="cm-camera-avatar">C</div>
                      <div>
                        <h3 id={`cm-camera-title-${id}`}>{form.name || id}</h3>
                        <span>{id} <span className="cm-identity-separator">/</span> Industrial camera</span>
                      </div>
                    </div>
                    <span className={`cm-status-pill cm-status-${preview.status.toLowerCase()}`}>
                      <i />
                      {preview.status}
                    </span>
                  </div>

                  <div className="cm-preview">
                    {configured ? (
                      <StreamImg
                        key={`${id}-${streamVersion[id] || 0}`}
                        src={`/api/cameras/${id}/stream`}
                        alt={`${id} live camera preview`}
                        onError={() => retryPreview(id)}
                      />
                    ) : null}

                    <div className={`cm-preview-fallback ${preview.status === 'ONLINE' ? 'cm-preview-online' : ''}`} role="status">
                      <span className="cm-preview-glyph">{preview.status === 'CONNECTING' ? '…' : '!'}</span>
                      <strong>{preview.status}</strong>
                      <span>{previewMessage}</span>
                    </div>

                    <span className="cm-preview-id">{id}</span>
                    <span className={`cm-stream-status cm-stream-${preview.status.toLowerCase()}`}>
                      <i />
                      {preview.status}
                    </span>
                    <span className="cm-preview-label">LIVE STREAM</span>
                    <button
                      type="button"
                      className="cm-preview-expand-button"
                      title={isExpanded ? 'Close expanded camera view' : 'Expand Camera'}
                      aria-label={isExpanded ? `Close expanded view for ${form.name || id}` : `Expand ${form.name || id} camera`}
                      onClick={event => {
                        event.stopPropagation()
                        setExpandedCameraId(current => current === id ? null : id)
                      }}
                    >
                      {isExpanded ? <Minimize2 size={20} aria-hidden="true" /> : <Maximize2 size={20} aria-hidden="true" />}
                    </button>
                  </div>

                  <div className="cm-card-body">
                    <div className="cm-field">
                      <label htmlFor={`cm-name-${id}`}>CAMERA DISPLAY NAME</label>
                      <input
                        id={`cm-name-${id}`}
                        value={form.name || ''}
                        onChange={e => updateForm(id, 'name', e.target.value)}
                        placeholder={`Impregnation Camera ${id.slice(-2)}`}
                      />
                    </div>

                    <div className="cm-field">
                      <label htmlFor={`cm-ip-${id}`}>CAMERA IP ADDRESS</label>
                      <input
                        id={`cm-ip-${id}`}
                        type="text"
                        autoComplete="off"
                        value={form.ip_address || ''}
                        onChange={e => updateForm(id, 'ip_address', e.target.value)}
                        placeholder="Example: 192.168.1.101"
                      />
                    </div>

                    <div className="cm-field">
                      <label htmlFor={`cm-username-${id}`}>CAMERA USERNAME</label>
                      <input
                        id={`cm-username-${id}`}
                        type="text"
                        autoComplete="off"
                        value={form.username || ''}
                        onChange={e => updateForm(id, 'username', e.target.value)}
                        placeholder="Enter camera username"
                      />
                    </div>

                    <div className="cm-field">
                      <label htmlFor={`cm-password-${id}`}>CAMERA PASSWORD</label>
                      <input
                        id={`cm-password-${id}`}
                        type="password"
                        autoComplete="new-password"
                        value={form.password || ''}
                        onChange={e => updateForm(id, 'password', e.target.value)}
                        placeholder="Enter password to save or update"
                      />
                      <p className="cm-field-help">
                        Password is encrypted before storage and is never displayed again. Leave blank to keep the saved password.
                      </p>
                    </div>

                    <div className="cm-field">
                      <label htmlFor={`cm-port-${id}`}>ONVIF PORT</label>
                      <input
                        id={`cm-port-${id}`}
                        type="number"
                        min="1"
                        max="65535"
                        value={form.onvif_port ?? 80}
                        onChange={e => updateForm(id, 'onvif_port', e.target.value)}
                        placeholder="80"
                      />
                    </div>

                    <div className="cm-action-row">
                      <button
                        type="button"
                        className="cm-button cm-button-primary"
                        onClick={() => save(id)}
                        disabled={!!saving[id] || !!clearing[id]}
                      >
                        {saving[id] ? 'Saving...' : 'Save configuration'}
                      </button>
                      <button
                        type="button"
                        className="cm-button cm-button-secondary"
                        onClick={() => test(id)}
                        disabled={!configured || !!testing[id] || !!saving[id]}
                      >
                        {testing[id] ? 'Testing...' : 'Test connection'}
                      </button>
                    </div>

                    <div className="cm-secondary-row">
                      <span className="cm-config-indicator">
                        <i className={configured ? 'cm-indicator-set' : ''} />
                        {configured ? 'IP and ONVIF details saved' : 'Setup required'}
                      </span>
                      <button
                        type="button"
                        className="cm-clear-button"
                        disabled={!configured || !!clearing[id] || !!saving[id]}
                        onClick={() => clearConnection(id)}
                      >
                        {clearing[id] ? 'Clearing...' : 'Clear camera credentials'}
                      </button>
                    </div>

                    {result && (
                      <div className={`cm-test-result cm-result-${result.kind}`}>
                        <span className="cm-result-indicator" />
                        <div>
                          <strong>
                            {result.kind === 'ok' ? 'Connection test successful' :
                              result.kind === 'error' ? 'Connection test failed' : 'Connection test in progress'}
                          </strong>
                          <p>{result.text}</p>
                          {result.checkedAt && <small>Verified at {result.checkedAt}</small>}
                        </div>
                      </div>
                    )}
                  </div>
                </article>
              )
            })}
          </div>
        )}
        {expandedCameraId && (
          <div
            className="cm-camera-modal-backdrop"
            aria-hidden="true"
          />
        )}
      </section>

      <section className="cm-information-panel">
        <div className="cm-info-icon">i</div>
        <div>
          <strong>Connection and preview information</strong>
          <p>
            Camera configuration stores the IP address and ONVIF connection details securely. Use Test Connection
            to verify ONVIF discovery, RTSP access and receipt of an actual camera frame. Each preview uses an
            independent browser-compatible MJPEG stream; ONLINE is shown only after a live frame arrives, and
            disconnected cameras retry without restarting the other previews.
          </p>
        </div>
      </section>
    </div>
  )
}
