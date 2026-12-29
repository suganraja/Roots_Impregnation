import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api.jsx'
import { Banner } from './ui.jsx'
import ProductEntrySheet from './ProductEntrySheet.jsx'

const EMPTY_PART = () => ({ part_no: '', part_name: '' })

const EMPTY_PARAMS = {
  recipe_name: 'Standard Process',
  effective_date: '',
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
}

// Exact order and labels matching ROOTS CAST PRIVATE LTD. IMPREGNATION PROCESS LOG SHEET
const PROCESS_FIELDS = [
  ['resin_ratio_ltr', 'Resin Litre', 'number'],
  ['resin_ratio_gm', 'Vazza Gram', 'number'],
  ['dry_cycle_min', 'Dry Vacuum Cycle Time (MIN)', 'number'],
  ['dry_vacuum_hg', 'Vacuum Pressure (HG)', 'text'],
  ['wet_resin_level', 'Resin Level (1 inch above)', 'text'],
  ['wet_cycle_min', 'Wet Vacuum Cycle Time (MIN)', 'number'],
  ['pressure_kgcm2', 'Pressure (KG/CM²)', 'number'],
  ['pressure_cycle_min', 'Pressure Cycle Time (MIN)', 'number'],
  ['drain_curing_min', 'Drain Tank Resin Curing Time (MIN)', 'number'],
  ['cold_wash_min', 'Cold Wash Cycle Time (MIN)', 'number'],
  ['hot_cure_temp', 'Hot Cure Water Temperature (°C)', 'number'],
  ['hot_cure_min', 'Hot Cure Cycle Time (MIN)', 'number'],
]

const getPartsOf = (p) => {
  if (Array.isArray(p?.parts) && p.parts.length > 0) {
    return p.parts.map((pt) => ({ part_no: pt.part_no || '', part_name: pt.part_name || '' }))
  }
  return [{ part_no: p?.part_no || '', part_name: p?.part_name || '' }]
}

const fmtVal = (v) => (v === undefined || v === null || String(v).trim() === '' ? 'NOT CONFIGURED' : String(v))

const friendlyError = (err, context = 'request') => {
  console.error(`[ProductMaster] ${context} failed:`, err)
  const raw = String(err?.message || err || '')
  if (raw.includes('int_parsing') && raw.includes('"products"')) {
    return 'Product Master API is unreachable because the running backend server is still using an older route configuration. Please restart the backend server (uvicorn) and click Retry.'
  }
  if (err?.status === 401) {
    return 'Your login session has expired. Please sign in again.'
  }
  if (err?.status === 403) {
    return 'You do not have permission to perform this action.'
  }
  if (raw.startsWith('[') && raw.includes('"msg"')) {
    try {
      const parsed = JSON.parse(raw)
      if (Array.isArray(parsed)) {
        return parsed.map((item) => item?.msg || 'Invalid input').join('; ')
      }
    } catch {
      /* fall through */
    }
  }
  return raw || 'Unable to complete the request. Please try again.'
}

export default function ProductRecipeManager({ open, onClose, onChanged }) {
  const [products, setProducts] = useState([])
  const [search, setSearch] = useState('')
  const [includeInactive, setIncludeInactive] = useState(true)
  const [mode, setMode] = useState('list') // list | view | create | edit | new-version | history
  const [selected, setSelected] = useState(null)
  const [history, setHistory] = useState([])
  const [parts, setParts] = useState([EMPTY_PART()])
  const [description, setDescription] = useState('')
  const [params, setParams] = useState(EMPTY_PARAMS)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  const [entryOpen, setEntryOpen] = useState(false)

  const load = async (q = search, inc = includeInactive) => {
    try {
      const qs = new URLSearchParams()
      if (q.trim()) qs.set('q', q.trim())
      if (inc) qs.set('include_inactive', 'true')
      const query = qs.toString()
      const d = await api(query ? `/api/digital-log/products?${query}` : '/api/digital-log/products')
      setProducts(d?.items || [])
    } catch (e) {
      setProducts([])
      setMsg({ kind: 'error', text: friendlyError(e, 'load products'), retry: true })
    }
  }

  useEffect(() => {
    if (open) {
      setMode('list')
      setMsg(null)
      load('', true)
    }
  }, [open])

  // Lock background page scroll and allow Escape to close when not saving
  useEffect(() => {
    if (!open) return undefined
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKeyDown = (e) => {
      if (e.key === 'Escape' && !busy) onClose?.()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => {
      document.body.style.overflow = prevOverflow
      window.removeEventListener('keydown', onKeyDown)
    }
  }, [open, busy, onClose])

  if (!open) return null

  const updatePart = (idx, key, val) => {
    setParts((prev) => prev.map((row, i) => (i === idx ? { ...row, [key]: val } : row)))
  }

  const addPartRow = () => setParts((prev) => [...prev, EMPTY_PART()])

  const removePartRow = (idx) => {
    setParts((prev) => (prev.length <= 1 ? prev : prev.filter((_, i) => i !== idx)))
  }

  const validateParts = () => {
    const cleaned = parts
      .map((row, idx) => ({ idx: idx + 1, part_no: row.part_no.trim(), part_name: row.part_name.trim() }))
      .filter((row) => row.part_no || row.part_name)
    if (cleaned.length === 0) {
      return { error: 'At least one Part Number and Part Name pair is required.' }
    }
    const incomplete = cleaned.find((r) => !r.part_no || !r.part_name)
    if (incomplete) {
      return { error: `Part Row ${incomplete.idx}: both Part Number and Part Name are required.` }
    }
    const seen = new Set()
    for (const r of cleaned) {
      const key = r.part_no.toLowerCase()
      if (seen.has(key)) {
        return { error: `Duplicate Part Number "${r.part_no}" found in Part Details.` }
      }
      seen.add(key)
    }
    return { cleaned: cleaned.map(({ part_no, part_name }) => ({ part_no, part_name })) }
  }

  const startCreate = () => {
    setMsg(null)
    setEntryOpen(true)
  }

  const handleEntrySaved = async (saved, partCount) => {
    const label = saved?.part_no || 'Product'
    setMsg({ kind: 'ok', text: `Saved ${label} (${partCount} part pair${partCount === 1 ? '' : 's'}) to Product Master.` })
    await load()
    onChanged?.()
    setMode('list')
  }

  const startEdit = async (p) => {
    setMsg(null)
    try {
      const detail = await api(`/api/digital-log/products/${p.id}`)
      setSelected(detail)
      setParts(getPartsOf(detail))
      setDescription(detail.description || '')
      setMode('edit')
    } catch {
      setSelected(p)
      setParts(getPartsOf(p))
      setDescription(p.description || '')
      setMode('edit')
    }
  }

  const openView = async (p) => {
    setMsg(null)
    try {
      const detail = await api(`/api/digital-log/products/${p.id}`)
      setSelected(detail)
      setHistory(detail.recipes || [])
      setMode('view')
    } catch (e) {
      setMsg({ kind: 'error', text: friendlyError(e, 'view product') })
    }
  }

  const startUpdateParams = (p) => {
    setSelected(p)
    const lr = p.latest_recipe || {}
    setParams({
      ...EMPTY_PARAMS,
      ...(lr.params || {}),
      recipe_name: lr.recipe_name || 'Standard Process',
      effective_date: new Date().toISOString().slice(0, 10),
      notes: '',
    })
    setMsg(null)
    setMode('new-version')
  }

  const openHistory = async (p) => {
    setSelected(p)
    setMsg(null)
    try {
      const d = await api(`/api/digital-log/products/${p.id}/recipes`)
      setHistory(d?.items || [])
      setMode('history')
    } catch (e) {
      setMsg({ kind: 'error', text: friendlyError(e, 'load history') })
    }
  }

  const saveCreate = async () => {
    const check = validateParts()
    if (check.error) return setMsg({ kind: 'error', text: check.error })
    setBusy(true)
    try {
      const primary = check.cleaned[0]
      await api('/api/digital-log/products', {
        json: {
          part_no: primary.part_no,
          part_name: primary.part_name,
          parts: check.cleaned,
          description: description.trim(),
          recipe: params,
        },
      })
      setMsg({
        kind: 'ok',
        text: `Saved ${check.cleaned.length} part pair(s) under ${primary.part_no}.`,
      })
      await load()
      onChanged?.()
      setMode('list')
    } catch (e) {
      setMsg({ kind: 'error', text: friendlyError(e, 'save product') })
    } finally {
      setBusy(false)
    }
  }

  const saveEdit = async () => {
    const check = validateParts()
    if (check.error) return setMsg({ kind: 'error', text: check.error })
    setBusy(true)
    try {
      await api(`/api/digital-log/products/${selected.id}`, {
        method: 'PUT',
        json: { parts: check.cleaned, description: description.trim() },
      })
      setMsg({ kind: 'ok', text: `Updated ${check.cleaned.map((x) => x.part_no).join(', ')}.` })
      await load()
      onChanged?.()
      setMode('list')
    } catch (e) {
      setMsg({ kind: 'error', text: friendlyError(e, 'update product') })
    } finally {
      setBusy(false)
    }
  }

  const toggleActive = async (p) => {
    try {
      await api(`/api/digital-log/products/${p.id}`, {
        method: 'PUT',
        json: { is_active: !p.is_active },
      })
      setMsg({ kind: 'ok', text: `${p.part_no} marked ${!p.is_active ? 'Active' : 'Inactive'}.` })
      await load()
      onChanged?.()
    } catch (e) {
      setMsg({ kind: 'error', text: friendlyError(e, 'toggle status') })
    }
  }

  const saveNewVersion = async () => {
    setBusy(true)
    try {
      const r = await api(`/api/digital-log/products/${selected.id}/recipes`, { json: params })
      setMsg({ kind: 'ok', text: `Updated process parameters (${r.version_label}) for ${selected.part_no}.` })
      await load()
      onChanged?.()
      setMode('list')
    } catch (e) {
      setMsg({ kind: 'error', text: friendlyError(e, 'save process parameters') })
    } finally {
      setBusy(false)
    }
  }

  const isFormMode = mode === 'edit' || mode === 'new-version'

  return createPortal(
    <>
    <div
      className="fixed inset-0 z-[1000] flex items-center justify-center bg-slate-950/65 p-4 print:hidden"
      role="dialog"
      aria-modal="true"
      aria-label="PRODUCT & PROCESS MASTER"
    >
      <div
        className={`flex max-h-[90vh] w-full flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl ${isFormMode ? 'max-w-4xl' : 'max-w-[96vw]'}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex shrink-0 items-center justify-between border-b bg-[#171717] px-5 py-3 text-white">
          <div>
            <h2 className="text-base font-bold">PRODUCT &amp; PROCESS MASTER</h2>
            <p className="text-xs text-neutral-300">IMPREGNATION PROCESS LOG SHEET — Permanent part &amp; process parameter storage.</p>
          </div>
          <button type="button" disabled={busy} onClick={onClose} className="rounded-lg border border-white/20 px-3 py-1 text-xs font-semibold hover:bg-white/10 disabled:opacity-40">Close</button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {msg && (
            <Banner kind={msg.kind}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span>{msg.text}</span>
                {msg.retry && (
                  <button
                    type="button"
                    className="rounded border border-current px-2.5 py-0.5 text-xs font-semibold hover:bg-black/5"
                    onClick={() => { setMsg(null); load(search, includeInactive) }}
                  >
                    Retry
                  </button>
                )}
              </div>
            </Banner>
          )}

          {mode === 'list' && (
            <>
              <div className="flex flex-wrap items-end gap-3">
                <div className="min-w-[240px] flex-1">
                  <label className="label">Search Part Number / Part Name</label>
                  <input
                    className="input w-full"
                    value={search}
                    onChange={(e) => { setSearch(e.target.value); load(e.target.value, includeInactive) }}
                    placeholder="Search any Part Number or Part Name..."
                  />
                </div>
                <label className="flex items-center gap-2 pb-2 text-xs font-semibold text-slate-600">
                  <input
                    type="checkbox"
                    checked={includeInactive}
                    onChange={(e) => { setIncludeInactive(e.target.checked); load(search, e.target.checked) }}
                  />
                  Show Inactive
                </label>
                <button type="button" className="btn btn-primary" onClick={startCreate}>+ Add Product</button>
              </div>

              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="min-w-[1550px] w-full text-left text-xs">
                  <thead className="bg-slate-100 text-[#171717]">
                    <tr>
                      <th className="px-2.5 py-2 whitespace-nowrap">Part Number</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Part Name</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Resin Litre</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Vazza Gram</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Dry Vacuum Cycle Time</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Vacuum Pressure</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Resin Level</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Wet Vacuum Cycle Time</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Pressure</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Pressure Cycle Time</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Drain Tank Curing Time</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Cold Wash Cycle Time</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Hot Cure Water Temp</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Hot Cure Cycle Time</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">LATEST PROCESS VERSION</th>
                      <th className="px-2.5 py-2 whitespace-nowrap">Status</th>
                      <th className="px-2.5 py-2 text-right whitespace-nowrap">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {products.length === 0 && (
                      <tr><td colSpan="17" className="py-6 text-center text-slate-400">No products registered yet. Click &quot;+ Add Product&quot; to register one.</td></tr>
                    )}
                    {products.flatMap((p) => {
                      const lr = p.latest_recipe
                      const pr = lr?.params || {}
                      const partList = getPartsOf(p)
                      return partList.map((pt, ptIdx) => (
                        <tr key={`${p.id}-${pt.part_no}-${ptIdx}`} className="hover:bg-slate-50">
                          <td className="px-2.5 py-2 font-mono font-bold text-[#171717] whitespace-nowrap">{pt.part_no}</td>
                          <td className="px-2.5 py-2 font-medium whitespace-nowrap">{pt.part_name}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.resin_ratio_ltr)}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.resin_ratio_gm)}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.dry_cycle_min)}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.dry_vacuum_hg)}</td>
                          <td className="px-2.5 py-2 whitespace-nowrap">{fmtVal(pr.wet_resin_level)}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.wet_cycle_min)}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.pressure_kgcm2)}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.pressure_cycle_min)}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.drain_curing_min)}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.cold_wash_min)}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.hot_cure_temp)}</td>
                          <td className="px-2.5 py-2 font-mono whitespace-nowrap">{fmtVal(pr.hot_cure_min)}</td>
                          <td className="px-2.5 py-2 whitespace-nowrap">
                            {lr ? `${lr.recipe_name} (${lr.version_label})` : 'NOT CONFIGURED'}
                            {partList.length > 1 && ptIdx === 0 && (
                              <span className="ml-1 rounded bg-orange-50 px-1.5 py-0.5 text-[10px] font-semibold text-orange-700">{partList.length} parts</span>
                            )}
                          </td>
                          <td className="px-2.5 py-2 whitespace-nowrap">
                            <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${p.is_active ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-200 text-slate-600'}`}>
                              {p.is_active ? 'ACTIVE' : 'INACTIVE'}
                            </span>
                          </td>
                          <td className="px-2.5 py-2 whitespace-nowrap">
                            <div className="flex flex-wrap justify-end gap-1">
                              <button type="button" className="btn btn-ghost !px-2 !py-1 text-[11px]" onClick={() => openView(p)}>View</button>
                              <button type="button" className="btn btn-ghost !px-2 !py-1 text-[11px]" onClick={() => startEdit(p)}>Edit</button>
                              <button type="button" className="btn btn-ghost !px-2 !py-1 text-[11px]" onClick={() => startUpdateParams(p)}>UPDATE PROCESS PARAMETERS</button>
                              <button type="button" className="btn btn-ghost !px-2 !py-1 text-[11px]" onClick={() => openHistory(p)}>History ({p.recipe_count})</button>
                              <button type="button" className="btn btn-ghost !px-2 !py-1 text-[11px]" onClick={() => toggleActive(p)}>{p.is_active ? 'Deactivate' : 'Activate'}</button>
                            </div>
                          </td>
                        </tr>
                      ))
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {mode === 'view' && selected && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div className="text-sm font-bold">Product Details — {selected.part_no} ({selected.part_name})</div>
                <div className="flex gap-2">
                  <button type="button" className="btn btn-ghost !py-1 text-xs" onClick={() => startEdit(selected)}>Edit</button>
                  <button type="button" className="btn btn-ghost !py-1 text-xs" onClick={() => setMode('list')}>Back to List</button>
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <div className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-600">PRODUCT DETAILS ({getPartsOf(selected).length})</div>
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {getPartsOf(selected).map((pt, i) => (
                    <div key={`${pt.part_no}-${i}`} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
                      <div className="font-mono font-bold text-[#171717]">{pt.part_no}</div>
                      <div className="text-slate-700">{pt.part_name}</div>
                    </div>
                  ))}
                </div>
                {selected.description && <p className="mt-2 text-xs text-slate-600">Description: {selected.description}</p>}
              </div>
              {selected.latest_recipe && (
                <div className="rounded-xl border border-slate-200 p-3">
                  <div className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-600">
                    LATEST PROCESS VERSION — {selected.latest_recipe.recipe_name} ({selected.latest_recipe.version_label})
                  </div>
                  <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-4 text-xs">
                    {PROCESS_FIELDS.map(([k, l]) => (
                      <div key={k} className="rounded border border-slate-100 bg-slate-50 px-2.5 py-1.5">
                        <div className="text-[11px] text-slate-500">{l}</div>
                        <div className="font-mono font-semibold text-[#171717]">{fmtVal(selected.latest_recipe.params?.[k])}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {(mode === 'create' || mode === 'edit') && (
            <div className="space-y-4">
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <div className="text-sm font-bold uppercase tracking-wide text-[#171717]">PRODUCT DETAILS</div>
                  <button type="button" className="btn btn-amber !py-1.5 text-xs" onClick={addPartRow}>+ Add Another Part</button>
                </div>

                <div className="space-y-2">
                  {parts.map((row, idx) => (
                    <div key={idx} className="grid gap-2 sm:grid-cols-[auto_1fr_1.4fr_auto] items-end rounded-lg border border-slate-200 bg-white p-2.5">
                      <div className="pb-2 text-xs font-bold text-slate-500 whitespace-nowrap">Part Row {idx + 1}</div>
                      <div>
                        <label className="label">Part Number *</label>
                        <input
                          className="input w-full"
                          value={row.part_no}
                          onChange={(e) => updatePart(idx, 'part_no', e.target.value)}
                          placeholder="Part Number"
                        />
                      </div>
                      <div>
                        <label className="label">Part Name *</label>
                        <input
                          className="input w-full"
                          value={row.part_name}
                          onChange={(e) => updatePart(idx, 'part_name', e.target.value)}
                          placeholder="Part Name"
                        />
                      </div>
                      <button
                        type="button"
                        className="btn btn-ghost !py-2 text-xs text-red-600 disabled:opacity-30"
                        disabled={parts.length <= 1}
                        onClick={() => removePartRow(idx)}
                      >
                        Remove
                      </button>
                    </div>
                  ))}
                </div>

                <div>
                  <label className="label">Description (optional)</label>
                  <input className="input w-full" value={description} onChange={(e) => setDescription(e.target.value)} />
                </div>
              </div>

              {mode === 'create' && (
                <div className="space-y-3 rounded-xl border border-slate-200 p-4">
                  <div className="text-sm font-bold uppercase tracking-wide text-[#171717]">PROCESS PARAMETERS</div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div><label className="label">PROCESS VERSION NAME</label><input className="input w-full" value={params.recipe_name} onChange={(e) => setParams({ ...params, recipe_name: e.target.value })} /></div>
                    <div><label className="label">Effective Date</label><input type="date" className="input w-full" value={params.effective_date} onChange={(e) => setParams({ ...params, effective_date: e.target.value })} /></div>
                    <div><label className="label">Notes</label><input className="input w-full" value={params.notes} onChange={(e) => setParams({ ...params, notes: e.target.value })} /></div>
                    {PROCESS_FIELDS.map(([k, l, t]) => (
                      <div key={k}>
                        <label className="label">{l}</label>
                        <input
                          type={t}
                          step={t === 'number' ? 'any' : undefined}
                          className="input w-full"
                          placeholder="Leave blank if NOT CONFIGURED"
                          value={params[k] || ''}
                          onChange={(e) => setParams({ ...params, [k]: e.target.value })}
                        />
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="flex justify-end gap-2 border-t pt-3">
                <button type="button" className="btn btn-ghost" onClick={() => setMode('list')}>Cancel</button>
                <button type="button" className="btn btn-primary" disabled={busy} onClick={mode === 'create' ? saveCreate : saveEdit}>
                  {busy ? 'Saving...' : mode === 'create' ? 'Save Product & Process Parameters' : 'Update Product'}
                </button>
              </div>
            </div>
          )}

          {mode === 'new-version' && selected && (
            <div className="space-y-4">
              <div className="text-sm font-bold uppercase tracking-wide">UPDATE PROCESS PARAMETERS — {selected.part_no} ({selected.part_name})</div>
              <div className="grid gap-3 sm:grid-cols-3">
                <div><label className="label">PROCESS VERSION NAME</label><input className="input w-full" value={params.recipe_name} onChange={(e) => setParams({ ...params, recipe_name: e.target.value })} /></div>
                <div><label className="label">Effective Date</label><input type="date" className="input w-full" value={params.effective_date} onChange={(e) => setParams({ ...params, effective_date: e.target.value })} /></div>
                <div><label className="label">Change Notes</label><input className="input w-full" value={params.notes} onChange={(e) => setParams({ ...params, notes: e.target.value })} /></div>
                {PROCESS_FIELDS.map(([k, l, t]) => (
                  <div key={k}>
                    <label className="label">{l}</label>
                    <input
                      type={t}
                      step={t === 'number' ? 'any' : undefined}
                      className="input w-full"
                      placeholder="Leave blank if NOT CONFIGURED"
                      value={params[k] || ''}
                      onChange={(e) => setParams({ ...params, [k]: e.target.value })}
                    />
                  </div>
                ))}
              </div>
              <div className="flex justify-end gap-2 border-t pt-3">
                <button type="button" className="btn btn-ghost" onClick={() => setMode('list')}>Cancel</button>
                <button type="button" className="btn btn-primary" disabled={busy} onClick={saveNewVersion}>{busy ? 'Saving...' : 'Save Process Parameters'}</button>
              </div>
            </div>
          )}

          {mode === 'history' && selected && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <div className="text-sm font-bold">Process Version History — {selected.part_no} ({selected.part_name})</div>
                <button type="button" className="btn btn-ghost !py-1 text-xs" onClick={() => setMode('list')}>Back to List</button>
              </div>
              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50">
                    <tr>
                      <th className="px-3 py-2">Version</th>
                      <th className="px-3 py-2">PROCESS VERSION NAME</th>
                      <th className="px-3 py-2">Effective</th>
                      <th className="px-3 py-2">Resin Ltr / Vazza gm</th>
                      <th className="px-3 py-2">Dry / Wet / Press</th>
                      <th className="px-3 py-2">Drain / Cold / Hot</th>
                      <th className="px-3 py-2">Created By</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {history.map((h) => (
                      <tr key={h.id}>
                        <td className="px-3 py-2 font-mono font-bold">{h.version_label}</td>
                        <td className="px-3 py-2">{h.recipe_name}</td>
                        <td className="px-3 py-2 font-mono">{h.effective_date || '—'}</td>
                        <td className="px-3 py-2 font-mono">{fmtVal(h.params?.resin_ratio_ltr)} / {fmtVal(h.params?.resin_ratio_gm)}</td>
                        <td className="px-3 py-2 font-mono">
                          {fmtVal(h.params?.dry_cycle_min)}m / {fmtVal(h.params?.wet_cycle_min)}m / {fmtVal(h.params?.pressure_cycle_min)}m
                        </td>
                        <td className="px-3 py-2 font-mono">
                          {fmtVal(h.params?.drain_curing_min)}m / {fmtVal(h.params?.cold_wash_min)}m / {fmtVal(h.params?.hot_cure_min)}m
                        </td>
                        <td className="px-3 py-2">{h.created_by || '—'} ({h.created_at || '—'})</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
    <ProductEntrySheet open={entryOpen} onClose={() => setEntryOpen(false)} onSaved={handleEntrySaved} />
    </>,
    document.body,
  )
}
