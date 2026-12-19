import { useEffect, useRef, useState } from 'react'
import { api } from '../api.jsx'
import Params, { useParams } from '../components/Params.jsx'
import SessionViewer from '../components/SessionViewer.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import { formatIST } from '../time.js'
import './VideoAnalysis.css'

const MAX = 2 * 1024 ** 3

function putChunk(uid, offset, blob, onProg) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest()
    x.open('PUT', `/api/uploads/${uid}/chunk?offset=${offset}`)
    x.upload.onprogress = (e) => onProg(e.loaded)
    x.onload = () => (x.status === 200 ? resolve(JSON.parse(x.responseText).received) : reject({ status: x.status, body: x.responseText }))
    x.onerror = () => reject({ status: 0, body: 'network error' })
    x.send(blob)
  })
}

export default function VideoAnalysis() {
  const [uploads, setUploads] = useState([])
  const [uploadListError, setUploadListError] = useState(null)
  const [sel, setSel] = useState('')
  const [pct, setPct] = useState(null)
  const [msg, setMsg] = useState(null)
  const [drag, setDrag] = useState(false)
  const [session, setSession] = useState(null)
  const [history, setHistory] = useState([])
  const [historyLoading, setHistoryLoading] = useState(false)
  const [recordedAt, setRecordedAt] = useState('')
  const [p, setP] = useParams()
  const input = useRef()

  const refresh = async () => {
    try {
      const items = await api('/api/uploads')
      setUploads(items)
      setUploadListError(null)
    } catch (error) {
      setUploadListError(error.message)
      throw error
    }
  }

  const refreshHistory = async () => {
    setHistoryLoading(true)
    try {
      const items = await api('/api/sessions')
      setHistory(Array.isArray(items) ? items : [])
    } catch (e) {
      setMsg({ kind: 'error', text: `Could not load analysis history: ${e.message}` })
    } finally {
      setHistoryLoading(false)
    }
  }

  const openHistory = async (id) => {
    try {
      const item = await api(`/api/sessions/${id}`)
      setSession(item)
    } catch (e) {
      setMsg({ kind: 'error', text: `Could not open saved analysis: ${e.message}` })
    }
  }

  useEffect(() => {
    refresh().catch(() => {})
    refreshHistory()
  }, [])

  const upload = async (file) => {
    setMsg(null)
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.mp4')) return setMsg({ kind: 'error', text: 'Only .mp4 files are accepted.' })
    if (file.size > MAX) return setMsg({ kind: 'error', text: 'File is larger than the 2 GB limit.' })
    if (file.size === 0) return setMsg({ kind: 'error', text: 'File is empty.' })

    try {
      const init = await api('/api/uploads/init', { json: { filename: file.name, size: file.size } })
      let off = 0
      setPct(0)

      while (off < file.size) {
        const blob = file.slice(off, off + init.chunk_size)
        let tries = 0
        for (;;) {
          try {
            off = await putChunk(init.upload_id, off, blob, (l) => setPct(Math.min(99, ((off + l) / file.size) * 100)))
            break
          } catch (e) {
            if (++tries > 4) throw new Error(`Upload failed (${e.status}): ${e.body}`)
            const st = await api(`/api/uploads/${init.upload_id}/status`).catch(() => null)
            if (st && st.received_bytes !== off) {
              off = st.received_bytes
              break
            }
            await new Promise((r) => setTimeout(r, 1000 * tries))
          }
        }
      }

      await api(`/api/uploads/${init.upload_id}/complete`, { method: 'POST' })
      setPct(100)
      setMsg({ kind: 'ok', text: 'Upload complete and validated.' })
      setSel(init.upload_id)
      try {
        await refresh()
      } catch (refreshError) {
        setMsg({ kind: 'error', text: `Upload completed, but the video list could not be refreshed: ${refreshError.message}` })
      }
    } catch (e) {
      setMsg({ kind: 'error', text: e.message })
      setPct(null)
    }
  }

  const start = async () => {
    try {
      const created = await api('/api/sessions', {
        json: {
          kind: 'video',
          camera_id: 'CAM-01',
          upload_id: sel,
          recorded_at: recordedAt || null,
          ...p
        }
      })
      setSession(created)
      await refreshHistory()
    } catch (e) {
      setMsg({ kind: 'error', text: e.message })
    }
  }

  const running = session && !['COMPLETED', 'STOPPED', 'FAILED'].includes(session.state)
  const selectedUpload = uploads.find((u) => String(u.id) === String(sel))
  const completedUploads = uploads.length

  const handleFiles = (files) => {
    if (files && files[0]) upload(files[0])
  }

  return (
    <div className="video-analysis-page">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / VIDEO ANALYSIS"
        title="Video Analysis"
        subtitle="Upload recorded MP4 footage, configure processing and review saved basket and tank journey records."
      />
      {uploadListError && (
        <Banner kind="error">
          Could not load uploaded videos: {uploadListError}{' '}
          <button type="button" className="btn btn-ghost !py-1" onClick={() => refresh().catch(() => {})}>
            Retry
          </button>
        </Banner>
      )}

      <section className="va-summary-grid">
        <div className="va-summary-card">
          <div className="va-summary-icon"><span>01</span></div>
          <div>
            <div className="va-summary-label">Uploaded videos</div>
            <div className="va-summary-value">{completedUploads}</div>
            <div className="va-summary-note">Available for analysis</div>
          </div>
        </div>
        <div className="va-summary-card">
          <div className="va-summary-icon"><span>02</span></div>
          <div>
            <div className="va-summary-label">Selected video</div>
            <div className="va-summary-value va-summary-value-text">{selectedUpload ? 'Ready' : 'Not selected'}</div>
            <div className="va-summary-note">{selectedUpload ? 'Video selected for processing' : 'Choose an uploaded MP4'}</div>
          </div>
        </div>
        <div className="va-summary-card">
          <div className="va-summary-icon"><span>03</span></div>
          <div>
            <div className="va-summary-label">Analysis records</div>
            <div className="va-summary-value">{history.length}</div>
            <div className="va-summary-note">Saved analysis sessions</div>
          </div>
        </div>
      </section>

      {msg && <div className="va-message"><Banner kind={msg.kind}>{msg.text}</Banner></div>}

      <section className="va-workspace">
        <div className="va-panel va-upload-panel">
          <div className="va-section-heading">
            <div>
              <div className="va-kicker">STEP 01</div>
              <h2>Upload video</h2>
              <p>Select an MP4 recording from your device</p>
            </div>
            <div className="va-heading-mark">MP4</div>
          </div>

          <div
            className={`va-dropzone ${drag ? 'is-dragging' : ''} ${pct !== null && pct < 100 ? 'is-uploading' : ''}`}
            onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); handleFiles(e.dataTransfer.files) }}
            onClick={() => input.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') input.current?.click() }}
          >
            <input
              ref={input}
              type="file"
              accept=".mp4,video/mp4"
              hidden
              onChange={(e) => { handleFiles(e.target.files); e.target.value = '' }}
            />
            <div className="va-upload-icon"><span>↑</span></div>
            <h3>Drag and drop your video here</h3>
            <p>or <span className="va-browse-text">browse files</span> from your computer</p>
            <div className="va-file-rules">
              <span>MP4 format</span>
              <span>Maximum 2 GB</span>
              <span>Resumable upload</span>
            </div>
          </div>

          {pct !== null && (
            <div className="va-progress-block">
              <div className="va-progress-heading">
                <span>{pct >= 100 ? 'Upload complete' : 'Uploading video...'}</span>
                <strong>{pct.toFixed(0)}%</strong>
              </div>
              <div className="va-progress-track">
                <div className="va-progress-fill" style={{ width: `${pct}%` }} />
              </div>
              <p>{pct >= 100 ? 'Your video has been uploaded and validated.' : 'Please keep this page open while the upload is in progress.'}</p>
            </div>
          )}

          <div className="va-upload-footnote">
            Videos are transferred in 8 MB chunks. Interrupted uploads can resume from the server's recorded progress.
          </div>
        </div>

        <div className="va-panel va-config-panel">
          <div className="va-section-heading">
            <div>
              <div className="va-kicker">STEP 02</div>
              <h2>Analysis setup</h2>
              <p>Choose the video and configure its recording time</p>
            </div>
            <div className="va-heading-mark">SETUP</div>
          </div>

          <div className="va-field">
            <label htmlFor="va-upload-select">Uploaded video</label>
            <select
              id="va-upload-select"
              value={sel}
              onChange={(e) => setSel(e.target.value)}
            >
              <option value="">Select an uploaded video...</option>
              {uploads.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.filename} ({u.width} x {u.height}, {Math.round(u.duration_s || 0)}s)
                </option>
              ))}
            </select>
            {uploads.length === 0 && <div className="va-field-hint">No uploaded videos available yet. Upload an MP4 to continue.</div>}
          </div>

          <div className="va-field">
            <label htmlFor="va-recorded-at">Time of first frame <span>(optional)</span></label>
            <input
              id="va-recorded-at"
              type="datetime-local"
              step="1"
              value={recordedAt}
              onChange={(e) => setRecordedAt(e.target.value)}
            />
            <div className="va-field-hint">Event timestamps use this time plus the position in the video. Leave blank to use the current time.</div>
          </div>

          <div className="va-selected-file">
            <div className="va-file-icon">MP4</div>
            <div className="va-selected-file-info">
              <strong>{selectedUpload?.filename || 'No video selected'}</strong>
              <span>{selectedUpload ? `${selectedUpload.width} x ${selectedUpload.height} · ${Math.round(selectedUpload.duration_s || 0)} seconds` : 'Select an uploaded video above'}</span>
            </div>
            <div className={`va-file-status ${selectedUpload ? 'ready' : ''}`}>{selectedUpload ? 'Ready' : 'Waiting'}</div>
          </div>

          <button
            className="va-start-button"
            disabled={!sel || running}
            onClick={start}
          >
            {running ? 'Analysis in progress' : 'Start video analysis'}
            <span>→</span>
          </button>
          {running && <p className="va-running-note">An analysis session is currently active. Check the session panel below for its status.</p>}
        </div>
      </section>

      <section className="va-panel va-preview-panel">
        <div className="va-section-heading">
          <div>
            <div className="va-kicker">VIDEO REVIEW</div>
            <h2>Video preview</h2>
            <p>Review the selected recording before starting analysis</p>
          </div>
          {selectedUpload && <div className="va-preview-badge">VIDEO SELECTED</div>}
        </div>
        {sel ? (
          <video
            key={sel}
            className="va-video-player"
            controls
            preload="metadata"
            src={`/api/uploads/${sel}/video`}
          />
        ) : (
          <div className="va-preview-empty">
            <div className="va-preview-empty-icon">▶</div>
            <strong>No video selected</strong>
            <span>Choose an uploaded video to display its preview here.</span>
          </div>
        )}
      </section>

      <section className="va-panel va-params-panel">
        <div className="va-section-heading">
          <div>
            <div className="va-kicker">STEP 03</div>
            <h2>Analysis parameters</h2>
            <p>Review the processing configuration before starting</p>
          </div>
        </div>
        <Params p={p} setP={setP} />
      </section>

      <section className="va-panel va-history-panel">
        <div className="va-section-heading va-history-heading">
          <div>
            <div className="va-kicker">SAVED RECORDS</div>
            <h2>Recent analysis history</h2>
            <p>Open a saved session to review its summary and basket/tank report</p>
          </div>
          <button className="va-refresh-button" onClick={refreshHistory} disabled={historyLoading}>
            <span>{historyLoading ? '↻' : '⟳'}</span>
            {historyLoading ? 'Refreshing...' : 'Refresh'}
          </button>
        </div>

        {historyLoading && history.length === 0 ? (
          <div className="va-history-empty">Loading analysis history...</div>
        ) : history.length === 0 ? (
          <div className="va-history-empty">
            <strong>No saved analysis sessions yet</strong>
            <span>Completed and stopped analyses will appear here.</span>
          </div>
        ) : (
          <div className="va-history-list">
            {history.map((item) => (
              <div key={item.id} className="va-history-row">
                <div className="va-history-main">
                  <div className="va-history-file-icon">REC</div>
                  <div className="va-history-details">
                    <strong>{item.source || item.camera_id || 'Analysis session'}</strong>
                    <span>{formatIST(item.started_at)}</span>
                    <small>Session ID: {item.id}</small>
                  </div>
                </div>
                <div className="va-history-meta">
                  <span className="va-history-kind">{item.kind || 'video'}</span>
                  <span className={`va-state-pill ${String(item.state || 'UNKNOWN').toLowerCase()}`}>{item.state || 'UNKNOWN'}</span>
                  {typeof item.progress === 'number' && <span className="va-history-progress">{Math.round(item.progress * 100)}%</span>}
                </div>
                <button className="va-report-button" onClick={() => openHistory(item.id)}>
                  Open report <span>→</span>
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {session && <SessionViewer session={session} onChange={setSession} />}
    </div>
  )
}