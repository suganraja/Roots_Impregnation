import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ChevronLeft, ChevronRight, Download, Maximize2, ShieldCheck, X, ZoomIn, ZoomOut } from 'lucide-react'
import { api } from '../api.jsx'

function splitDateTime(ts) {
  if (!ts || typeof ts !== 'string') return { date: 'Not Available', time: 'Not Available' }
  const parts = ts.trim().split(/\s+/)
  if (parts.length >= 2) return { date: parts[0], time: parts.slice(1).join(' ') }
  return { date: ts, time: 'Not Available' }
}

function displayEventType(ev) {
  const t = String(ev?.event_type || '').toUpperCase()
  if (t === 'ZONE_ENTER' || t === 'ENTRY') return 'ENTRY'
  if (t === 'ZONE_EXIT' || t === 'EXIT') return 'EXIT'
  return ev?.event_type || 'Not Available'
}

function formatBytes(bytes) {
  if (bytes == null) return 'Not Available'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

export default function EvidenceLightbox({ items = [], initialIndex = 0, basketId, batchId, onClose }) {
  const [index, setIndex] = useState(initialIndex)
  const [zoom, setZoom] = useState(1)
  const [imgLoading, setImgLoading] = useState(false)
  const [imgError, setImgError] = useState(false)
  const [verifying, setVerifying] = useState(false)
  const [verifyInfo, setVerifyInfo] = useState(null)
  const [verifyError, setVerifyError] = useState('')
  const containerRef = useRef(null)

  const current = items[index] || null
  const total = items.length

  useEffect(() => {
    setIndex(Math.min(Math.max(0, initialIndex), Math.max(0, items.length - 1)))
  }, [initialIndex, items.length])

  useEffect(() => {
    setZoom(1)
    setImgError(false)
    setImgLoading(Boolean(current?.image_url))
    setVerifyInfo(null)
    setVerifyError('')
  }, [index, current?.image_url])

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        onClose?.()
      } else if (e.key === 'ArrowLeft' && total > 1) {
        setIndex((i) => (i - 1 + total) % total)
      } else if (e.key === 'ArrowRight' && total > 1) {
        setIndex((i) => (i + 1) % total)
      }
    }
    window.addEventListener('keydown', onKeyDown, true)
    return () => window.removeEventListener('keydown', onKeyDown, true)
  }, [onClose, total])

  if (!current) return null

  const { date, time } = splitDateTime(current.captured_at)
  const typeLabel = displayEventType(current)
  const zoneLabel = current.zone_id
    ? (current.zone_name && current.zone_name !== current.zone_id ? `${current.zone_id} – ${current.zone_name}` : current.zone_id)
    : 'Not Available'
  const dimensions = current.width && current.height ? `${current.width} × ${current.height}` : 'Not Available'
  const versionLabel = (current.visit_number ?? current.visit_no) != null
    ? `v${current.visit_number ?? current.visit_no}`
    : 'Not Available'
  const effectiveVerification = verifyInfo?.verification_status || current.verification_status || 'Not Available'

  const metadataRows = [
    ['Evidence ID', current.evidence_id ?? current.id ?? 'Not Available'],
    ['Basket ID', current.basket_id || basketId || 'Not Available'],
    ['Batch ID', current.batch_id || batchId || 'Not Available'],
    ['Event Type', current.event_type || typeLabel],
    ['Zone ID', zoneLabel],
    ['Camera ID', current.camera_id || 'Not Available'],
    ['Image Version', versionLabel],
    ['Image Resolution', dimensions],
    ['Captured Date', date],
    ['Captured Time', time],
    ['File Size', formatBytes(verifyInfo?.file_size_bytes ?? current.file_size_bytes)],
    ['Image Format', current.image_format || 'Not Available'],
    ['Saved Status', current.capture_status || 'Not Available'],
    ['Verification Status', effectiveVerification],
    ['Image File Name', current.file_name || 'Not Available'],
  ]

  async function handleVerify() {
    const eid = current.evidence_id ?? current.id
    if (!eid) return
    setVerifying(true)
    setVerifyError('')
    try {
      const res = await api(`/api/global-live/evidence/${eid}/verify`)
      setVerifyInfo(res)
    } catch (e) {
      setVerifyError(e?.message || 'Verification failed')
    } finally {
      setVerifying(false)
    }
  }

  function handleFullscreen() {
    try {
      if (document.fullscreenElement) {
        document.exitFullscreen?.()
      } else {
        containerRef.current?.requestFullscreen?.()
      }
    } catch {
      // ignore if fullscreen unsupported
    }
  }

  const modalNode = (
    <div
      className="fixed inset-0 z-[1100] flex items-center justify-center bg-black/80 p-3 md:p-6"
      role="dialog"
      aria-modal="true"
      aria-label="Evidence image preview"
      onClick={onClose}
    >
      <div
        ref={containerRef}
        className="flex max-h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-xl border border-white/15 bg-[#171717] text-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-4 py-2.5">
          <div className="flex items-center gap-2.5">
            <span className="rounded bg-[#FC5C02] px-2 py-0.5 text-xs font-bold text-white">{typeLabel}</span>
            <span className="text-sm font-bold text-white">{current.basket_id || basketId || 'Evidence'}</span>
            {total > 1 && (
              <span className="text-xs text-neutral-400">({index + 1} of {total})</span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.25).toFixed(2))))}
              className="inline-flex h-7 items-center gap-1 rounded border border-white/15 bg-[#242424] px-2 text-xs font-semibold text-white hover:border-[#FC5C02]"
              aria-label="Zoom out"
            >
              <ZoomOut size={13} />
            </button>
            <span className="min-w-[44px] text-center font-mono text-xs text-neutral-300">{Math.round(zoom * 100)}%</span>
            <button
              type="button"
              onClick={() => setZoom((z) => Math.min(3, Number((z + 0.25).toFixed(2))))}
              className="inline-flex h-7 items-center gap-1 rounded border border-white/15 bg-[#242424] px-2 text-xs font-semibold text-white hover:border-[#FC5C02]"
              aria-label="Zoom in"
            >
              <ZoomIn size={13} />
            </button>
            <button
              type="button"
              onClick={() => setZoom(1)}
              className="inline-flex h-7 items-center gap-1 rounded border border-white/15 bg-[#242424] px-2.5 text-xs font-semibold text-white hover:border-[#FC5C02]"
              aria-label="Fit to screen"
            >
              Fit
            </button>
            <button
              type="button"
              onClick={handleFullscreen}
              className="inline-flex h-7 items-center gap-1 rounded border border-white/15 bg-[#242424] px-2.5 text-xs font-semibold text-white hover:border-[#FC5C02]"
              aria-label="Fullscreen"
            >
              <Maximize2 size={12} />
            </button>
            {current.image_url && (
              <a
                href={`${current.image_url}?download=1`}
                className="inline-flex h-7 items-center gap-1 rounded bg-[#FC5C02] px-2.5 text-xs font-bold text-white hover:bg-[#e05202]"
              >
                <Download size={12} />
                Download
              </a>
            )}
            <button
              type="button"
              onClick={onClose}
              className="ml-1 inline-flex h-7 w-7 items-center justify-center rounded border border-white/15 bg-[#242424] text-white hover:bg-[#FC5C02]"
              aria-label="Close image preview"
            >
              <X size={15} />
            </button>
          </div>
        </div>

        <div className="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[minmax(0,1fr)_340px]">
          <div className="relative flex min-h-[320px] items-center justify-center overflow-auto bg-[#0c0c0c] p-4">
            {total > 1 && (
              <button
                type="button"
                onClick={() => setIndex((i) => (i - 1 + total) % total)}
                aria-label="Previous image"
                className="absolute left-3 top-1/2 z-10 -translate-y-1/2 rounded-full border border-white/20 bg-black/70 p-2 text-white hover:border-[#FC5C02] hover:bg-[#FC5C02]"
              >
                <ChevronLeft size={18} />
              </button>
            )}

            {!current.image_url || imgError ? (
              <div role="alert" className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-center text-sm text-rose-200">
                Evidence image unavailable ({current.capture_status || 'MISSING_FILE'}).
              </div>
            ) : (
              <>
                {imgLoading && (
                  <div className="absolute inset-0 flex items-center justify-center bg-black/50 text-xs font-semibold text-neutral-300">
                    Loading full-resolution image...
                  </div>
                )}
                <img
                  src={current.image_url}
                  alt={`${typeLabel} evidence for ${current.basket_id || basketId}`}
                  onLoad={() => setImgLoading(false)}
                  onError={() => { setImgLoading(false); setImgError(true) }}
                  style={{ transform: `scale(${zoom})`, transformOrigin: 'center center' }}
                  className="max-h-[72vh] max-w-full object-contain transition-transform duration-150"
                />
              </>
            )}

            {total > 1 && (
              <button
                type="button"
                onClick={() => setIndex((i) => (i + 1) % total)}
                aria-label="Next image"
                className="absolute right-3 top-1/2 z-10 -translate-y-1/2 rounded-full border border-white/20 bg-black/70 p-2 text-white hover:border-[#FC5C02] hover:bg-[#FC5C02]"
              >
                <ChevronRight size={18} />
              </button>
            )}
          </div>

          <aside className="border-t border-white/10 bg-[#1B1B1B] p-4 lg:border-l lg:border-t-0">
            <div className="mb-3 flex items-center justify-between gap-2">
              <h3 className="text-xs font-bold uppercase tracking-wider text-[#FC5C02]">Image Metadata</h3>
              <button
                type="button"
                onClick={handleVerify}
                disabled={verifying}
                className="inline-flex items-center gap-1 rounded border border-[#FC5C02]/50 bg-[#242424] px-2 py-1 text-[11px] font-bold text-white hover:bg-[#FC5C02] disabled:opacity-50"
              >
                <ShieldCheck size={12} />
                {verifying ? 'Verifying...' : 'Verify Integrity'}
              </button>
            </div>
            <dl className="space-y-1.5 text-xs">
              {metadataRows.map(([label, val]) => (
                <div key={label} className="flex items-start justify-between gap-2 border-b border-white/5 pb-1">
                  <dt className="shrink-0 font-semibold text-neutral-400">{label}</dt>
                  <dd className="min-w-0 break-all text-right font-medium text-white">{String(val)}</dd>
                </div>
              ))}
            </dl>
            {verifyError && (
              <p role="alert" className="mt-2 text-[11px] text-rose-300">{verifyError}</p>
            )}
            {verifyInfo && (
              <div className="mt-3 rounded-lg border border-white/10 bg-[#141414] p-2.5 text-[11px] space-y-1">
                <div className="font-bold text-emerald-400">Integrity Checked: {verifyInfo.verified_at}</div>
                {verifyInfo.sha256 && (
                  <div className="break-all font-mono text-[10px] text-neutral-300">
                    SHA-256: {verifyInfo.sha256}
                  </div>
                )}
                {verifyInfo.error_detail && (
                  <div className="text-rose-300">{verifyInfo.error_detail}</div>
                )}
              </div>
            )}
          </aside>
        </div>
      </div>
    </div>
  )

  return typeof document !== 'undefined' ? createPortal(modalNode, document.body) : modalNode
}
