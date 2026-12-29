import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ChevronLeft, ChevronRight, Download, Maximize2, X, ZoomIn, ZoomOut } from 'lucide-react'
import { api } from '../api.jsx'

export default function EvidenceCompareModal({ basketId, initialZoneId = '', onClose }) {
  const [pairs, setPairs] = useState([])
  const [index, setIndex] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [reloadNonce, setReloadNonce] = useState(0)
  const [syncZoom, setSyncZoom] = useState(true)
  const [entryZoom, setEntryZoom] = useState(1)
  const [exitZoom, setExitZoom] = useState(1)
  const panelRef = useRef(null)

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose?.()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  useEffect(() => {
    if (!basketId) return undefined
    let active = true
    const controller = new AbortController()
    setLoading(true)
    setError('')
    setPairs([])
    setIndex(0)

    api(`/api/global-live/evidence/baskets/${encodeURIComponent(basketId)}/pairs`, { signal: controller.signal })
      .then((res) => {
        if (!active) return
        const list = res?.pairs || []
        setPairs(list)
        if (initialZoneId) {
          const matchIdx = list.findIndex((p) => p.zone_id === initialZoneId)
          if (matchIdx >= 0) setIndex(matchIdx)
        }
      })
      .catch((err) => {
        if (!active || err?.name === 'AbortError') return
        setError(err?.message || 'Unable to load Entry/Exit comparison')
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [basketId, initialZoneId, reloadNonce])

  const current = pairs[index] || null

  function adjustZoom(side, delta) {
    if (syncZoom) {
      setEntryZoom((z) => Math.min(3, Math.max(0.5, Number((z + delta).toFixed(2)))))
      setExitZoom((z) => Math.min(3, Math.max(0.5, Number((z + delta).toFixed(2)))))
    } else if (side === 'entry') {
      setEntryZoom((z) => Math.min(3, Math.max(0.5, Number((z + delta).toFixed(2)))))
    } else {
      setExitZoom((z) => Math.min(3, Math.max(0.5, Number((z + delta).toFixed(2)))))
    }
  }

  function resetZoom() {
    setEntryZoom(1)
    setExitZoom(1)
  }

  function handleFullscreen() {
    try {
      if (document.fullscreenElement) document.exitFullscreen?.()
      else panelRef.current?.requestFullscreen?.()
    } catch {
      // ignore
    }
  }

  const entry = current?.entry || null
  const exit = current?.exit || null

  const compareRows = current ? [
    ['Basket ID', current.basket_id || 'Not Available', current.basket_id || 'Not Available'],
    ['Batch ID', entry?.batch_id || 'Not Available', exit?.batch_id || 'Not Available'],
    ['Zone', current.zone_id ? `${current.zone_id} – ${current.zone_name || ''}` : 'Not Available', current.zone_id ? `${current.zone_id} – ${current.zone_name || ''}` : 'Not Available'],
    ['Camera', entry?.camera_id || 'Not Available', exit?.camera_id || 'Not Available'],
    ['Capture Time', entry?.captured_at || 'Not Available', exit?.captured_at || 'Not Available'],
    ['Resolution', entry?.width && entry?.height ? `${entry.width} × ${entry.height}` : 'Not Available', exit?.width && exit?.height ? `${exit.width} × ${exit.height}` : 'Not Available'],
    ['Evidence ID', entry?.id ?? 'Not Available', exit?.id ?? 'Not Available'],
  ] : []

  const node = (
    <div
      className="fixed inset-0 z-[1050] flex items-center justify-center bg-black/80 p-3 md:p-6"
      role="dialog"
      aria-modal="true"
      aria-label={`Entry Exit Comparison ${basketId}`}
      onClick={onClose}
    >
      <div
        ref={panelRef}
        className="flex max-h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-xl border border-white/15 bg-[#171717] text-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded bg-[#FC5C02] px-2 py-0.5 text-xs font-bold text-white">ENTRY / EXIT COMPARE</span>
            <h2 className="text-sm font-bold text-white">{basketId}</h2>
            {current && (
              <span className={`rounded px-2 py-0.5 text-[11px] font-bold ${
                current.pair_status === 'PAIRED EVIDENCE'
                  ? 'bg-emerald-500/20 text-emerald-300'
                  : 'bg-amber-500/20 text-amber-300'
              }`}>
                {current.pair_status}
              </span>
            )}
            {pairs.length > 1 && (
              <span className="text-xs text-neutral-400">Pair {index + 1} of {pairs.length}</span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded border border-white/15 bg-[#242424] px-2 py-1 text-xs font-semibold">
              <input type="checkbox" checked={syncZoom} onChange={(e) => setSyncZoom(e.target.checked)} />
              Sync Zoom
            </label>
            <button type="button" onClick={() => adjustZoom('entry', -0.25)} className="rounded border border-white/15 bg-[#242424] px-2 py-1 text-xs hover:border-[#FC5C02]" aria-label="Zoom out comparison">
              <ZoomOut size={13} />
            </button>
            <button type="button" onClick={() => adjustZoom('entry', 0.25)} className="rounded border border-white/15 bg-[#242424] px-2 py-1 text-xs hover:border-[#FC5C02]" aria-label="Zoom in comparison">
              <ZoomIn size={13} />
            </button>
            <button type="button" onClick={resetZoom} className="rounded border border-white/15 bg-[#242424] px-2.5 py-1 text-xs font-semibold hover:border-[#FC5C02]">
              Fit
            </button>
            <button type="button" onClick={handleFullscreen} className="rounded border border-white/15 bg-[#242424] px-2 py-1 text-xs hover:border-[#FC5C02]" aria-label="Fullscreen comparison">
              <Maximize2 size={13} />
            </button>
            {pairs.length > 1 && (
              <>
                <button type="button" onClick={() => setIndex((i) => (i - 1 + pairs.length) % pairs.length)} className="rounded border border-white/15 bg-[#242424] px-2 py-1 text-xs hover:border-[#FC5C02]" aria-label="Previous pair">
                  <ChevronLeft size={14} />
                </button>
                <button type="button" onClick={() => setIndex((i) => (i + 1) % pairs.length)} className="rounded border border-white/15 bg-[#242424] px-2 py-1 text-xs hover:border-[#FC5C02]" aria-label="Next pair">
                  <ChevronRight size={14} />
                </button>
              </>
            )}
            <button type="button" onClick={onClose} className="rounded border border-white/15 bg-[#242424] p-1 text-white hover:bg-[#FC5C02]" aria-label="Close comparison">
              <X size={15} />
            </button>
          </div>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
          {loading && <div className="rounded-lg bg-[#242424] p-4 text-sm text-neutral-300">Loading paired Entry / Exit evidence...</div>}
          {error && (
            <div role="alert" className="flex items-center justify-between gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">
              <span>{error}</span>
              <button type="button" onClick={() => setReloadNonce((n) => n + 1)} className="rounded border border-rose-400 px-2.5 py-1 text-xs font-bold">Retry</button>
            </div>
          )}
          {!loading && !error && !current && (
            <div className="rounded-lg border border-dashed border-white/15 p-8 text-center text-sm text-neutral-400">
              No Entry/Exit evidence pairs recorded for {basketId}.
            </div>
          )}
          {current && (
            <>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {[
                  { side: 'entry', title: 'ENTRY IMAGE', item: entry, zoom: entryZoom, missingMsg: 'ENTRY EVIDENCE NOT AVAILABLE' },
                  { side: 'exit', title: 'EXIT IMAGE', item: exit, zoom: exitZoom, missingMsg: 'EXIT EVIDENCE NOT AVAILABLE' },
                ].map(({ side, title, item, zoom, missingMsg }) => (
                  <div key={side} className="flex flex-col overflow-hidden rounded-xl border border-white/10 bg-[#101010]">
                    <div className="flex items-center justify-between border-b border-white/10 px-3 py-2 text-xs font-bold">
                      <span className="text-[#FC5C02]">{title}</span>
                      <div className="flex items-center gap-2">
                        {!syncZoom && (
                          <>
                            <button type="button" onClick={() => adjustZoom(side, -0.25)} className="rounded bg-[#242424] px-1.5 py-0.5">-</button>
                            <span className="font-mono text-[11px]">{Math.round(zoom * 100)}%</span>
                            <button type="button" onClick={() => adjustZoom(side, 0.25)} className="rounded bg-[#242424] px-1.5 py-0.5">+</button>
                          </>
                        )}
                        {item?.image_url && (
                          <a href={`${item.image_url}?download=1`} className="inline-flex items-center gap-1 rounded bg-[#FC5C02] px-2 py-0.5 text-[11px] font-bold text-white">
                            <Download size={11} /> Download
                          </a>
                        )}
                      </div>
                    </div>
                    <div className="flex h-64 items-center justify-center overflow-auto p-2">
                      {item?.image_url ? (
                        <img
                          src={item.image_url}
                          alt={`${title} ${basketId}`}
                          style={{ transform: `scale(${zoom})`, transformOrigin: 'center center' }}
                          className="max-h-full max-w-full object-contain transition-transform duration-150"
                        />
                      ) : (
                        <div className="rounded border border-dashed border-white/20 px-4 py-3 text-xs font-semibold text-neutral-400">
                          {missingMsg}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              <div className="overflow-x-auto rounded-xl border border-white/10 bg-[#1B1B1B]">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-white/10 text-neutral-400">
                      <th className="px-3 py-2">Information</th>
                      <th className="px-3 py-2 text-[#FC5C02]">Entry</th>
                      <th className="px-3 py-2 text-[#FC5C02]">Exit</th>
                    </tr>
                  </thead>
                  <tbody>
                    {compareRows.map(([label, eVal, xVal]) => (
                      <tr key={label} className="border-b border-white/5">
                        <td className="px-3 py-2 font-semibold text-neutral-400">{label}</td>
                        <td className="px-3 py-2 font-mono text-white">{String(eVal)}</td>
                        <td className="px-3 py-2 font-mono text-white">{String(xVal)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )

  return typeof document !== 'undefined' ? createPortal(node, document.body) : node
}
