import { useState } from 'react'
import { api, fmtDur, useLive } from '../api.jsx'
import './SessionViewer.css'
import { Banner } from './ui.jsx'
import ReportTable from './ReportTable.jsx'

const FINAL_STATES = ['COMPLETED', 'STOPPED', 'FAILED']

function displayTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

export default function SessionViewer({ session, onChange }) {
  const { sessions } = useLive()
  const s = sessions[session.id] || session

  const act = async (what) => {
    try {
      onChange?.(await api(`/api/sessions/${s.id}/${what}`, { method: 'POST' }))
    } catch (e) {
      alert(e.message)
    }
  }

  const running = s.state === 'RUNNING'
  const paused = s.state === 'PAUSED'
  const done = FINAL_STATES.includes(s.state)
  const isVideo = s.kind === 'video'
  const showFinalSummary = isVideo && done
  const [downloadBusy, setDownloadBusy] = useState('')
  const [downloadError, setDownloadError] = useState('')

  const downloadReport = async (format) => {
    try {
      setDownloadError('')
      setDownloadBusy(format)

      const response = await api(`/api/sessions/${s.id}/report.${format}`)
      const blob = await response.blob()
      const objectUrl = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = objectUrl
      link.download = `RCPL_Session_Report_${s.id}.${format}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
    } catch (error) {
      setDownloadError(error.message || `Unable to download ${format.toUpperCase()} report.`)
    } finally {
      setDownloadBusy('')
    }
  }

  const stateColor = {
    RUNNING: 'bg-green-100 text-green-800',
    PAUSED: 'bg-amber-100 text-amber-800',
    DISCONNECTED: 'bg-red-100 text-red-800',
    FAILED: 'bg-red-100 text-red-800',
    COMPLETED: 'bg-green-100 text-green-800',
    STOPPED: 'bg-amber-100 text-amber-800',
  }[s.state] || 'bg-slate-100 text-slate-700'

  const basketRecords = Array.isArray(s.batches) ? s.batches : []
  const uniqueBaskets = [...new Map(
    basketRecords
      .filter((item) => item?.basket_id)
      .map((item) => [item.basket_id, item])
  ).values()]

  const totalBaskets = uniqueBaskets.length
  const completedBaskets = uniqueBaskets.filter(
    (item) => item.status === 'COMPLETED'
  ).length
  const activeBaskets = uniqueBaskets.filter(
    (item) => item.status === 'ACTIVE' && item.finished !== true
  ).length

  const progress = Math.max(
    0,
    Math.min(100, Number(s.progress || 0) * 100)
  )

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className={`px-2.5 py-1 rounded-full text-[13px] font-bold ${stateColor}`}>
          {s.state}
        </span>

        <span className="text-sm text-slate-600">
          {s.source} · {isVideo ? 'Uploaded video' : 'Live CCTV'}
        </span>

        <div className="ml-auto flex gap-2">
          <button
            className="btn btn-ghost"
            disabled={!running}
            onClick={() => act('pause')}
          >
            Pause
          </button>

          <button
            className="btn btn-ghost"
            disabled={!paused}
            onClick={() => act('resume')}
          >
            Resume
          </button>

          <button
            className="btn btn-danger"
            disabled={done}
            onClick={() => act('stop')}
          >
            Stop analysis
          </button>
        </div>
      </div>

      {s.error && (
        <Banner kind={s.state === 'DISCONNECTED' ? 'warn' : 'error'}>
          {s.error}
        </Banner>
      )}

      {isVideo && (
        <div className="card p-3 space-y-2">
          <div className="flex justify-between text-sm">
            <span className="font-semibold">Video processing progress</span>
            <span className="font-mono font-semibold">{progress.toFixed(2)}%</span>
          </div>

          <div className="h-3 bg-slate-200 rounded-full overflow-hidden">
            <div
              className="h-full bg-amber-500 transition-all"
              style={{ width: `${progress}%` }}
            />
          </div>

          <div className="flex flex-wrap gap-x-5 gap-y-2 text-[14px] text-slate-600">
            <span>
              Frames analysed: {s.frames_analysed ?? 0}
            </span>
            <span>
              Total frames: {s.total_frames ?? '—'}
            </span>
            <span>
              Video position: {fmtDur(s.video_pos_s || 0)}
            </span>
          </div>
        </div>
      )}

      {!showFinalSummary && (
        <>
          <div className="bg-black rounded-md overflow-hidden min-h-[200px] flex items-center justify-center">
            {s.state === 'DISCONNECTED' && !s.frames_analysed ? (
              <div className="text-red-300 p-10">
                Camera disconnected — retrying automatically…
              </div>
            ) : (
              <img
                src={`/api/sessions/${s.id}/stream`}
                alt="Live annotated analysis preview"
                className="w-full block"
              />
            )}
          </div>

          <ReportTable
            rows={s.rows || []}
            empty="No basket records available yet."
          />
        </>
      )}

      {showFinalSummary && (
        <div className="session-report space-y-4">
          <section className="session-report-toolbar">
            <div className="session-report-heading">
              <span className="session-report-eyebrow">RCPL · IMPREGNATION CONTROL SYSTEM</span>
              <h2>Session Report</h2>
              <p>Session-specific production and basket journey records</p>
            </div>
            <div className="session-report-downloads">
              {[
                { format: 'pdf', label: 'PDF' },
                { format: 'xlsx', label: 'Excel' },
                { format: 'csv', label: 'CSV' },
              ].map(({ format, label }) => (
                <button
                  key={format}
                  type="button"
                  className={`session-report-download ${format === 'pdf' ? 'primary' : ''}`}
                  disabled={Boolean(downloadBusy)}
                  onClick={() => downloadReport(format)}
                >
                  {downloadBusy === format ? 'Preparing…' : `Download ${label}`}
                </button>
              ))}
            </div>
          </section>

          {downloadError && (
            <Banner kind="error">{downloadError}</Banner>
          )}

          <div className="card p-4 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-xl font-bold">
                {s.state === 'COMPLETED'
                  ? 'Final Production Summary'
                  : s.state === 'STOPPED'
                    ? 'Partial Analysis Report'
                    : 'Failed Analysis Report'}
              </h2>

              <span className={`px-2.5 py-1 rounded-full text-[13px] font-bold ${stateColor}`}>
                {s.state}
              </span>
            </div>

            {s.state === 'STOPPED' && (
              <Banner kind="warn">
                Analysis was stopped before the video finished. These are partial
                results only, not final production totals.
              </Banner>
            )}

            {s.state === 'FAILED' && (
              <Banner kind="error">
                Analysis failed. The values below show only the data available
                before the failure.
              </Banner>
            )}

            {s.state === 'COMPLETED' && (
              <Banner kind="ok">
                Video analysis finished.
              </Banner>
            )}

            <div className="session-report-metrics grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-2xl font-bold">{totalBaskets}</div>
                <div className="text-[14px] text-slate-600">Baskets tracked</div>
              </div>

              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-2xl font-bold">{completedBaskets}</div>
                <div className="text-[14px] text-slate-600">Completed baskets</div>
              </div>

              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-2xl font-bold">{activeBaskets}</div>
                <div className="text-[14px] text-slate-600">Active baskets</div>
              </div>

            </div>
          </div>

          <div className="card p-4">
            <h3 className="font-semibold mb-3">Analysis Details</h3>

            <div className="grid md:grid-cols-2 gap-3 text-sm">
              <div>
                <span className="text-slate-500">Session ID</span>
                <div className="font-mono">{s.id}</div>
              </div>

              <div>
                <span className="text-slate-500">Camera</span>
                <div>{s.camera_id || '—'}</div>
              </div>

              <div>
                <span className="text-slate-500">Frames analysed</span>
                <div>{s.frames_analysed ?? 0}</div>
              </div>

              <div>
                <span className="text-slate-500">Total video frames</span>
                <div>{s.total_frames ?? '—'}</div>
              </div>

              <div>
                <span className="text-slate-500">Video position reached</span>
                <div>{fmtDur(s.video_pos_s || 0)}</div>
              </div>

              <div>
                <span className="text-slate-500">Processing progress</span>
                <div>{progress.toFixed(2)}%</div>
              </div>

              <div>
                <span className="text-slate-500">Started at</span>
                <div>{displayTime(s.started_at)}</div>
              </div>

              <div>
                <span className="text-slate-500">Ended at</span>
                <div>{displayTime(s.ended_at)}</div>
              </div>
            </div>
          </div>

          <div className="space-y-2">
            <h3 className="font-semibold">Basket & Tank Report</h3>

            <ReportTable
              rows={s.rows || []}
              empty="No basket or tank records were produced in this session."
            />
          </div>

          {s.state === 'COMPLETED' && activeBaskets > 0 && (
            <Banner kind="warn">
              Some baskets remain active. Video processing completed, but these
              baskets have not reached a completed production state.
            </Banner>
          )}
        </div>
      )}
    </div>
  )
}
