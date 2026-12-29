import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.jsx'
import { formatISTDate, formatISTTime, getISTDateInputValue } from '../time.js'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import ProductRecipeManager from '../components/ProductRecipeManager.jsx'
import ApprovalRolesModal from '../components/ApprovalRolesModal.jsx'

/**
 * Digital Dashboard — Clean digital version of the official
 * ROOTS CAST PRIVATE LTD., COIMBATORE Impregnation Process Log Sheet.
 * Permanent Product Master + Multi-Product Auto-Population + Single 4-Level Digital Signature System.
 */

const COLS = [
  { k: 'time_from', l: 'From Time', t: 'time', g: 'Time', w: 95 },
  { k: 'time_to', l: 'To Time', t: 'time', g: 'Time', w: 95 },
  { k: 'part_no', l: 'Part No', t: 'text', g: 'Part', w: 90 },
  { k: 'part_name', l: 'Part Name', t: 'text', g: 'Part', w: 155 },
  { k: 'planned_qty', l: 'Planned Qty', t: 'number', g: 'Qty', w: 85 },
  { k: 'prod_qty', l: 'Production Qty', t: 'number', g: 'Qty', w: 90 },
  { k: 'resin_ratio_ltr', l: 'Resin Litre', t: 'number', g: 'Resin & Vazza Mixing Ratio', w: 85 },
  { k: 'resin_ratio_gm', l: 'Vazza Gram', t: 'number', g: 'Resin & Vazza Mixing Ratio', w: 85 },
  { k: 'dry_cycle_min', l: 'Dry Vacuum Cycle Time (min)', t: 'number', g: 'Dry Vacuum', w: 95 },
  { k: 'dry_vacuum_hg', l: 'Vacuum Pressure (Hg)', t: 'text', g: 'Dry Vacuum', w: 95 },
  { k: 'wet_resin_level', l: 'Resin Level (1" above)', t: 'text', g: 'Wet Vacuum', w: 95 },
  { k: 'wet_cycle_min', l: 'Wet Vacuum Cycle Time (min)', t: 'number', g: 'Wet Vacuum', w: 95 },
  { k: 'pressure_kgcm2', l: 'Pressure (kg/cm²)', t: 'number', g: 'Pressure Cycle', w: 90 },
  { k: 'pressure_cycle_min', l: 'Pressure Cycle Time (min)', t: 'number', g: 'Pressure Cycle', w: 95 },
  { k: 'drain_curing_min', l: 'Drain Tank Resin Curing Time (min)', t: 'number', g: 'Drain / Cold Wash', w: 105 },
  { k: 'cold_wash_min', l: 'Cold Wash Cycle Time (min)', t: 'number', g: 'Drain / Cold Wash', w: 95 },
  { k: 'hot_cure_temp', l: 'Hot Cure Water Temp (°C)', t: 'number', g: 'Hot Cure', w: 95 },
  { k: 'hot_cure_min', l: 'Hot Cure Cycle Time (min)', t: 'number', g: 'Hot Cure', w: 90 },
  { k: 'energy_meter_reading', l: 'Energy Meter Reading', t: 'text', g: 'Energy', w: 100 },
  { k: 'air_cleaning_qty', l: 'Air Cleaning Qty', t: 'number', g: 'Final Qty (nos)', w: 85 },
  { k: 'blue_mark_qty', l: 'Blue Mark Qty', t: 'number', g: 'Final Qty (nos)', w: 85 },
  { k: 'inspection_qty', l: 'Inspection Qty', t: 'number', g: 'Final Qty (nos)', w: 85 },
]
const SUM_KEYS = ['planned_qty', 'prod_qty', 'air_cleaning_qty', 'blue_mark_qty', 'inspection_qty']
const GROUPS = COLS.reduce((a, c) => {
  const l = a[a.length - 1]
  if (l && l.g === c.g) l.n++
  else a.push({ g: c.g, n: 1 })
  return a
}, [])

const FOOT_TEXT = [
  ['resin_capacity', 'Resin actual capacity in resin tank'],
  ['idle_reason', 'Reason for idle'],
  ['chiller_temp', 'Chiller temperature (°C)'],
  ['gel_test', 'Gel test'],
]
const FOOT_RANGES = [
  ['Machine breakdown 1', 'bd1_from', 'bd1_to'],
  ['Machine breakdown 2', 'bd2_from', 'bd2_to'],
  ['Cold wash tank water changing time', 'cold_change_from', 'cold_change_to'],
  ['Hot cure tank water changing time', 'hot_change_from', 'hot_change_to'],
]
const SIGNS = [
  ['operator', 'Operator Signature'],
  ['line_leader', 'Line Leader Signature'],
  ['section_incharge', 'Section Incharge Signature'],
  ['qa', 'QA Signature'],
]

const SIGN_FONT = { fontFamily: "'Segoe Script', 'Brush Script MT', 'Lucida Handwriting', cursive", fontStyle: 'italic' }
const fmtDate = (value) => formatISTDate(value)
const fmtTime = (value) => formatISTTime(value)

const newRow = () => ({ ...Object.fromEntries(COLS.map((c) => [c.k, ''])), batch_ref: '' })
const today = () => getISTDateInputValue()
const emptySheet = () => ({
  id: null,
  log_date: today(),
  shift: 'I',
  operator_name: '',
  doc_no: 'RC-MFG-17',
  rev_status: '01 / 01.03.2018',
  rows: Array.from({ length: 10 }, newRow),
  footer: {},
  signatures: {},
  recipe_snapshot: null,
  row_snapshots: [],
  approval_workflow: { status: 'DRAFT', history: [] },
  verification: { operator_remarks: '', qa_remarks: '', rework_qty: '' },
})
const normalize = (s) => ({
  ...s,
  rows: [...s.rows.map((r) => ({ ...newRow(), ...r })), ...Array.from({ length: Math.max(0, 10 - s.rows.length) }, newRow)],
  row_snapshots: Array.isArray(s.row_snapshots) ? s.row_snapshots : [],
  approval_workflow: s.approval_workflow || { status: 'DRAFT', history: [] },
  verification: s.verification || { operator_remarks: '', qa_remarks: '', rework_qty: '' },
})
const num = (v) => parseFloat(v) || 0
const used = (r) => r.part_no || r.part_name || r.prod_qty
const toMin = (t) => {
  if (!t || typeof t !== 'string' || !t.includes(':')) return null
  const [h, m] = t.split(':').map(Number)
  if (!Number.isFinite(h) || !Number.isFinite(m) || h < 0 || h > 23 || m < 0 || m > 59) return null
  return h * 60 + m
}

export default function DigitalDashboard() {
  const [sheet, setSheet] = useState(emptySheet())
  const [history, setHistory] = useState([])
  const [dirty, setDirty] = useState(false)
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)

  // Compact Product Master state
  const [masterProducts, setMasterProducts] = useState([])
  const [productSearch, setProductSearch] = useState('')
  const [selectedProductIds, setSelectedProductIds] = useState([])
  const [productManagerOpen, setProductManagerOpen] = useState(false)

  // Single Approval / Signature state
  const [myApproval, setMyApproval] = useState({ approval_roles: [], is_admin: false, is_super_admin: false })
  const [rolesModalOpen, setRolesModalOpen] = useState(false)
  const [remarksByRole, setRemarksByRole] = useState({})
  const [rejectReason, setRejectReason] = useState('')
  const [overrideReason, setOverrideReason] = useState('')
  const [signBusy, setSignBusy] = useState(false)
  const [signErr, setSignErr] = useState('')

  const loadHistory = () => api('/api/digital-log').then(setHistory).catch(() => {})
  const loadMasterProducts = () => api('/api/digital-log/products').then((d) => setMasterProducts(d?.items || [])).catch(() => {})
  const loadMyApproval = () => api('/api/digital-log/my-approval-roles').then(setMyApproval).catch(() => {})

  useEffect(() => {
    loadHistory()
    loadMasterProducts()
    loadMyApproval()
  }, [])

  const isLocked = sheet.approval_workflow?.status === 'FINAL_APPROVED'
  const canSign = !!sheet.id && !dirty && !isLocked

  const edit = (fn) => {
    if (isLocked) return
    setSheet(fn)
    setDirty(true)
  }
  const setHead = (k) => (e) => edit((s) => ({ ...s, [k]: e.target.value }))
  const setCell = (i, k, v) => edit((s) => ({ ...s, rows: s.rows.map((r, n) => (n === i ? { ...r, [k]: v } : r)) }))
  const setFoot = (k) => (e) => edit((s) => ({ ...s, footer: { ...s.footer, [k]: e.target.value } }))
  const addRow = () => edit((s) => ({ ...s, rows: [...s.rows, newRow()] }))
  const delRow = (i) => edit((s) => ({
    ...s,
    rows: s.rows.filter((_, n) => n !== i),
    row_snapshots: (s.row_snapshots || []).filter((_, n) => n !== i),
  }))
  const dupRow = (i) => edit((s) => ({
    ...s,
    rows: [...s.rows.slice(0, i + 1), { ...s.rows[i], batch_ref: '' }, ...s.rows.slice(i + 1)],
    row_snapshots: [...(s.row_snapshots || []).slice(0, i + 1), (s.row_snapshots || [])[i] || null, ...(s.row_snapshots || []).slice(i + 1)],
  }))

  // Flatten products -> individual (part_no, part_name) selectable entries paired with their product recipe
  const selectableParts = useMemo(() => {
    const out = []
    for (const p of masterProducts) {
      const partList = Array.isArray(p.parts) && p.parts.length > 0
        ? p.parts
        : [{ part_no: p.part_no, part_name: p.part_name }]
      for (const pt of partList) {
        if (pt.is_active === false) continue
        const key = `${p.id}::${String(pt.part_no || '').trim().toLowerCase()}`
        out.push({ key, product: p, part_no: pt.part_no, part_name: pt.part_name })
      }
    }
    return out
  }, [masterProducts])

  const filteredProducts = useMemo(() => {
    const q = productSearch.trim().toLowerCase()
    if (!q) return selectableParts
    return selectableParts.filter(
      (item) =>
        String(item.part_no || '').toLowerCase().includes(q)
        || String(item.part_name || '').toLowerCase().includes(q),
    )
  }, [selectableParts, productSearch])

  const toggleProductSelect = (key) => {
    setSelectedProductIds((prev) => (prev.includes(key) ? prev.filter((id) => id !== key) : [...prev, key]))
  }

  const addSelectedToSheet = () => {
    if (isLocked) return setMsg({ kind: 'error', text: 'Final approved log sheet is locked.' })
    const chosen = selectableParts.filter((item) => selectedProductIds.includes(item.key))
    if (!chosen.length) return setMsg({ kind: 'info', text: 'Select one or more saved parts first.' })
    let added = 0
    edit((s) => {
      const nextRows = [...s.rows]
      const nextSnaps = Array.isArray(s.row_snapshots) ? [...s.row_snapshots] : []
      for (const item of chosen) {
        const p = item.product
        const partNo = String(item.part_no || '').trim()
        if (!partNo || nextRows.some((r) => String(r.part_no || '').trim().toLowerCase() === partNo.toLowerCase())) continue
        const lr = p.latest_recipe || { params: {}, version_label: 'v1', recipe_name: 'Standard Process' }
        const rp = lr.params || {}
        const emptyIdx = nextRows.findIndex((r) => !used(r))
        const rowData = {
          ...newRow(),
          part_no: partNo,
          part_name: item.part_name || '',
          resin_ratio_ltr: rp.resin_ratio_ltr || '',
          resin_ratio_gm: rp.resin_ratio_gm || '',
          dry_cycle_min: rp.dry_cycle_min || '',
          dry_vacuum_hg: rp.dry_vacuum_hg || '',
          wet_resin_level: rp.wet_resin_level || '',
          wet_cycle_min: rp.wet_cycle_min || '',
          pressure_kgcm2: rp.pressure_kgcm2 || '',
          pressure_cycle_min: rp.pressure_cycle_min || '',
          drain_curing_min: rp.drain_curing_min || '',
          cold_wash_min: rp.cold_wash_min || '',
          hot_cure_temp: rp.hot_cure_temp || '',
          hot_cure_min: rp.hot_cure_min || '',
        }
        const snap = {
          product_id: p.id,
          part_no: partNo,
          part_name: item.part_name || '',
          recipe_name: lr.recipe_name,
          recipe_version: lr.version_label,
          effective_date: lr.effective_date || '',
          params: { ...rp },
        }
        if (emptyIdx >= 0) {
          nextRows[emptyIdx] = rowData
          nextSnaps[emptyIdx] = snap
        } else {
          nextRows.push(rowData)
          nextSnaps[nextRows.length - 1] = snap
        }
        added += 1
      }
      return { ...s, rows: nextRows, row_snapshots: nextSnaps }
    })
    setSelectedProductIds([])
    setMsg({ kind: added ? 'ok' : 'info', text: added ? `${added} part(s) added to the log sheet.` : 'Selected part(s) are already in this sheet.' })
  }

  // ---------- AUTO CALCULATIONS ----------
  const totals = useMemo(() => Object.fromEntries(SUM_KEYS.map((k) => [k, sheet.rows.reduce((a, r) => a + num(r[k]), 0)])), [sheet.rows])
  const summary = useMemo(() => {
    const m = new Map()
    sheet.rows.forEach((r) => {
      if (!(r.part_no || r.part_name) || r.prod_qty === '') return
      const key = `${r.part_no.trim()}|${r.part_name.trim()}`
      m.set(key, (m.get(key) || 0) + num(r.prod_qty))
    })
    return [...m.entries()].map(([k, q]) => ({ part_no: k.split('|')[0], part_name: k.split('|')[1], qty: q }))
  }, [sheet.rows])
  const autoBatches = sheet.rows.filter(used).length
  const autoRunHrs = useMemo(() => {
    let mins = 0
    let any = false
    sheet.rows.forEach((r) => {
      const a = toMin(r.time_from)
      const b = toMin(r.time_to)
      if (a !== null && b !== null) {
        mins += (b - a + 1440) % 1440
        any = true
      }
    })
    if (!any || !Number.isFinite(mins)) return '—'
    return (mins / 60).toFixed(1)
  }, [sheet.rows])

  // ---------- SHEET ACTIONS ----------
  const confirmLoss = () => !dirty || window.confirm('Unsaved changes will be lost if you continue. Continue?')
  const payload = () => ({
    log_date: sheet.log_date,
    shift: sheet.shift,
    operator_name: sheet.operator_name,
    doc_no: sheet.doc_no,
    rev_status: sheet.rev_status,
    rows: sheet.rows,
    footer: sheet.footer,
    recipe_snapshot: sheet.recipe_snapshot || null,
    row_snapshots: sheet.row_snapshots || [],
    verification: sheet.verification || {},
  })

  const save = async () => {
    if (!sheet.log_date) return setMsg({ kind: 'error', text: 'Select a date.' })
    setBusy(true)
    try {
      const d = sheet.id
        ? await api(`/api/digital-log/${sheet.id}`, { method: 'PUT', json: payload() })
        : await api('/api/digital-log', { json: payload() })
      setSheet(normalize(d))
      setDirty(false)
      loadHistory()
      setMsg({ kind: 'ok', text: `Saved — ${d.log_date} · Shift ${d.shift}` })
    } catch (e) {
      setMsg({ kind: 'error', text: e.message })
    }
    setBusy(false)
  }

  const open = async (id) => {
    if (!id || !confirmLoss()) return
    try {
      setSheet(normalize(await api(`/api/digital-log/${id}`)))
      setDirty(false)
      setMsg(null)
    } catch (e) {
      setMsg({ kind: 'error', text: e.message })
    }
  }

  const fresh = () => {
    if (confirmLoss()) {
      setSheet(emptySheet())
      setDirty(false)
      setMsg(null)
    }
  }

  const remove = async () => {
    if (!sheet.id || !window.confirm('Delete this log sheet permanently?')) return
    try {
      await api(`/api/digital-log/${sheet.id}`, { method: 'DELETE' })
      setSheet(emptySheet())
      setDirty(false)
      loadHistory()
      setMsg({ kind: 'ok', text: 'Deleted.' })
    } catch (e) {
      setMsg({ kind: 'error', text: e.message })
    }
  }

  const autofill = async () => {
    if (isLocked) return
    try {
      const d = await api(`/api/digital-log/suggest?log_date=${sheet.log_date}`)
      if (!d.rows.length) return setMsg({ kind: 'info', text: `No detected batches were found for ${sheet.log_date}.` })
      const have = new Set(sheet.rows.map((r) => r.batch_ref).filter(Boolean))
      const added = d.rows.filter((r) => !have.has(r.batch_ref))
      if (!added.length) return setMsg({ kind: 'info', text: 'All detected batches are already in this sheet.' })
      edit((s) => {
        const keep = s.rows.filter(used)
        return {
          ...s,
          rows: [...keep, ...added.map((r) => ({ ...newRow(), ...r })), ...Array.from({ length: Math.max(0, 10 - keep.length - added.length) }, newRow)],
        }
      })
      setMsg({ kind: 'ok', text: `${added.length} detected batch(es) added.` })
    } catch (e) {
      setMsg({ kind: 'error', text: e.message })
    }
  }

  // ---------- SINGLE DIGITAL SIGNATURE & APPROVAL ----------
  const friendlySignError = (err) => {
    console.error('[DigitalSignature] action failed:', err)
    const raw = String(err?.message || err || '')
    if (err?.status === 401) return 'Authentication expired. Please sign in again.'
    if (err?.status === 403) {
      if (raw.toLowerCase().includes('not assigned')) {
        return 'Your account does not have an assigned approval responsibility. Contact an administrator.'
      }
      return 'Unauthorized approval action for your account.'
    }
    if (err?.status === 409) {
      if (raw.toLowerCase().includes('already final_approved') || raw.toLowerCase().includes('locked')) {
        return 'This log sheet is already FINAL APPROVED and locked.'
      }
      if (raw.toLowerCase().includes('cannot approve')) {
        return 'Previous approval stage must be completed first (wrong approval sequence).'
      }
      return raw
    }
    if (err?.status === 422) return raw || 'Validation error. Check remarks/reason and try again.'
    if (err?.status === 0) return 'Backend server is unavailable. Please try again.'
    return raw || 'Unable to complete digital signature action.'
  }

  const expectedPrevByRole = {
    operator: ['DRAFT', 'RETURNED_FOR_CORRECTION'],
    line_leader: ['OPERATOR_SIGNED'],
    section_incharge: ['LINE_LEADER_VERIFIED'],
    qa: ['SECTION_INCHARGE_APPROVED'],
  }

  const stageStatusLabel = (roleKey, isSigned, workflowStatus) => {
    if (isSigned) {
      if (roleKey === 'operator') return 'SIGNED'
      if (roleKey === 'line_leader') return 'VERIFIED'
      if (roleKey === 'section_incharge') return 'APPROVED'
      if (roleKey === 'qa') return workflowStatus === 'FINAL_APPROVED' ? 'APPROVED' : 'VERIFIED'
    }
    if (workflowStatus === 'RETURNED_FOR_CORRECTION') return 'REJECTED'
    return 'PENDING'
  }

  const signAndApprove = async (role, override = false) => {
    if (signBusy) return
    setSignErr('')
    if (!sheet.id) return setSignErr('Save the log sheet before signing.')
    if (dirty) return setSignErr('Save your unsaved changes before signing.')
    if (isLocked) return setSignErr('This log sheet is already FINAL APPROVED and locked.')
    if (override && !overrideReason.trim()) return setSignErr('Override reason is mandatory.')
    setSignBusy(true)
    try {
      const d = await api(`/api/digital-log/${sheet.id}/approve`, {
        json: { role, remarks: remarksByRole[role] || '', override, override_reason: override ? overrideReason.trim() : '' },
      })
      setSheet(normalize(d))
      setRemarksByRole((prev) => ({ ...prev, [role]: '' }))
      if (override) setOverrideReason('')
      setMsg({ kind: 'ok', text: `${override ? 'SUPER_ADMIN OVERRIDE — ' : ''}Signed & approved (${d.approval_workflow?.status}).` })
    } catch (e) {
      setSignErr(friendlySignError(e))
    } finally {
      setSignBusy(false)
    }
  }

  const returnSheet = async () => {
    if (signBusy) return
    setSignErr('')
    if (!sheet.id) return setSignErr('Save the log sheet before returning.')
    if (!rejectReason.trim()) return setSignErr('Enter a mandatory reason to return the sheet for correction.')
    const role = (myApproval.approval_roles?.[0] || 'qa').toLowerCase()
    setSignBusy(true)
    try {
      const d = await api(`/api/digital-log/${sheet.id}/reject`, { json: { role, reason: rejectReason.trim() } })
      setSheet(normalize(d))
      setRejectReason('')
      setMsg({ kind: 'warn', text: 'Sheet returned for correction.' })
    } catch (e) {
      setSignErr(friendlySignError(e))
    } finally {
      setSignBusy(false)
    }
  }

  const unsign = async (role) => {
    if (signBusy || !window.confirm('Remove this digital signature?')) return
    setSignErr('')
    setSignBusy(true)
    try {
      const d = await api(`/api/digital-log/${sheet.id}/sign/${role}`, { method: 'DELETE' })
      setSheet(normalize(d))
    } catch (e) {
      setSignErr(friendlySignError(e))
    } finally {
      setSignBusy(false)
    }
  }

  const workflowHistory = sheet.approval_workflow?.history || []

  return (
    <div className="space-y-4">
      <style>{'@media print { @page { size: A4 landscape; margin: 8mm } body { background: #fff } }'}</style>

      <div className="print:hidden">
        <PageHeader
          eyebrow="RCPL INDUSTRIAL MONITOR / PRODUCTION RECORDS"
          title="Digital Dashboard"
          subtitle="Impregnation Process Log Sheet."
        />
      </div>

      {/* ---------- TOOLBAR ---------- */}
      <div className="card p-3 flex flex-wrap items-end gap-2 print:hidden">
        <div>
          <label className="label">Saved sheets</label>
          <select className="input w-64" value={sheet.id ?? ''} onChange={(e) => open(e.target.value)}>
            <option value="">{sheet.id ? '— New sheet —' : '— Select saved sheet —'}</option>
            {history.map((h) => (
              <option key={h.id} value={h.id}>
                {h.log_date} · Shift {h.shift} · {h.operator_name || 'no operator'} ({h.batches})
              </option>
            ))}
          </select>
        </div>
        <button type="button" className="btn btn-ghost" onClick={fresh}>New sheet</button>
        <button type="button" className="btn btn-amber" onClick={autofill} disabled={isLocked}>Auto-fill from detected batches</button>
        <div className="ml-auto flex flex-wrap gap-2 items-center">
          {dirty && <span className="text-xs font-semibold text-amber-700">● Unsaved changes</span>}
          <button type="button" className="btn btn-ghost" onClick={() => window.print()}>Print</button>
          {sheet.id && !dirty ? (
            <a className="btn btn-ghost" href={`/api/digital-log/${sheet.id}/excel`}>Download Excel</a>
          ) : (
            <button type="button" className="btn btn-ghost" disabled title="Save the sheet before downloading">Download Excel</button>
          )}
          <button type="button" className="btn btn-danger" disabled={!sheet.id || isLocked} onClick={remove}>Delete</button>
          <button type="button" className="btn btn-primary" disabled={busy || isLocked} onClick={save}>{sheet.id ? 'Update sheet' : 'Save sheet'}</button>
        </div>
      </div>

      {/* ---------- COMPACT SAVED PRODUCT BAR ---------- */}
      <div className="card p-3 flex flex-wrap items-end gap-2 print:hidden">
        <div className="w-56">
          <label className="label" htmlFor="dd-product-search">Search Product / Part No</label>
          <input
            id="dd-product-search"
            className="input w-full"
            placeholder="Part no or name..."
            value={productSearch}
            onChange={(e) => setProductSearch(e.target.value)}
          />
        </div>
        <div className="min-w-[260px] flex-1">
          <label className="label">Saved Products</label>
          <div className="flex max-h-20 flex-wrap gap-2 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs">
            {filteredProducts.map((item) => (
              <label key={item.key} className="inline-flex cursor-pointer items-center gap-1.5 rounded border border-slate-200 bg-white px-2 py-0.5">
                <input type="checkbox" checked={selectedProductIds.includes(item.key)} onChange={() => toggleProductSelect(item.key)} disabled={isLocked} />
                <span className="font-mono font-bold">{item.part_no}</span>
                <span>{item.part_name}</span>
              </label>
            ))}
            {filteredProducts.length === 0 && <span className="text-slate-400">No saved products found.</span>}
          </div>
        </div>
        <button type="button" className="btn btn-primary" disabled={!selectedProductIds.length || isLocked} onClick={addSelectedToSheet}>
          Add to Sheet{selectedProductIds.length ? ` (${selectedProductIds.length})` : ''}
        </button>
        <button type="button" className="btn btn-amber" onClick={() => setProductManagerOpen(true)}>
          ADD PRODUCT
        </button>
        <button type="button" className="btn btn-ghost" onClick={() => setProductManagerOpen(true)}>
          Edit / View Products
        </button>
      </div>

      <ProductRecipeManager open={productManagerOpen} onClose={() => setProductManagerOpen(false)} onChanged={loadMasterProducts} />

      {msg && <div className="print:hidden"><Banner kind={msg.kind}>{msg.text}</Banner></div>}
      {isLocked && <div className="print:hidden"><Banner kind="ok">This log sheet is FINAL_APPROVED and locked from ordinary edits.</Banner></div>}

      {/* ---------- ORIGINAL COMPANY PAPER LOG SHEET HEADER ---------- */}
      <div className="card p-3">
        <div className="text-center mb-3">
          <div className="font-bold">ROOTS CAST PRIVATE LTD., COIMBATORE</div>
          <div className="text-sm font-semibold text-slate-600">IMPREGNATION PROCESS LOG SHEET</div>
        </div>
        <div className="grid sm:grid-cols-2 lg:grid-cols-5 gap-3">
          <div><label className="label">Operator name</label><input className="input w-full" disabled={isLocked} value={sheet.operator_name} onChange={setHead('operator_name')} /></div>
          <div><label className="label">Date</label><input type="date" className="input w-full" disabled={isLocked} value={sheet.log_date} onChange={setHead('log_date')} /></div>
          <div><label className="label">Shift</label>
            <select className="input w-full" disabled={isLocked} value={sheet.shift} onChange={setHead('shift')}><option>I</option><option>II</option><option>III</option></select></div>
          <div><label className="label">Doc no</label><input className="input w-full" disabled={isLocked} value={sheet.doc_no} onChange={setHead('doc_no')} /></div>
          <div><label className="label">Rev. status / date</label><input className="input w-full" disabled={isLocked} value={sheet.rev_status} onChange={setHead('rev_status')} /></div>
        </div>
      </div>

      {/* ---------- ORIGINAL BATCH TABLE ---------- */}
      <div className="card overflow-x-auto">
        <table className="w-full">
          <thead>
            <tr>
              <th rowSpan="2" className="text-center">Batch no</th>
              {GROUPS.map((g) => <th key={g.g} colSpan={g.n} className="text-center border-l border-slate-200">{g.g}</th>)}
              <th rowSpan="2" className="print:hidden"></th>
            </tr>
            <tr>{COLS.map((c) => <th key={c.k} className="!whitespace-normal text-center border-l border-slate-200" style={{ minWidth: c.w }}>{c.l}</th>)}</tr>
          </thead>
          <tbody>
            {sheet.rows.map((r, i) => (
              <tr key={i}>
                <td className="text-center font-semibold" title={r.batch_ref ? `Detected batch: ${r.batch_ref}` : ''}>
                  {i + 1}
                  {r.batch_ref && <div className="text-[9px] font-mono text-blue-700">{r.batch_ref.slice(-9)}</div>}
                </td>
                {COLS.map((c) => (
                  <td key={c.k} className="!p-1">
                    <input
                      type={c.t}
                      step={c.t === 'number' ? 'any' : undefined}
                      disabled={isLocked}
                      className="input w-full !px-1 !py-1 !text-xs print:!border-0"
                      style={{ minWidth: c.w - 10 }}
                      value={r[c.k]}
                      onChange={(e) => setCell(i, c.k, e.target.value)}
                    />
                  </td>
                ))}
                <td className="!p-1 print:hidden">
                  <div className="flex gap-1">
                    <button type="button" className="btn btn-ghost !px-2 !py-1" disabled={isLocked} title="Copy row" onClick={() => dupRow(i)}>⧉</button>
                    <button type="button" className="btn btn-ghost !px-2 !py-1 text-red-600" disabled={isLocked} title="Remove row" onClick={() => delRow(i)}>✕</button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="bg-slate-50 font-semibold">
              <td colSpan="5" className="text-right">Total</td>
              {COLS.slice(4).map((c) => <td key={c.k} className="text-center font-mono">{SUM_KEYS.includes(c.k) ? totals[c.k] : ''}</td>)}
              <td className="print:hidden"></td>
            </tr>
          </tfoot>
        </table>
        <div className="p-2 border-t print:hidden"><button type="button" className="btn btn-ghost" disabled={isLocked} onClick={addRow}>+ Add row</button></div>
      </div>

      {/* ---------- ITEM-WISE PRODUCTION SUMMARY + PROCESS DETAILS ---------- */}
      <div className="grid lg:grid-cols-2 gap-4">
        <div className="card overflow-x-auto">
          <div className="px-3 py-2 border-b"><b>Item-wise production summary</b></div>
          <table className="w-full">
            <thead><tr><th>Part no</th><th>Part name</th><th>Total qty (nos)</th></tr></thead>
            <tbody>
              {summary.length === 0 && <tr><td colSpan="3" className="text-center text-slate-400 py-4">No quantities entered.</td></tr>}
              {summary.map((s) => <tr key={`${s.part_no}|${s.part_name}`}><td className="font-mono">{s.part_no || '—'}</td><td>{s.part_name || '—'}</td><td className="font-mono font-semibold">{s.qty}</td></tr>)}
            </tbody>
            {summary.length > 0 && <tfoot><tr className="bg-slate-50 font-semibold"><td colSpan="2" className="text-right">Grand total</td><td className="font-mono">{summary.reduce((a, s) => a + s.qty, 0)}</td></tr></tfoot>}
          </table>
        </div>

        <div className="card p-3 space-y-3">
          <b>Process details</b>
          <div className="grid sm:grid-cols-3 gap-3">
            <div><label className="label">Total batch</label><input type="number" className="input w-full" disabled={isLocked} placeholder={String(autoBatches)} value={sheet.footer.total_batch || ''} onChange={setFoot('total_batch')} /></div>
            <div><label className="label">Total running time (hrs)</label><input type="number" step="any" className="input w-full" disabled={isLocked} placeholder={autoRunHrs} value={sheet.footer.running_time || ''} onChange={setFoot('running_time')} /></div>
            <div><label className="label">Total idle time (hrs)</label><input type="number" step="any" className="input w-full" disabled={isLocked} value={sheet.footer.idle_time || ''} onChange={setFoot('idle_time')} /></div>
          </div>
          <div className="grid sm:grid-cols-2 gap-3">
            {FOOT_TEXT.map(([k, l]) => <div key={k}><label className="label">{l}</label><input className="input w-full" disabled={isLocked} value={sheet.footer[k] || ''} onChange={setFoot(k)} /></div>)}
          </div>
        </div>
      </div>

      {/* ---------- BREAKDOWN + WATER CHANGE TIMES ---------- */}
      <div className="card p-3">
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {FOOT_RANGES.map(([l, a, b]) => (
            <div key={a}>
              <label className="label">{l}</label>
              <div className="flex items-center gap-1">
                <input type="time" className="input w-full" disabled={isLocked} value={sheet.footer[a] || ''} onChange={setFoot(a)} />
                <span className="text-xs text-slate-500">to</span>
                <input type="time" className="input w-full" disabled={isLocked} value={sheet.footer[b] || ''} onChange={setFoot(b)} />
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* ---------- SINGLE CONSOLIDATED DIGITAL SIGNATURES & APPROVAL SECTION ---------- */}
      <div className="card p-3 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <b>DIGITAL SIGNATURES &amp; APPROVAL</b>
            <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-bold text-[#171717]">
              {(sheet.approval_workflow?.status || 'DRAFT').replaceAll('_', ' ')}
            </span>
            {myApproval.is_admin && (
              <button type="button" className="btn btn-ghost !px-2.5 !py-1 text-xs print:hidden" onClick={() => setRolesModalOpen(true)}>
                Manage Approval Roles
              </button>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs print:hidden">
            <input className="input w-56" placeholder="Mandatory return reason..." value={rejectReason} disabled={isLocked || !sheet.id || signBusy} onChange={(e) => setRejectReason(e.target.value)} />
            <button type="button" className="btn btn-danger !py-1 text-xs" disabled={!sheet.id || isLocked || signBusy || !rejectReason.trim()} onClick={returnSheet}>
              Return for Correction
            </button>
          </div>
        </div>

        {signErr && <div className="print:hidden"><Banner kind="error">{signErr}</Banner></div>}

        {(!myApproval.approval_roles || myApproval.approval_roles.length === 0) && !myApproval.is_super_admin && (
          <div className="print:hidden">
            <Banner kind="warn">Your account does not have an assigned approval responsibility. Contact an administrator.</Banner>
          </div>
        )}

        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {SIGNS.map(([k, l]) => {
            const g = sheet.signatures[k]
            const roleUpper = k.toUpperCase()
            const hasRole = myApproval.approval_roles?.includes(roleUpper)
            const curWfStatus = sheet.approval_workflow?.status || 'DRAFT'
            const isStageTurn = (expectedPrevByRole[k] || []).includes(curWfStatus)
            const statusText = stageStatusLabel(k, !!g, curWfStatus)
            const lastEntry = [...workflowHistory].reverse().find((h) => h.role === k)
            const canClickSign = canSign && hasRole && isStageTurn && !signBusy
            return (
              <div key={k} className="border border-slate-200 rounded-md p-3 min-h-[195px] flex flex-col">
                <div className="flex items-center justify-between gap-2">
                  <div className="label !mb-0">{l}</div>
                  <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                    statusText === 'SIGNED' || statusText === 'VERIFIED' || statusText === 'APPROVED'
                      ? 'bg-emerald-100 text-emerald-800'
                      : statusText === 'REJECTED'
                        ? 'bg-red-100 text-red-700'
                        : 'bg-amber-100 text-amber-800'
                  }`}>
                    {statusText}
                  </span>
                </div>
                <div className="mt-1 text-[10px] font-mono text-slate-500">Role: {roleUpper}</div>
                {g ? (
                  <>
                    <div className="text-2xl text-slate-800 mt-1 break-words" style={SIGN_FONT}>{g.name}</div>
                    <div className="mt-2 pt-2 border-t border-dashed border-slate-300 text-xs text-slate-600 space-y-0.5">
                      <div className="font-semibold text-green-700">
                        {g.override ? '✔ SUPER_ADMIN OVERRIDE' : `✔ ${statusText}`}
                      </div>
                      <div>By: <b>{g.name}</b></div>
                      <div>Date: <b className="font-mono">{fmtDate(g.signed_at)}</b></div>
                      <div>Time: <b className="font-mono">{fmtTime(g.signed_at)}</b></div>
                      {lastEntry?.remarks && <div>Remarks: {lastEntry.remarks}</div>}
                    </div>
                    {!isLocked && (
                      <button type="button" className="btn btn-ghost mt-auto self-start !px-2 !py-1 text-red-600 print:hidden" disabled={signBusy} onClick={() => unsign(k)}>
                        Remove
                      </button>
                    )}
                  </>
                ) : (
                  <div className="print:hidden space-y-2 mt-auto pt-3">
                    <input
                      className="input w-full !text-xs"
                      placeholder="Approval remarks (optional)"
                      disabled={!canSign || !hasRole || signBusy}
                      value={remarksByRole[k] || ''}
                      onChange={(e) => setRemarksByRole({ ...remarksByRole, [k]: e.target.value })}
                    />
                    <button type="button" className="btn btn-primary w-full !py-1.5 text-xs" disabled={!canClickSign} onClick={() => signAndApprove(k, false)}>
                      {signBusy ? 'Signing...' : !sheet.id ? 'Save Sheet First' : !hasRole ? 'Role Not Assigned' : !isStageTurn ? 'Waiting Previous Stage' : 'Sign / Approve'}
                    </button>
                  </div>
                )}
              </div>
            )
          })}
        </div>

        {myApproval.is_super_admin && !isLocked && sheet.id && (
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs print:hidden">
            <span className="font-bold text-amber-900">SUPER_ADMIN OVERRIDE:</span>
            <input className="input min-w-[200px] flex-1 !py-1 !text-xs" placeholder="Mandatory override reason..." value={overrideReason} onChange={(e) => setOverrideReason(e.target.value)} />
            {SIGNS.map(([k]) => (
              <button key={`ov-${k}`} type="button" className="rounded border border-amber-400 bg-white px-2 py-1 font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-40" disabled={!canSign || signBusy || !overrideReason.trim()} onClick={() => signAndApprove(k, true)}>
                Override {k.replaceAll('_', ' ')}
              </button>
            ))}
          </div>
        )}
      </div>

      <ApprovalRolesModal open={rolesModalOpen} onClose={() => setRolesModalOpen(false)} onChanged={loadMyApproval} />
    </div>
  )
}
