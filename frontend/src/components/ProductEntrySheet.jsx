import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api.jsx'
import { Banner } from './ui.jsx'

const EMPTY_PART = () => ({ part_no: '', part_name: '' })

const EMPTY_PARAMS = () => ({
  recipe_name: 'Standard Process',
  effective_date: new Date().toISOString().slice(0, 10),
  notes: '',
  resin_ratio_ltr: '',
  resin_ratio_gm: '',
  dry_cycle_min: '',
  dry_vacuum_hg: '',
  wet_resin_level: '',
  wet_cycle_min: '',
  pressure_kgcm2: '',
  pressure_cycle_min: '',
  drain_curing_min: '',
  cold_wash_min: '',
  hot_cure_temp: '',
  hot_cure_min: '',
})

const PARAM_GROUPS = [
  {
    title: 'Resin & Vazza',
    fields: [
      ['resin_ratio_ltr', 'Resin Litre', 'number'],
      ['resin_ratio_gm', 'Vazza Gram', 'number'],
    ],
  },
  {
    title: 'Dry Vacuum',
    fields: [
      ['dry_cycle_min', 'Dry Vacuum Cycle Time (MIN)', 'number'],
      ['dry_vacuum_hg', 'Vacuum Pressure (HG)', 'text'],
    ],
  },
  {
    title: 'Resin Level',
    fields: [
      ['wet_resin_level', 'Resin Level (1 inch above)', 'text'],
    ],
  },
  {
    title: 'Wet Vacuum',
    fields: [
      ['wet_cycle_min', 'Wet Vacuum Cycle Time (MIN)', 'number'],
    ],
  },
  {
    title: 'Pressure',
    fields: [
      ['pressure_kgcm2', 'Pressure (KG/CM²)', 'number'],
      ['pressure_cycle_min', 'Pressure Cycle Time (MIN)', 'number'],
    ],
  },
  {
    title: 'Drain Tank',
    fields: [
      ['drain_curing_min', 'Drain Tank Resin Curing Time (MIN)', 'number'],
    ],
  },
  {
    title: 'Cold Wash',
    fields: [
      ['cold_wash_min', 'Cold Wash Cycle Time (MIN)', 'number'],
    ],
  },
  {
    title: 'Hot Cure',
    fields: [
      ['hot_cure_temp', 'Hot Cure Water Temperature (°C)', 'number'],
      ['hot_cure_min', 'Hot Cure Cycle Time (MIN)', 'number'],
    ],
  },
]

const friendlySaveError = (err) => {
  console.error('[ProductEntrySheet] save failed:', err)
  const raw = String(err?.message || err || '')
  if (raw.includes('int_parsing') && raw.includes('"products"')) {
    return 'Product Master API is unreachable because the running backend server is still using an older route configuration. Please restart the backend server.'
  }
  if (err?.status === 401) return 'Your login session has expired. Please sign in again.'
  if (err?.status === 403) return 'You do not have permission to register products.'
  if (raw.startsWith('[') && raw.includes('"msg"')) {
    try {
      const arr = JSON.parse(raw)
      if (Array.isArray(arr)) return arr.map((x) => x?.msg || 'Invalid input').join('; ')
    } catch { /* ignore */ }
  }
  return raw || 'Unable to save product. Please verify your entries and try again.'
}

export default function ProductEntrySheet({ open, onClose, onSaved }) {
  const [parts, setParts] = useState([EMPTY_PART()])
  const [description, setDescription] = useState('')
  const [params, setParams] = useState(EMPTY_PARAMS)
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  useEffect(() => {
    if (open) {
      setParts([EMPTY_PART()])
      setDescription('')
      setParams(EMPTY_PARAMS())
      setDirty(false)
      setErr('')
    }
  }, [open])

  const requestClose = () => {
    if (busy) return
    if (dirty && !window.confirm('Unsaved product entries will be lost. Close this entry sheet?')) return
    onClose?.()
  }

  useEffect(() => {
    if (!open) return undefined
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKey = (e) => {
      if (e.key === 'Escape' && !busy) requestClose()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = prev
      window.removeEventListener('keydown', onKey)
    }
  }, [open, busy, dirty])

  if (!open) return null

  const updatePart = (idx, key, val) => {
    setDirty(true)
    setParts((prev) => prev.map((row, i) => (i === idx ? { ...row, [key]: val } : row)))
  }

  const addPart = () => {
    setDirty(true)
    setParts((prev) => [...prev, EMPTY_PART()])
  }

  const removePart = (idx) => {
    if (parts.length <= 1) return
    setDirty(true)
    setParts((prev) => prev.filter((_, i) => i !== idx))
  }

  const setParam = (k, v) => {
    setDirty(true)
    setParams((prev) => ({ ...prev, [k]: v }))
  }

  const handleSave = async () => {
    if (busy) return
    setErr('')
    const cleaned = parts
      .map((row, idx) => ({ idx: idx + 1, part_no: row.part_no.trim(), part_name: row.part_name.trim() }))
      .filter((row) => row.part_no || row.part_name)
    if (cleaned.length === 0) {
      return setErr('At least one Part Number and Part Name pair is required.')
    }
    const incomplete = cleaned.find((r) => !r.part_no || !r.part_name)
    if (incomplete) {
      return setErr(`Part ${incomplete.idx}: both Part Number and Part Name are required.`)
    }
    const seen = new Set()
    for (const r of cleaned) {
      const k = r.part_no.toLowerCase()
      if (seen.has(k)) {
        return setErr(`Duplicate Part Number "${r.part_no}" entered. Each Part Number must be unique.`)
      }
      seen.add(k)
    }

    setBusy(true)
    try {
      const primary = cleaned[0]
      const saved = await api('/api/digital-log/products', {
        json: {
          part_no: primary.part_no,
          part_name: primary.part_name,
          parts: cleaned.map(({ part_no, part_name }) => ({ part_no, part_name })),
          description: description.trim(),
          recipe: params,
        },
      })
      setDirty(false)
      onSaved?.(saved, cleaned.length)
      onClose?.()
    } catch (e) {
      setErr(friendlySaveError(e))
    } finally {
      setBusy(false)
    }
  }

  return createPortal(
    <div
      className="fixed inset-0 z-[1100] flex items-center justify-center bg-slate-950/75 p-2 sm:p-4 print:hidden"
      role="dialog"
      aria-modal="true"
      aria-label="PRODUCT & PROCESS MASTER ENTRY SHEET"
    >
      <div
        className="flex h-[94vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-slate-300 bg-[#F5F6F8] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Fixed Header */}
        <div className="flex shrink-0 items-center justify-between border-b border-slate-700 bg-[#171717] px-5 py-3.5 text-white">
          <div className="text-left">
            <div className="text-xs font-semibold tracking-wider text-[#F28C45]">ROOTS CAST PRIVATE LTD., COIMBATORE</div>
            <h2 className="text-base font-bold sm:text-lg">PRODUCT &amp; PROCESS MASTER ENTRY SHEET</h2>
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={requestClose}
            className="rounded-lg border border-white/25 px-3 py-1.5 text-xs font-semibold hover:bg-white/10 disabled:opacity-40"
          >
            Close
          </button>
        </div>

        {/* Scrollable Sheet Body */}
        <div className="flex-1 space-y-4 overflow-y-auto p-4 sm:p-6">
          {err && <Banner kind="error">{err}</Banner>}

          {/* SECTION 1 – PRODUCT DETAILS */}
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2">
              <div>
                <h3 className="text-sm font-bold uppercase tracking-wide text-[#171717]">Section 1 – Product Details</h3>
                <p className="text-xs text-slate-500">Enter one or multiple independent Part Number / Part Name pairs.</p>
              </div>
              <button type="button" className="btn btn-amber !py-1.5 text-xs font-semibold" onClick={addPart}>
                + ADD ANOTHER PART
              </button>
            </div>

            <div className="space-y-2.5">
              {parts.map((row, idx) => (
                <div key={idx} className="grid items-end gap-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3 sm:grid-cols-[auto_1fr_1.4fr_auto]">
                  <div className="pb-2 text-xs font-bold text-slate-600 whitespace-nowrap">Part {idx + 1}</div>
                  <div>
                    <label className="label">Part Number *</label>
                    <input
                      className="input w-full bg-white"
                      value={row.part_no}
                      onChange={(e) => updatePart(idx, 'part_no', e.target.value)}
                      placeholder="Enter Part Number"
                    />
                  </div>
                  <div>
                    <label className="label">Part Name *</label>
                    <input
                      className="input w-full bg-white"
                      value={row.part_name}
                      onChange={(e) => updatePart(idx, 'part_name', e.target.value)}
                      placeholder="Enter Part Name"
                    />
                  </div>
                  <button
                    type="button"
                    disabled={parts.length <= 1 || busy}
                    onClick={() => removePart(idx)}
                    className="btn btn-ghost !py-2 text-xs text-red-600 disabled:opacity-30"
                  >
                    Remove
                  </button>
                </div>
              ))}
            </div>

            <div>
              <label className="label">Description (optional)</label>
              <input
                className="input w-full"
                value={description}
                onChange={(e) => { setDirty(true); setDescription(e.target.value) }}
                placeholder="Optional product description"
              />
            </div>
          </section>

          {/* SECTION 2 – PROCESS PARAMETERS */}
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-4">
            <div className="border-b border-slate-200 pb-2">
              <h3 className="text-sm font-bold uppercase tracking-wide text-[#171717]">Section 2 – Process Parameters</h3>
              <p className="text-xs text-slate-500">Leave any parameter blank if it is not configured for this product.</p>
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="label">PROCESS VERSION NAME</label>
                <input className="input w-full" value={params.recipe_name} onChange={(e) => setParam('recipe_name', e.target.value)} />
              </div>
              <div>
                <label className="label">Effective Date</label>
                <input type="date" className="input w-full" value={params.effective_date} onChange={(e) => setParam('effective_date', e.target.value)} />
              </div>
              <div>
                <label className="label">Notes (optional)</label>
                <input className="input w-full" value={params.notes} onChange={(e) => setParam('notes', e.target.value)} />
              </div>
            </div>

            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
              {PARAM_GROUPS.map((grp) => (
                <div key={grp.title} className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2">
                  <div className="text-xs font-bold uppercase tracking-wide text-[#171717] border-b border-slate-200 pb-1">
                    {grp.title}
                  </div>
                  <div className="space-y-2">
                    {grp.fields.map(([k, label, type]) => (
                      <div key={k}>
                        <label className="label">{label}</label>
                        <input
                          type={type}
                          step={type === 'number' ? 'any' : undefined}
                          className="input w-full bg-white"
                          placeholder="Blank if not configured"
                          value={params[k] || ''}
                          onChange={(e) => setParam(k, e.target.value)}
                        />
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </section>
        </div>

        {/* Sticky Section 3 – Actions */}
        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-slate-300 bg-white px-5 py-3">
          <div className="text-xs font-medium text-slate-500">
            {dirty ? '● Unsaved entries' : 'Ready to enter product details'}
          </div>
          <div className="flex items-center gap-2">
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={requestClose}>
              CANCEL
            </button>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={handleSave}>
              {busy ? 'SAVING...' : 'SAVE PRODUCT'}
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}
