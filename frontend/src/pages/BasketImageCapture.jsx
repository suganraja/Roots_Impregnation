import { useMemo, useState } from 'react'
import { api, usePoll } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import { Camera, ImageIcon, Search, X } from '../assets/icons/index.js'

export default function BasketImageCapture() {
  const [search, setSearch] = useState('')
  const [zoneFilter, setZoneFilter] = useState('ALL')
  const [eventFilter, setEventFilter] = useState('ALL')
  const [dateFilter, setDateFilter] = useState('')
  const [selected, setSelected] = useState(null)
  const [compareBasket, setCompareBasket] = useState(null)

  const [data, err] = usePoll(
    (signal) => api('/api/global-live/evidence/recent?limit=100', { signal }),
    5000,
    [],
    'evidence-page:recent',
  )

  const items = Array.isArray(data?.items) ? data.items : []
  const failureCount = Number(data?.failure_count || 0)

  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase()
    return items.filter((item) => {
      if (zoneFilter !== 'ALL' && item.zone_id !== zoneFilter) return false
      if (eventFilter !== 'ALL' && item.event_type !== eventFilter) return false
      if (dateFilter && !String(item.captured_at || '').includes(dateFilter)) return false
      if (!term) return true
      return [item.basket_id, item.batch_id, item.zone_id, item.camera_id, item.event_type]
        .some((v) => String(v || '').toLowerCase().includes(term))
    })
  }, [items, search, zoneFilter, eventFilter, dateFilter])

  const distinctBaskets = useMemo(() => new Set(items.map((i) => i.basket_id).filter(Boolean)).size, [items])

  const comparePair = useMemo(() => {
    if (!compareBasket) return null
    const forBasket = items.filter((i) => i.basket_id === compareBasket)
    return {
      basketId: compareBasket,
      entry: forBasket.find((i) => i.event_type === 'ZONE_ENTER') || null,
      exit: forBasket.find((i) => i.event_type === 'ZONE_EXIT') || null,
    }
  }, [compareBasket, items])

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / IMAGE EVIDENCE"
        title="Basket Image Capture"
        subtitle="HD original-resolution frame evidence captured on confirmed Zone Entry and Zone Exit events."
      />

      {err && <Banner kind="error">Evidence API error: {err}</Banner>}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-xl border border-[#E5E7EB] bg-white p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-[#667085]">Total Images</div>
          <div className="mt-1 text-2xl font-extrabold text-[#202124]">{items.length}</div>
        </div>
        <div className="rounded-xl border border-[#E5E7EB] bg-white p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-[#667085]">Filtered Captures</div>
          <div className="mt-1 text-2xl font-extrabold text-[#F47700]">{filtered.length}</div>
        </div>
        <div className="rounded-xl border border-[#E5E7EB] bg-white p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-[#667085]">Baskets With Evidence</div>
          <div className="mt-1 text-2xl font-extrabold text-[#16A34A]">{distinctBaskets}</div>
        </div>
        <div className="rounded-xl border border-[#E5E7EB] bg-white p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-[#667085]">Missing / Failed</div>
          <div className="mt-1 text-2xl font-extrabold text-[#DC2626]">{failureCount}</div>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-[#E5E7EB] bg-white p-4">
        <div className="relative min-w-[220px] flex-1">
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[#667085]" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search Basket ID, Batch ID, or Camera..."
            className="input w-full pl-9"
          />
        </div>
        <select value={zoneFilter} onChange={(e) => setZoneFilter(e.target.value)} className="input">
          <option value="ALL">All Zones (Z1–Z7)</option>
          {['Z1', 'Z2', 'Z3', 'Z4', 'Z5', 'Z6', 'Z7'].map((z) => (
            <option key={z} value={z}>{z}</option>
          ))}
        </select>
        <select value={eventFilter} onChange={(e) => setEventFilter(e.target.value)} className="input">
          <option value="ALL">All Capture Types</option>
          <option value="ZONE_ENTER">Basket Entry</option>
          <option value="ZONE_EXIT">Basket Exit</option>
        </select>
        <input
          type="date"
          aria-label="Filter evidence by date"
          value={dateFilter}
          onChange={(e) => setDateFilter(e.target.value)}
          className="input"
        />
      </div>

      {filtered.length === 0 ? (
        <div className="rounded-xl border border-dashed border-[#E5E7EB] bg-white p-12 text-center text-[#667085]">
          <ImageIcon size={32} className="mx-auto mb-2 text-slate-400" />
          <div className="font-semibold text-[#202124]">No Basket Image Evidence Recorded</div>
          <p className="mt-1 text-xs">HD frames are captured automatically when baskets confirm Zone Entry or Zone Exit.</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-5">
          {filtered.map((item) => (
            <article key={item.id} className="overflow-hidden rounded-xl border border-[#E5E7EB] bg-white transition hover:border-[#F47700]/60">
              <div className="relative aspect-video bg-[#181818]">
                {item.image_url ? (
                  <img src={item.image_url} alt={`${item.basket_id} ${item.zone_id}`} className="h-full w-full object-cover" loading="lazy" />
                ) : (
                  <div className="flex h-full items-center justify-center text-xs text-slate-400">
                    <Camera size={20} className="mr-1.5" /> {item.capture_status || 'Unavailable'}
                  </div>
                )}
                <span className="absolute left-2 top-2 rounded bg-[#202124]/90 px-2 py-0.5 text-[10px] font-bold text-white">
                  {item.event_type === 'ZONE_EXIT' ? 'EXIT' : 'ENTRY'}
                </span>
              </div>
              <div className="space-y-1 p-3 text-xs">
                <div className="font-bold text-[#202124]">Basket ID: {item.basket_id}</div>
                <div className="text-[#667085]">Batch: {item.batch_id || '—'}</div>
                <div className="text-[#667085]">Zone: {item.zone_id} ({item.camera_id})</div>
                <div className="text-[#667085]">Captured: {item.captured_at || '—'}</div>
                <div className="flex gap-1.5 pt-1.5">
                  <button
                    type="button"
                    onClick={() => setSelected(item)}
                    className="flex-1 rounded-lg bg-[#202124] px-2 py-1.5 text-center text-[11px] font-semibold text-white hover:bg-[#F47700]"
                  >
                    Full View
                  </button>
                  <button
                    type="button"
                    onClick={() => setCompareBasket(item.basket_id)}
                    className="rounded-lg border border-[#E5E7EB] bg-[#F5F6F8] px-2 py-1.5 text-[11px] font-semibold text-[#202124] hover:border-[#F47700]"
                  >
                    Compare
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      {selected && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4" onClick={() => setSelected(null)}>
          <div className="max-h-[90vh] w-full max-w-4xl overflow-auto rounded-2xl bg-white p-5" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between border-b border-[#E5E7EB] pb-3">
              <div>
                <h3 className="text-base font-bold text-[#202124]">
                  {selected.basket_id} — {selected.zone_id} ({selected.event_type})
                </h3>
                <p className="text-xs text-[#667085]">
                  Batch: {selected.batch_id || '—'} | Camera: {selected.camera_id} | Captured: {selected.captured_at || '—'}
                </p>
              </div>
              <div className="flex items-center gap-2">
                {selected.image_url && (
                  <a href={selected.image_url} download={`${selected.basket_id}-${selected.zone_id}.jpg`} className="rounded-lg bg-[#F47700] px-3 py-1.5 text-xs font-bold text-white">
                    Download
                  </a>
                )}
                <button type="button" onClick={() => setSelected(null)} className="rounded-lg border border-[#E5E7EB] p-1.5 text-[#667085] hover:bg-[#F5F6F8]">
                  <X size={18} />
                </button>
              </div>
            </div>
            {selected.image_url ? (
              <img src={selected.image_url} alt={selected.basket_id} className="max-h-[70vh] w-full rounded-xl bg-[#181818] object-contain" />
            ) : (
              <div className="rounded-xl bg-[#F5F6F8] p-10 text-center text-sm text-[#667085]">Image unavailable ({selected.capture_status})</div>
            )}
            <div className="mt-4 grid grid-cols-2 gap-3 rounded-xl border border-[#E5E7EB] bg-[#F8FAFC] p-3 text-xs sm:grid-cols-4">
              <div><span className="text-[#667085]">Evidence ID:</span> <strong>{selected.evidence_id ?? selected.id}</strong></div>
              <div><span className="text-[#667085]">Visit #:</span> <strong>{selected.visit_number ?? selected.visit_no ?? '—'}</strong></div>
              <div><span className="text-[#667085]">Original Resolution:</span> <strong>{selected.original_width && selected.original_height ? `${selected.original_width}×${selected.original_height}` : '—'}</strong></div>
              <div><span className="text-[#667085]">Format:</span> <strong>{selected.image_format || 'JPEG'}</strong></div>
              <div><span className="text-[#667085]">Quality Status:</span> <strong>{selected.image_quality || selected.capture_status || '—'}</strong></div>
              <div><span className="text-[#667085]">Sharpness:</span> <strong>{selected.sharpness_score != null ? Number(selected.sharpness_score).toFixed(1) : '—'}</strong></div>
              <div><span className="text-[#667085]">Visibility:</span> <strong>{selected.visibility_status || '—'}</strong></div>
              <div className="truncate"><span className="text-[#667085]">Storage Ref:</span> <strong title={selected.storage_reference || ''}>{selected.storage_reference || '—'}</strong></div>
            </div>
          </div>
        </div>
      )}

      {comparePair && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4" onClick={() => setCompareBasket(null)}>
          <div className="max-h-[90vh] w-full max-w-4xl overflow-auto rounded-2xl bg-white p-5" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between border-b border-[#E5E7EB] pb-2">
              <h3 className="text-sm font-bold text-[#202124]">Compare Entry vs Exit — {comparePair.basketId}</h3>
              <button type="button" onClick={() => setCompareBasket(null)} className="rounded p-1 text-[#667085] hover:bg-[#F5F6F8]">
                <X size={18} />
              </button>
            </div>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {[{ label: 'Zone Entry', rec: comparePair.entry }, { label: 'Zone Exit', rec: comparePair.exit }].map((side) => (
                <div key={side.label} className="rounded-xl border border-[#E5E7EB] p-3">
                  <div className="mb-2 text-xs font-bold text-[#202124]">{side.label}</div>
                  {side.rec?.image_url ? (
                    <img src={side.rec.image_url} alt={side.label} className="aspect-video w-full rounded-lg bg-[#181818] object-cover" />
                  ) : (
                    <div className="flex aspect-video items-center justify-center rounded-lg bg-[#F5F6F8] text-xs text-[#667085]">No {side.label} image</div>
                  )}
                  <div className="mt-2 text-[11px] text-[#667085]">
                    Zone: {side.rec?.zone_id || '—'} | Time: {side.rec?.captured_at || '—'}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
