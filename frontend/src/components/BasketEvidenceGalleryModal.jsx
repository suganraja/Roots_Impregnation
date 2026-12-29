import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import { api } from '../api.jsx'
import EvidenceLightbox from './EvidenceLightbox.jsx'

export default function BasketEvidenceGalleryModal({ basketId, onClose }) {
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [zone, setZone] = useState('')
  const [eventType, setEventType] = useState('')
  const [reloadNonce, setReloadNonce] = useState(0)
  const [lightboxIdx, setLightboxIdx] = useState(null)

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === 'Escape' && lightboxIdx === null) onClose?.()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onClose, lightboxIdx])

  useEffect(() => {
    if (!basketId) return undefined
    let active = true
    const controller = new AbortController()
    setLoading(true)
    setError('')
    const qs = new URLSearchParams()
    if (zone) qs.set('zone', zone)
    if (eventType) qs.set('event_type', eventType)

    api(`/api/global-live/evidence/baskets/${encodeURIComponent(basketId)}/timeline?${qs.toString()}`, { signal: controller.signal })
      .then((res) => {
        if (active) setItems(res?.items || [])
      })
      .catch((err) => {
        if (!active || err?.name === 'AbortError') return
        setError(err?.message || 'Unable to load basket evidence timeline')
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [basketId, zone, eventType, reloadNonce])

  const serializedItems = items.map((t) => t.item).filter(Boolean)

  const node = (
    <div
      className="fixed inset-0 z-[1040] flex items-center justify-center bg-black/75 p-3 md:p-6"
      role="dialog"
      aria-modal="true"
      aria-label={`Basket evidence timeline ${basketId}`}
      onClick={onClose}
    >
      <div
        className="flex max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-white/15 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex flex-wrap items-center justify-between gap-2 bg-[#171717] px-4 py-3 text-white">
          <div>
            <span className="text-[10px] font-bold uppercase tracking-wider text-[#FC5C02]">Basket Evidence Gallery &amp; Timeline</span>
            <h2 className="text-base font-bold text-white">{basketId}</h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select value={zone} onChange={(e) => setZone(e.target.value)} aria-label="Filter timeline by zone" className="rounded border border-white/20 bg-[#242424] px-2 py-1 text-xs text-white">
              <option value="">All Zones</option>
              {['Z1', 'Z2', 'Z3', 'Z4', 'Z5', 'Z6', 'Z7'].map((z) => <option key={z} value={z}>{z}</option>)}
            </select>
            <select value={eventType} onChange={(e) => setEventType(e.target.value)} aria-label="Filter timeline by event" className="rounded border border-white/20 bg-[#242424] px-2 py-1 text-xs text-white">
              <option value="">All Events</option>
              <option value="ZONE_ENTER">ENTRY</option>
              <option value="ZONE_EXIT">EXIT</option>
            </select>
            <button type="button" onClick={onClose} className="rounded border border-white/20 bg-[#242424] p-1 text-white hover:bg-[#FC5C02]" aria-label="Close basket evidence gallery">
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
          {loading && <div className="rounded-lg bg-slate-50 p-4 text-sm text-slate-600">Loading chronological evidence timeline...</div>}
          {error && (
            <div role="alert" className="flex items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
              <span>{error}</span>
              <button type="button" onClick={() => setReloadNonce((n) => n + 1)} className="rounded border border-rose-300 bg-white px-2.5 py-1 text-xs font-bold">Retry</button>
            </div>
          )}
          {!loading && !error && items.length === 0 && (
            <div className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
              No evidence records found for {basketId}.
            </div>
          )}
          {!loading && !error && items.length > 0 && (
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50">
                  <tr>
                    <th>No.</th>
                    <th>Event</th>
                    <th>Zone</th>
                    <th>Camera</th>
                    <th>Captured Time</th>
                    <th>Status</th>
                    <th>Preview</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((row, idx) => (
                    <tr key={row.evidence_id} className="border-t border-slate-100 hover:bg-orange-50/40">
                      <td>{row.seq}</td>
                      <td>
                        <span className={`rounded px-2 py-0.5 text-[10px] font-bold text-white ${row.event_label === 'EXIT' ? 'bg-[#171717]' : 'bg-[#FC5C02]'}`}>
                          {row.event_label}
                        </span>
                      </td>
                      <td className="font-semibold">{row.zone_id} – {row.zone_name}</td>
                      <td className="font-mono">{row.camera_id}</td>
                      <td className="font-mono">{row.captured_at || '—'}</td>
                      <td className="font-semibold">{row.verification_status}</td>
                      <td>
                        <button
                          type="button"
                          onClick={() => setLightboxIdx(idx)}
                          className="rounded bg-[#FC5C02] px-2.5 py-1 text-[11px] font-bold text-white hover:bg-[#e05202]"
                        >
                          View Image
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {lightboxIdx !== null && (
        <EvidenceLightbox
          items={serializedItems}
          initialIndex={lightboxIdx}
          basketId={basketId}
          onClose={() => setLightboxIdx(null)}
        />
      )}
    </div>
  )

  return typeof document !== 'undefined' ? createPortal(node, document.body) : node
}
