import { useMemo, useState } from 'react'
import { api, usePoll } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import { Download, FileSpreadsheet } from 'lucide-react'
import { Camera, ImageIcon, Search } from '../assets/icons/index.js'
import EvidenceLightbox from '../components/EvidenceLightbox.jsx'
import EvidenceCompareModal from '../components/EvidenceCompareModal.jsx'
import BasketEvidenceGalleryModal from '../components/BasketEvidenceGalleryModal.jsx'

export default function BasketImageCapture() {
  const [search, setSearch] = useState('')
  const [zoneFilter, setZoneFilter] = useState('ALL')
  const [eventFilter, setEventFilter] = useState('ALL')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [verificationFilter, setVerificationFilter] = useState('ALL')
  const [sortDir, setSortDir] = useState('desc')
  const [page, setPage] = useState(1)
  const [selectedIds, setSelectedIds] = useState([])
  const [zipBusy, setZipBusy] = useState(false)
  const [zipError, setZipError] = useState('')

  const [lightboxIdx, setLightboxIdx] = useState(null)
  const [compareTarget, setCompareTarget] = useState(null)
  const [galleryBasketId, setGalleryBasketId] = useState(null)

  const listQuery = useMemo(() => {
    const p = new URLSearchParams()
    if (search.trim()) p.set('q', search.trim())
    if (zoneFilter !== 'ALL') p.set('zone', zoneFilter)
    if (eventFilter !== 'ALL') p.set('event_type', eventFilter)
    if (dateFrom) p.set('date_from', dateFrom)
    if (dateTo) p.set('date_to', dateTo)
    if (verificationFilter !== 'ALL') p.set('verification_status', verificationFilter)
    p.set('sort_dir', sortDir)
    p.set('page', String(page))
    p.set('page_size', '20')
    return p.toString()
  }, [search, zoneFilter, eventFilter, dateFrom, dateTo, verificationFilter, sortDir, page])

  const exportQuery = useMemo(() => {
    const p = new URLSearchParams()
    if (search.trim()) p.set('q', search.trim())
    if (zoneFilter !== 'ALL') p.set('zone', zoneFilter)
    if (eventFilter !== 'ALL') p.set('event_type', eventFilter)
    if (dateFrom) p.set('date_from', dateFrom)
    if (dateTo) p.set('date_to', dateTo)
    if (verificationFilter !== 'ALL') p.set('verification_status', verificationFilter)
    p.set('sort_dir', sortDir)
    return p.toString()
  }, [search, zoneFilter, eventFilter, dateFrom, dateTo, verificationFilter, sortDir])

  const [data, err, refresh] = usePoll(
    (signal) => api(`/api/global-live/evidence/list?${listQuery}`, { signal }),
    5000,
    [listQuery],
    `evidence-page:list:${listQuery}`,
  )

  const items = Array.isArray(data?.items) ? data.items : []
  const summary = data?.summary || {
    total_images: items.length,
    filtered_captures: items.length,
    baskets_with_evidence: new Set(items.map((i) => i.basket_id).filter(Boolean)).size,
    missing_failed: 0,
  }
  const totalPages = data?.pages ?? 1

  const toggleSelect = (id) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
  }

  const clearFilters = () => {
    setSearch('')
    setZoneFilter('ALL')
    setEventFilter('ALL')
    setDateFrom('')
    setDateTo('')
    setVerificationFilter('ALL')
    setSortDir('desc')
    setPage(1)
  }

  async function handleBulkZip() {
    if (selectedIds.length === 0) return
    setZipBusy(true)
    setZipError('')
    try {
      const res = await api('/api/global-live/evidence/export.zip', {
        method: 'POST',
        json: { evidence_ids: selectedIds },
      })
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `RCPL_Evidence_Selected_${selectedIds.length}.zip`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch (e) {
      setZipError(e?.message || 'Unable to export selected images')
    } finally {
      setZipBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / IMAGE EVIDENCE"
        title="Basket Image Capture"
        subtitle="HD original-resolution frame evidence captured on confirmed Zone Entry and Zone Exit events."
      >
        <div className="flex flex-wrap items-center gap-2">
          <a
            href={`/api/global-live/evidence/export.xlsx?${exportQuery}`}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#FC5C02] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#e05202]"
          >
            <Download size={14} />
            Export Excel
          </a>
          <a
            href={`/api/global-live/evidence/export.csv?${exportQuery}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 bg-white/10 px-3 py-1.5 text-xs font-bold text-white hover:bg-white/20"
          >
            <FileSpreadsheet size={14} />
            Export CSV
          </a>
          {selectedIds.length > 0 && (
            <button
              type="button"
              onClick={handleBulkZip}
              disabled={zipBusy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#FC5C02] bg-[#171717] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#FC5C02] disabled:opacity-50"
            >
              <Download size={14} />
              {zipBusy ? 'Zipping...' : `Download ZIP (${selectedIds.length})`}
            </button>
          )}
        </div>
      </PageHeader>

      {err && (
        <Banner kind="error">
          <div className="flex items-center justify-between gap-2">
            <span>Evidence API error: {err}</span>
            <button type="button" onClick={() => refresh?.()} className="rounded border px-2 py-0.5 text-xs font-bold">Retry</button>
          </div>
        </Banner>
      )}
      {zipError && <Banner kind="error">{zipError}</Banner>}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-xl border border-[#E5E7EB] bg-white p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-[#667085]">Total Images</div>
          <div className="mt-1 text-2xl font-extrabold text-[#202124]">{summary.total_images}</div>
        </div>
        <div className="rounded-xl border border-[#E5E7EB] bg-white p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-[#667085]">Filtered Captures</div>
          <div className="mt-1 text-2xl font-extrabold text-[#FC5C02]">{summary.filtered_captures}</div>
        </div>
        <div className="rounded-xl border border-[#E5E7EB] bg-white p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-[#667085]">Baskets With Evidence</div>
          <div className="mt-1 text-2xl font-extrabold text-[#16A34A]">{summary.baskets_with_evidence}</div>
        </div>
        <div className="rounded-xl border border-[#E5E7EB] bg-white p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-[#667085]">Missing / Failed</div>
          <div className="mt-1 text-2xl font-extrabold text-[#DC2626]">{summary.missing_failed}</div>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2.5 rounded-xl border border-[#E5E7EB] bg-white p-4">
        <div className="relative min-w-[210px] flex-1">
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[#667085]" />
          <input
            type="text"
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1) }}
            placeholder="Search Basket ID, Batch ID, Camera, or Evidence ID..."
            className="input w-full pl-9"
          />
        </div>
        <select value={zoneFilter} onChange={(e) => { setZoneFilter(e.target.value); setPage(1) }} aria-label="Filter by zone" className="input">
          <option value="ALL">All Zones (Z1–Z7)</option>
          {['Z1', 'Z2', 'Z3', 'Z4', 'Z5', 'Z6', 'Z7'].map((z) => (
            <option key={z} value={z}>{z}</option>
          ))}
        </select>
        <select value={eventFilter} onChange={(e) => { setEventFilter(e.target.value); setPage(1) }} aria-label="Filter by capture type" className="input">
          <option value="ALL">All Capture Types</option>
          <option value="ZONE_ENTER">Entry Evidence</option>
          <option value="ZONE_EXIT">Exit Evidence</option>
        </select>
        <select value={verificationFilter} onChange={(e) => { setVerificationFilter(e.target.value); setPage(1) }} aria-label="Filter by verification status" className="input">
          <option value="ALL">All Verification</option>
          <option value="SAVED SUCCESSFULLY">Saved Successfully</option>
          <option value="MISSING EVIDENCE">Missing Evidence</option>
          <option value="CAPTURE FAILED">Capture Failed</option>
          <option value="FILE CORRUPTED">File Corrupted</option>
        </select>
        <input
          type="date"
          aria-label="From date"
          value={dateFrom}
          onChange={(e) => { setDateFrom(e.target.value); setPage(1) }}
          className="input"
        />
        <input
          type="date"
          aria-label="To date"
          value={dateTo}
          onChange={(e) => { setDateTo(e.target.value); setPage(1) }}
          className="input"
        />
        <button
          type="button"
          onClick={() => { setSortDir((d) => (d === 'desc' ? 'asc' : 'desc')); setPage(1) }}
          className="rounded-lg border border-[#E5E7EB] bg-[#F5F6F8] px-3 py-2 text-xs font-bold text-[#202124] hover:border-[#FC5C02]"
        >
          {sortDir === 'desc' ? 'Newest First' : 'Oldest First'}
        </button>
        <button
          type="button"
          onClick={clearFilters}
          className="rounded-lg border border-[#E5E7EB] bg-white px-3 py-2 text-xs font-semibold text-[#667085] hover:border-[#FC5C02]"
        >
          Clear Filters
        </button>
      </div>

      {items.length === 0 ? (
        <div className="rounded-xl border border-dashed border-[#E5E7EB] bg-white p-12 text-center text-[#667085]">
          <ImageIcon size={32} className="mx-auto mb-2 text-slate-400" />
          <div className="font-semibold text-[#202124]">No Basket Image Evidence Recorded</div>
          <p className="mt-1 text-xs">HD frames are captured automatically when baskets confirm Zone Entry or Zone Exit.</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-5">
          {items.map((item, idx) => {
            const isSelected = selectedIds.includes(item.id)
            return (
              <article key={item.id} className="overflow-hidden rounded-xl border border-[#E5E7EB] bg-white transition hover:border-[#FC5C02]/70">
                <div className="relative aspect-video bg-[#181818]">
                  <button
                    type="button"
                    onClick={() => setLightboxIdx(idx)}
                    className="block h-full w-full text-left"
                    aria-label={`Open full view for evidence ${item.id}`}
                  >
                    {item.image_url ? (
                      <img src={item.image_url} alt={`${item.basket_id} ${item.zone_id}`} className="h-full w-full object-cover" loading="lazy" />
                    ) : (
                      <div className="flex h-full items-center justify-center text-xs text-slate-400">
                        <Camera size={20} className="mr-1.5" /> {item.capture_status || 'Unavailable'}
                      </div>
                    )}
                  </button>
                  <span className="pointer-events-none absolute left-2 top-2 rounded bg-[#202124]/90 px-2 py-0.5 text-[10px] font-bold text-white">
                    {item.event_type === 'ZONE_EXIT' ? 'EXIT' : 'ENTRY'}
                  </span>
                  <label className="absolute right-2 top-2 inline-flex cursor-pointer items-center rounded bg-black/60 p-1">
                    <input
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => toggleSelect(item.id)}
                      aria-label={`Select evidence ${item.id}`}
                    />
                  </label>
                </div>
                <div className="space-y-1 p-3 text-xs">
                  <div className="flex items-center justify-between gap-1">
                    {item.basket_id ? (
                      <button
                        type="button"
                        onClick={() => setGalleryBasketId(item.basket_id)}
                        className="truncate font-bold text-[#FC5C02] hover:underline"
                        title="Open Basket Evidence Gallery & Timeline"
                      >
                        {item.basket_id}
                      </button>
                    ) : (
                      <span className="font-bold text-neutral-500">UNRESOLVED</span>
                    )}
                    <span className="shrink-0 font-mono text-[10px] text-neutral-500">#{item.id}</span>
                  </div>
                  <div className="truncate text-[#667085]">{item.batch_id || 'Unassigned'}</div>
                  <div className="text-[#667085]">{item.event_type} · {item.zone_id} · {item.camera_id}</div>
                  <div className="text-[#667085]">{item.captured_at || 'Not Available'}</div>
                  <div className="flex items-center justify-between text-[11px] text-[#667085]">
                    <span>{item.width && item.height ? `${item.width} × ${item.height}` : 'Not Available'}</span>
                    <span className="font-semibold text-[#171717]">{item.verification_status || item.capture_status}</span>
                  </div>
                  <div className="flex gap-1.5 pt-1.5">
                    <button
                      type="button"
                      onClick={() => setLightboxIdx(idx)}
                      className="flex-1 rounded-lg bg-[#202124] px-2 py-1.5 text-center text-[11px] font-semibold text-white hover:bg-[#FC5C02]"
                    >
                      Full View
                    </button>
                    <button
                      type="button"
                      disabled={!item.basket_id}
                      onClick={() => item.basket_id && setCompareTarget({ basketId: item.basket_id, zoneId: item.zone_id })}
                      className="rounded-lg border border-[#E5E7EB] bg-[#F5F6F8] px-2 py-1.5 text-[11px] font-semibold text-[#202124] hover:border-[#FC5C02] disabled:opacity-40"
                    >
                      Compare
                    </button>
                  </div>
                </div>
              </article>
            )
          })}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#667085]">
        <span>Showing {items.length} of {summary.filtered_captures} matching captures</span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            className="rounded border border-[#E5E7EB] bg-white px-3 py-1 font-semibold disabled:opacity-40"
          >
            Previous
          </button>
          <span>Page {page} of {totalPages}</span>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            className="rounded border border-[#E5E7EB] bg-white px-3 py-1 font-semibold disabled:opacity-40"
          >
            Next
          </button>
        </div>
      </div>

      {lightboxIdx !== null && (
        <EvidenceLightbox
          items={items}
          initialIndex={lightboxIdx}
          onClose={() => setLightboxIdx(null)}
        />
      )}

      {compareTarget && (
        <EvidenceCompareModal
          basketId={compareTarget.basketId}
          initialZoneId={compareTarget.zoneId}
          onClose={() => setCompareTarget(null)}
        />
      )}

      {galleryBasketId && (
        <BasketEvidenceGalleryModal
          basketId={galleryBasketId}
          onClose={() => setGalleryBasketId(null)}
        />
      )}
    </div>
  )
}
