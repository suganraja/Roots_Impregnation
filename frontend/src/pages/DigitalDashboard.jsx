import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'

/**
 * DIGITAL DASHBOARD - Impregnation Process Log Sheet (paper sheet-ku digital replacement)
 * Sections: header -> batch table -> item-wise summary -> footer details -> signatures
 * Ellame editable. Save panna DB-la store aagum, date + shift wise history-la irunthu thirumba open pannalam.
 */

// ---------- TABLE COLUMNS ----------
// k = field key (backend-oda ROW_COLS keys-oda same), l = label, t = input type, g = group heading, w = min width (px)
const COLS = [
  { k: 'time_from', l: 'From', t: 'time', g: 'Time', w: 95 },
  { k: 'time_to', l: 'To', t: 'time', g: 'Time', w: 95 },
  { k: 'part_no', l: 'Part no', t: 'text', g: 'Part', w: 80 },
  { k: 'part_name', l: 'Part name', t: 'text', g: 'Part', w: 150 },
  { k: 'planned_qty', l: 'Planned qty', t: 'number', g: 'Qty', w: 80 },
  { k: 'prod_qty', l: 'Production qty', t: 'number', g: 'Qty', w: 80 },
  { k: 'resin_ratio', l: 'Ltr : gm', t: 'text', g: 'Resin & Vazza mixing ratio', w: 80 },
  { k: 'dry_cycle_min', l: 'Cycle time (min)', t: 'number', g: 'Dry vacuum cycle time', w: 80 },
  { k: 'dry_vacuum_hg', l: 'Vacuum pressure (Hg)', t: 'text', g: 'Dry vacuum cycle time', w: 85 },
  { k: 'wet_resin_level', l: 'Resin level 1" above', t: 'text', g: 'Wet vacuum cycle time', w: 80 },
  { k: 'wet_cycle_min', l: 'Cycle time (min)', t: 'number', g: 'Wet vacuum cycle time', w: 80 },
  { k: 'pressure_kgcm2', l: 'Pressure (kg/cm²)', t: 'number', g: 'Pressure cycle time', w: 80 },
  { k: 'pressure_cycle_min', l: 'Cycle time (min)', t: 'number', g: 'Pressure cycle time', w: 80 },
  { k: 'drain_curing_min', l: 'Drain tank resin curing (min)', t: 'number', g: 'Energy meter reading', w: 90 },
  { k: 'cold_wash_min', l: 'Cold wash cycle (min)', t: 'number', g: 'Energy meter reading', w: 85 },
  { k: 'hot_cure_temp', l: 'Hot cure water temp (°C)', t: 'number', g: 'Energy meter reading', w: 85 },
  { k: 'hot_cure_min', l: 'Hot cure cycle (min)', t: 'number', g: 'Hot cure', w: 80 },
  { k: 'air_cleaning_qty', l: 'Air cleaning qty', t: 'number', g: 'Final qty (nos)', w: 80 },
  { k: 'blue_mark_qty', l: 'Blue mark qty', t: 'number', g: 'Final qty (nos)', w: 80 },
  { k: 'inspection_qty', l: 'Inspection qty', t: 'number', g: 'Final qty (nos)', w: 80 },
]
const SUM_KEYS = ['planned_qty', 'prod_qty', 'air_cleaning_qty', 'blue_mark_qty', 'inspection_qty']   // totals row-la sum aagura columns

// Header group-ah consecutive columns-ah merge panna (colSpan calculate)
const GROUPS = COLS.reduce((a, c) => { const l = a[a.length - 1]; if (l && l.g === c.g) l.n++; else a.push({ g: c.g, n: 1 }); return a }, [])

// ---------- FOOTER + SIGNATURE FIELDS ----------
const FOOT_TEXT = [['resin_capacity', 'Resin actual capacity in resin tank'], ['idle_reason', 'Reason for idle'],
  ['chiller_temp', 'Chiller temperature (°C)'], ['gel_test', 'Gel test']]
const FOOT_RANGES = [['Machine breakdown 1', 'bd1_from', 'bd1_to'], ['Machine breakdown 2', 'bd2_from', 'bd2_to'],
  ['Cold wash tank water changing time', 'cold_change_from', 'cold_change_to'], ['Hot cure tank water changing time', 'hot_change_from', 'hot_change_to']]
const SIGNS = [['operator', 'Operator signature'], ['line_leader', 'Line leader signature'], ['section_incharge', 'Section incharge signature'], ['qa', 'QA signature']]

// Digital signature-ku handwriting maari simple font + date/time format ("2026-11-23 14:32:10" -> 23-11-2026 / 14:32:10)
const SIGN_FONT = { fontFamily: "'Segoe Script', 'Brush Script MT', 'Lucida Handwriting', cursive", fontStyle: 'italic' }
const fmtDate = (t) => (t && t.length >= 10 ? `${t.slice(8, 10)}-${t.slice(5, 7)}-${t.slice(0, 4)}` : '—')
const fmtTime = (t) => (t && t.length >= 19 ? t.slice(11, 19) : '—')

// ---------- HELPERS ----------
const newRow = () => ({ ...Object.fromEntries(COLS.map((c) => [c.k, ''])), batch_ref: '' })
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` }
const emptySheet = () => ({ id: null, log_date: today(), shift: 'I', operator_name: '', doc_no: 'RC-MFG-17', rev_status: '01 / 01.03.2018',
  rows: Array.from({ length: 10 }, newRow), footer: {}, signatures: {} })
// Server-la irunthu vara sheet-ah normalize pannum (rows kammi na 10 varaikkum blank rows add pannum)
const normalize = (s) => ({ ...s, rows: [...s.rows.map((r) => ({ ...newRow(), ...r })), ...Array.from({ length: Math.max(0, 10 - s.rows.length) }, newRow)] })
const num = (v) => parseFloat(v) || 0
const used = (r) => r.part_no || r.part_name || r.prod_qty
const toMin = (t) => { const [h, m] = (t || '').split(':').map(Number); return Number.isNaN(h) || Number.isNaN(m) ? null : h * 60 + m }

export default function DigitalDashboard() {
  const [sheet, setSheet] = useState(emptySheet())
  const [history, setHistory] = useState([])
  const [dirty, setDirty] = useState(false)
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)
  const [signNames, setSignNames] = useState({})   // sign panna munnaadi type panra peyar (role-wise)

  const loadHistory = () => api('/api/digital-log').then(setHistory).catch(() => {})
  useEffect(() => { loadHistory() }, [])

  // ---------- EDIT HELPERS (ella maatramum dirty=true aakkum) ----------
  const edit = (fn) => { setSheet(fn); setDirty(true) }
  const setHead = (k) => (e) => edit((s) => ({ ...s, [k]: e.target.value }))
  const setCell = (i, k, v) => edit((s) => ({ ...s, rows: s.rows.map((r, n) => (n === i ? { ...r, [k]: v } : r)) }))
  const setFoot = (k) => (e) => edit((s) => ({ ...s, footer: { ...s.footer, [k]: e.target.value } }))
  const addRow = () => edit((s) => ({ ...s, rows: [...s.rows, newRow()] }))
  const delRow = (i) => edit((s) => ({ ...s, rows: s.rows.filter((_, n) => n !== i) }))
  const dupRow = (i) => edit((s) => ({ ...s, rows: [...s.rows.slice(0, i + 1), { ...s.rows[i], batch_ref: '' }, ...s.rows.slice(i + 1)] }))

  // ---------- AUTO CALCULATIONS ----------
  const totals = useMemo(() => Object.fromEntries(SUM_KEYS.map((k) => [k, sheet.rows.reduce((a, r) => a + num(r[k]), 0)])), [sheet.rows])
  // Item wise production summary: same part no + name-ku production qty total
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
  const autoRunHrs = useMemo(() => {   // rows-oda From/To time-ah total panni hours-ku maathum (midnight cross panna kooda sari)
    let mins = 0, any = false
    sheet.rows.forEach((r) => { const a = toMin(r.time_from), b = toMin(r.time_to); if (a !== null && b !== null) { mins += (b - a + 1440) % 1440; any = true } })
    return any ? (mins / 60).toFixed(1) : ''
  }, [sheet.rows])

  // ---------- ACTIONS ----------
  const confirmLoss = () => !dirty || window.confirm('Save pannaatha maatrangal irukku. Continue panna ellam poidum. Sari-ya?')

  const payload = () => ({ log_date: sheet.log_date, shift: sheet.shift, operator_name: sheet.operator_name, doc_no: sheet.doc_no,
    rev_status: sheet.rev_status, rows: sheet.rows, footer: sheet.footer })

  const save = async () => {
    if (!sheet.log_date) return setMsg({ kind: 'error', text: 'Date kudukkanum.' })
    setBusy(true)
    try {
      const d = sheet.id ? await api(`/api/digital-log/${sheet.id}`, { method: 'PUT', json: payload() }) : await api('/api/digital-log', { json: payload() })
      setSheet(normalize(d)); setDirty(false); loadHistory()
      setMsg({ kind: 'ok', text: `Saved — ${d.log_date} · Shift ${d.shift}` })
    } catch (e) { setMsg({ kind: 'error', text: e.message }) }
    setBusy(false)
  }
  const open = async (id) => {
    if (!id || !confirmLoss()) return
    try { setSheet(normalize(await api(`/api/digital-log/${id}`))); setDirty(false); setMsg(null) } catch (e) { setMsg({ kind: 'error', text: e.message }) }
  }
  const fresh = () => { if (confirmLoss()) { setSheet(emptySheet()); setDirty(false); setMsg(null) } }
  const remove = async () => {
    if (!sheet.id || !window.confirm('Intha log sheet-ah permanent-ah delete pannalama?')) return
    try { await api(`/api/digital-log/${sheet.id}`, { method: 'DELETE' }); setSheet(emptySheet()); setDirty(false); loadHistory(); setMsg({ kind: 'ok', text: 'Deleted.' }) }
    catch (e) { setMsg({ kind: 'error', text: e.message }) }
  }
  // Camera detect panna batches-la irunthu antha date-ku rows fill pannum (time, drain curing, cold wash)
  const autofill = async () => {
    try {
      const d = await api(`/api/digital-log/suggest?log_date=${sheet.log_date}`)
      if (!d.rows.length) return setMsg({ kind: 'info', text: `${sheet.log_date} date-ku detect aana batches illa.` })
      const have = new Set(sheet.rows.map((r) => r.batch_ref).filter(Boolean))
      const added = d.rows.filter((r) => !have.has(r.batch_ref))
      if (!added.length) return setMsg({ kind: 'info', text: 'Ella detected batches-um already sheet-la irukku.' })
      edit((s) => { const keep = s.rows.filter(used); return { ...s, rows: [...keep, ...added.map((r) => ({ ...newRow(), ...r })), ...Array.from({ length: Math.max(0, 10 - keep.length - added.length) }, newRow)] } })
      setMsg({ kind: 'ok', text: `${added.length} detected batch(es) add aachu. Part no, part name, qty ellam neengale fill pannunga.` })
    } catch (e) { setMsg({ kind: 'error', text: e.message }) }
  }

  // ---------- DIGITAL SIGNATURE ----------
  // Saved + unchanged sheet-ku mattum sign pannalam. Date/time server-la stamp aagum (maatha mudiyaathu)
  const canSign = !!sheet.id && !dirty
  const sign = async (role) => {
    const name = (signNames[role] || '').trim()
    if (!name) return setMsg({ kind: 'error', text: 'Sign panna peyar type pannunga.' })
    try {
      const d = await api(`/api/digital-log/${sheet.id}/sign`, { json: { role, name } })
      setSheet((s) => ({ ...s, signatures: d.signatures }))
      setSignNames((n) => ({ ...n, [role]: '' }))
      setMsg({ kind: 'ok', text: `${name} digitally signed.` })
    } catch (e) { setMsg({ kind: 'error', text: e.message }) }
  }
  const unsign = async (role) => {
    if (!window.confirm('Intha signature-ah remove pannalama?')) return
    try {
      const d = await api(`/api/digital-log/${sheet.id}/sign/${role}`, { method: 'DELETE' })
      setSheet((s) => ({ ...s, signatures: d.signatures }))
    } catch (e) { setMsg({ kind: 'error', text: e.message }) }
  }

  return (
    <div className="space-y-4">
      {/* print-ku A4 landscape; sidebar + buttons print-la varaathu */}
      <style>{'@media print { @page { size: A4 landscape; margin: 8mm } body { background: #fff } }'}</style>

      <div className="print:hidden">
        <PageHeader
          eyebrow="RCPL INDUSTRIAL MONITOR / PRODUCTION RECORDS"
          title="Digital Dashboard"
          subtitle="Impregnation Process Log Sheet — paper sheet-ku badhila digital-ah ezhudhunga. Ellame editable."
        />
      </div>

      {/* ---------- TOOLBAR ---------- */}
      <div className="card p-3 flex flex-wrap items-end gap-2 print:hidden">
        <div>
          <label className="label">Saved sheets</label>
          <select className="input w-64" value={sheet.id ?? ''} onChange={(e) => open(e.target.value)}>
            <option value="">{sheet.id ? '— New sheet —' : '— Select saved sheet —'}</option>
            {history.map((h) => <option key={h.id} value={h.id}>{h.log_date} · Shift {h.shift} · {h.operator_name || 'no operator'} ({h.batches})</option>)}
          </select>
        </div>
        <button className="btn btn-ghost" onClick={fresh}>New sheet</button>
        <button className="btn btn-amber" onClick={autofill}>Auto-fill from detected batches</button>
        <div className="ml-auto flex flex-wrap gap-2 items-center">
          {dirty && <span className="text-xs font-semibold text-amber-700">● Unsaved changes</span>}
          <button className="btn btn-ghost" onClick={() => window.print()}>Print</button>
          {sheet.id && !dirty ? <a className="btn btn-ghost" href={`/api/digital-log/${sheet.id}/excel`}>Download Excel</a> : <button className="btn btn-ghost" disabled title="Munnadi Save pannunga">Download Excel</button>}
          <button className="btn btn-danger" disabled={!sheet.id} onClick={remove}>Delete</button>
          <button className="btn btn-primary" disabled={busy} onClick={save}>{sheet.id ? 'Update sheet' : 'Save sheet'}</button>
        </div>
      </div>
      {msg && <div className="print:hidden"><Banner kind={msg.kind}>{msg.text}</Banner></div>}

      {/* ---------- HEADER ---------- */}
      <div className="card p-3">
        <div className="text-center mb-3">
          <div className="font-bold">ROOTS CAST PRIVATE LTD., COIMBATORE</div>
          <div className="text-sm font-semibold text-slate-600">IMPREGNATION PROCESS LOG SHEET</div>
        </div>
        <div className="grid sm:grid-cols-2 lg:grid-cols-5 gap-3">
          <div><label className="label">Operator name</label><input className="input w-full" value={sheet.operator_name} onChange={setHead('operator_name')} /></div>
          <div><label className="label">Date</label><input type="date" className="input w-full" value={sheet.log_date} onChange={setHead('log_date')} /></div>
          <div><label className="label">Shift</label>
            <select className="input w-full" value={sheet.shift} onChange={setHead('shift')}><option>I</option><option>II</option><option>III</option></select></div>
          <div><label className="label">Doc no</label><input className="input w-full" value={sheet.doc_no} onChange={setHead('doc_no')} /></div>
          <div><label className="label">Rev. status / date</label><input className="input w-full" value={sheet.rev_status} onChange={setHead('rev_status')} /></div>
        </div>
      </div>

      {/* ---------- BATCH TABLE ---------- */}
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
                  {i + 1}{r.batch_ref && <div className="text-[9px] font-mono text-blue-700">{r.batch_ref.slice(-9)}</div>}
                </td>
                {COLS.map((c) => (
                  <td key={c.k} className="!p-1">
                    <input type={c.t} step={c.t === 'number' ? 'any' : undefined} className="input w-full !px-1 !py-1 !text-xs print:!border-0" style={{ minWidth: c.w - 10 }}
                      value={r[c.k]} onChange={(e) => setCell(i, c.k, e.target.value)} />
                  </td>
                ))}
                <td className="!p-1 print:hidden">
                  <div className="flex gap-1">
                    <button className="btn btn-ghost !px-2 !py-1" title="Intha row-ah duplicate pannu" onClick={() => dupRow(i)}>⧉</button>
                    <button className="btn btn-ghost !px-2 !py-1 text-red-600" title="Row delete" onClick={() => delRow(i)}>✕</button>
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
        <div className="p-2 border-t print:hidden"><button className="btn btn-ghost" onClick={addRow}>+ Add row</button></div>
      </div>

      {/* ---------- ITEM WISE PRODUCTION SUMMARY + FOOTER ---------- */}
      <div className="grid lg:grid-cols-2 gap-4">
        <div className="card overflow-x-auto">
          <div className="px-3 py-2 border-b"><b>Item wise production summary</b> <span className="text-xs text-slate-500">— auto calculate aagum</span></div>
          <table className="w-full"><thead><tr><th>Part no</th><th>Part name</th><th>Total qty (nos)</th></tr></thead>
            <tbody>
              {summary.length === 0 && <tr><td colSpan="3" className="text-center text-slate-400 py-4">Table-la part name + production qty ezhudhina inga summary varum.</td></tr>}
              {summary.map((s) => <tr key={`${s.part_no}|${s.part_name}`}><td className="font-mono">{s.part_no || '—'}</td><td>{s.part_name || '—'}</td><td className="font-mono font-semibold">{s.qty}</td></tr>)}
            </tbody>
            {summary.length > 0 && <tfoot><tr className="bg-slate-50 font-semibold"><td colSpan="2" className="text-right">Grand total</td><td className="font-mono">{summary.reduce((a, s) => a + s.qty, 0)}</td></tr></tfoot>}
          </table>
        </div>

        <div className="card p-3 space-y-3">
          <b>Process details</b>
          <div className="grid sm:grid-cols-3 gap-3">
            <div><label className="label">Total batch</label><input type="number" className="input w-full" placeholder={String(autoBatches)} value={sheet.footer.total_batch || ''} onChange={setFoot('total_batch')} /></div>
            <div><label className="label">Total running time (hrs)</label><input type="number" step="any" className="input w-full" placeholder={autoRunHrs} value={sheet.footer.running_time || ''} onChange={setFoot('running_time')} /></div>
            <div><label className="label">Total idle time (hrs)</label><input type="number" step="any" className="input w-full" value={sheet.footer.idle_time || ''} onChange={setFoot('idle_time')} /></div>
          </div>
          <div className="text-xs text-slate-500">Total batch &amp; running time blank-ah vittaa table-la irunthu auto calculate aagum (grey-la kaattum). Neenga type panna adhu override aagum.</div>
          <div className="grid sm:grid-cols-2 gap-3">
            {FOOT_TEXT.map(([k, l]) => <div key={k}><label className="label">{l}</label><input className="input w-full" value={sheet.footer[k] || ''} onChange={setFoot(k)} /></div>)}
          </div>
        </div>
      </div>

      {/* ---------- BREAKDOWN + WATER CHANGE TIMES ---------- */}
      <div className="card p-3">
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {FOOT_RANGES.map(([l, a, b]) => (
            <div key={a}><label className="label">{l}</label>
              <div className="flex items-center gap-1"><input type="time" className="input w-full" value={sheet.footer[a] || ''} onChange={setFoot(a)} /><span className="text-xs text-slate-500">to</span><input type="time" className="input w-full" value={sheet.footer[b] || ''} onChange={setFoot(b)} /></div></div>
          ))}
        </div>
      </div>

      {/* ---------- DIGITAL SIGNATURES ---------- */}
      <div className="card p-3">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <b>Digital signatures</b>
          <span className="text-xs text-slate-500 print:hidden">Peyar type panni Sign click pannunga. Date &amp; time automatic-ah stamp aagum.</span>
        </div>
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {SIGNS.map(([k, l]) => {
            const g = sheet.signatures[k]
            return (
              <div key={k} className="border border-slate-200 rounded-md p-3 min-h-[170px] flex flex-col">
                <div className="label">{l}</div>
                {g ? (<>
                  <div className="text-2xl text-slate-800 mt-1 break-words" style={SIGN_FONT}>{g.name}</div>
                  <div className="mt-2 pt-2 border-t border-dashed border-slate-300 text-xs text-slate-600 space-y-0.5">
                    <div className="font-semibold text-green-700">✔ Digitally signed</div>
                    <div>By: <b>{g.name}</b></div>
                    <div>Date: <b className="font-mono">{fmtDate(g.signed_at)}</b></div>
                    <div>Time: <b className="font-mono">{fmtTime(g.signed_at)}</b></div>
                  </div>
                  <button className="btn btn-ghost mt-auto self-start !px-2 !py-1 text-red-600 print:hidden" onClick={() => unsign(k)}>Remove signature</button>
                </>) : (<>
                  <div className="hidden print:block text-slate-400 text-sm mt-2">Not signed</div>
                  <div className="print:hidden space-y-2 mt-1">
                    <input className="input w-full" placeholder="Peyar type pannunga" value={signNames[k] || ''} disabled={!canSign}
                      onChange={(e) => setSignNames({ ...signNames, [k]: e.target.value })} onKeyDown={(e) => e.key === 'Enter' && canSign && sign(k)} />
                    <button className="btn btn-primary w-full" disabled={!canSign || !(signNames[k] || '').trim()} onClick={() => sign(k)}>Sign</button>
                  </div>
                </>)}
              </div>
            )
          })}
        </div>
        {!canSign && <div></div>}
        {dirty && Object.keys(sheet.signatures).length > 0 && <div className="text-xs text-amber-700 mt-1 print:hidden"></div>}
      </div>


    </div>
  )
}
