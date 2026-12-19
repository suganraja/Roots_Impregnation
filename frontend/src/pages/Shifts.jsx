/* Shift Management - configurable shifts (no invented timings), daily production per shift, handover notes. */
import { useCallback, useEffect, useState } from 'react'
import { api, useAuth } from '../api.jsx'
import { Banner, Stat } from '../components/ui.jsx'
import { Empty, Loading, PageHeader, Pill, fmtSec, useToast } from '../components/common.jsx'
import { formatIST, getISTDateInputValue } from '../time.js'

const blank = { name: '', start_time: '', end_time: '', is_active: true }

export default function Shifts() {
  const { user } = useAuth()
  const canEdit = ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)      // same rule the backend enforces
  const [toast, show] = useToast()
  const [shifts, setShifts] = useState(null)
  const [form, setForm] = useState(blank)
  const [editId, setEditId] = useState(null)
  const [day, setDay] = useState(getISTDateInputValue())
  const [summary, setSummary] = useState(null)
  const [summaryError, setSummaryError] = useState(null)
  const [summaryLoading, setSummaryLoading] = useState(true)
  const [summaryReload, setSummaryReload] = useState(0)
  const [handovers, setHandovers] = useState([])
  const [ho, setHo] = useState({ shift_id: '', handover_date: day, notes: '' })
  const [busy, setBusy] = useState(false)

  const loadShifts = useCallback(() => api('/api/shifts').then(setShifts).catch((e) => show('error', e.message)), [])
  const loadHandovers = useCallback(() => api('/api/shifts/handovers?limit=50').then(setHandovers).catch(() => {}), [])
  useEffect(() => { loadShifts(); loadHandovers() }, [loadShifts, loadHandovers])
  useEffect(() => {
    const controller = new AbortController()
    setSummary(null)
    setSummaryError(null)
    setSummaryLoading(true)
    api(`/api/shifts/summary?day=${day}`, { signal: controller.signal })
      .then((data) => setSummary(data))
      .catch((error) => {
        if (error?.name !== 'AbortError') setSummaryError(error.message)
      })
      .finally(() => {
        if (!controller.signal.aborted) setSummaryLoading(false)
      })
    return () => controller.abort()
  }, [day, summaryReload])

  // ---- save (create or update) ----
  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      await api(editId ? `/api/shifts/${editId}` : '/api/shifts', { method: editId ? 'PUT' : 'POST', json: form })
      show('ok', editId ? 'Shift updated' : 'Shift created')
      setForm(blank); setEditId(null); loadShifts(); setSummaryReload((value) => value + 1)
    } catch (err) { show('error', err.message) } finally { setBusy(false) }
  }
  const edit = (s) => { setEditId(s.id); setForm({ name: s.name, start_time: s.start_time, end_time: s.end_time, is_active: s.is_active }) }

  const addHandover = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      await api('/api/shifts/handovers', { json: { ...ho, shift_id: Number(ho.shift_id) } })
      show('ok', 'Handover note saved'); setHo({ ...ho, notes: '' }); loadHandovers()
    } catch (err) { show('error', err.message) } finally { setBusy(false) }
  }

  return (
    <div className="space-y-5">
      {toast}
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / SHIFTS" title="Shift Management"
        subtitle="Shifts are configured by the plant - no timings are assumed. A basket belongs to the shift in which its process started." />

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3"><h2 className="font-semibold">Configured shifts</h2></div>
        {!shifts ? <Loading /> : shifts.length === 0 ? <Empty text="No shift configured yet. Add the first shift below." /> : (
          <table className="w-full"><thead><tr><th>Name</th><th>Start</th><th>End</th><th>Status</th><th>Updated</th>{canEdit && <th />}</tr></thead>
            <tbody>{shifts.map((s) => (
              <tr key={s.id}><td className="font-medium">{s.name}</td><td>{s.start_time}</td>
                <td>{s.end_time}{s.crosses_midnight && <span className="ml-1 text-xs text-slate-400">(next day)</span>}</td>
                <td><Pill cls={s.is_active ? 'bg-green-100 text-green-800' : 'bg-slate-200 text-slate-600'}>{s.is_active ? 'ACTIVE' : 'INACTIVE'}</Pill></td>
                <td className="text-xs text-slate-500">{formatIST(s.updated_at)}</td>
                {canEdit && <td><button type="button" className="btn btn-ghost !py-1" onClick={() => edit(s)}>Edit</button></td>}</tr>))}</tbody></table>)}
      </section>

      {canEdit ? (
        <form onSubmit={save} className="card grid gap-3 p-4 sm:grid-cols-5">
          <div className="sm:col-span-2"><label className="label" htmlFor="s-name">Shift name</label>
            <input id="s-name" className="input w-full" required maxLength={40} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
          <div><label className="label" htmlFor="s-start">Start (HH:MM)</label>
            <input id="s-start" type="time" className="input w-full" required value={form.start_time} onChange={(e) => setForm({ ...form, start_time: e.target.value })} /></div>
          <div><label className="label" htmlFor="s-end">End (HH:MM)</label>
            <input id="s-end" type="time" className="input w-full" required value={form.end_time} onChange={(e) => setForm({ ...form, end_time: e.target.value })} /></div>
          <div className="flex items-end gap-2">
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />Active</label>
            <button className="btn btn-primary" disabled={busy}>{editId ? 'Update' : 'Add shift'}</button>
            {editId && <button type="button" className="btn btn-ghost" onClick={() => { setEditId(null); setForm(blank) }}>Cancel</button>}
          </div>
        </form>
      ) : <Banner kind="info">Only Admin and Super Admin accounts can change shift configuration.</Banner>}

      <section className="card p-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h2 className="font-semibold">Shift production</h2>
          <div><label className="label" htmlFor="s-day">Date</label><input id="s-day" type="date" className="input" value={day} onChange={(e) => setDay(e.target.value)} /></div>
        </div>
        {summaryLoading ? <Loading /> : summaryError ? (
          <div className="space-y-2 p-4">
            <Banner kind="error">{summaryError}</Banner>
            <button type="button" className="btn btn-ghost" onClick={() => setSummaryReload((value) => value + 1)}>Retry</button>
          </div>
        ) : !summary ? <Loading /> : summary.shifts.length === 0 ? <Empty text="No active shifts to summarise." /> : (
          <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {summary.shifts.map((x) => (
              <div key={x.shift.id} className="rounded-lg border p-3">
                <div className="font-semibold">{x.shift.name} <span className="text-xs font-normal text-slate-400">{x.shift.start_time}-{x.shift.end_time}</span></div>
                <div className="mt-2 grid grid-cols-2 sm:grid-cols-4 gap-2">
                  <Stat label="Incomplete" value={x.incomplete ?? 0} accent="#ea580c" /><Stat label="Entered process zone" value={x.reached_final_tank ?? 0} accent="#2563eb" />
                </div>
                <div className="mt-2 text-xs text-slate-500">Avg duration {fmtSec(x.avg_duration_s)} - {x.batches} batch(es)</div>
              </div>))}
          </div>)}
      </section>

      <section className="grid gap-5 lg:grid-cols-2">
        <form onSubmit={addHandover} className="card space-y-3 p-4">
          <h2 className="font-semibold">Add handover note</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <div><label className="label" htmlFor="h-shift">Shift</label>
              <select id="h-shift" className="input w-full" required value={ho.shift_id} onChange={(e) => setHo({ ...ho, shift_id: e.target.value })}>
                <option value="">Select...</option>{(shifts || []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></div>
            <div><label className="label" htmlFor="h-date">Date</label>
              <input id="h-date" type="date" className="input w-full" required value={ho.handover_date} onChange={(e) => setHo({ ...ho, handover_date: e.target.value })} /></div>
          </div>
          <div><label className="label" htmlFor="h-notes">Notes</label>
            <textarea id="h-notes" className="input min-h-[96px] w-full" required maxLength={2000} value={ho.notes} onChange={(e) => setHo({ ...ho, notes: e.target.value })} /></div>
          <button className="btn btn-primary" disabled={busy || !ho.shift_id}>Save handover</button>
        </form>
        <div className="card overflow-hidden"><div className="border-b px-4 py-3"><h2 className="font-semibold">Shift history</h2></div>
          {handovers.length === 0 ? <Empty text="No handover notes yet." /> : (
            <ul className="max-h-[420px] divide-y overflow-y-auto">{handovers.map((h) => (
              <li key={h.id} className="p-3 text-sm"><div className="text-xs text-slate-500">{h.handover_date} - {h.shift_name} - {h.author}</div>
                <div className="mt-1 whitespace-pre-wrap">{h.notes}</div></li>))}</ul>)}
        </div>
      </section>
    </div>
  )
}
