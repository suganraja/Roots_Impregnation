/* Data Backup & Recovery (SUPER_ADMIN): create, verify, download, safe restore with typed confirmation + rollback point. */
import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { ConfirmDialog, Empty, Loading, PageHeader, Pill, useToast } from '../components/common.jsx'
import { formatIST } from '../time.js'

const size = (b) => (b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`)

export default function Backup() {
  const [toast, show] = useToast()
  const [list, setList] = useState(null)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [target, setTarget] = useState(null)       // backup chosen for restore
  const [verify, setVerify] = useState({})         // name -> verification result
  const [error, setError] = useState(null)

  const load = useCallback(() => api('/api/backup').then((d) => { setList(d); setError(null) }).catch((e) => setError(e.message)), [])
  useEffect(() => { load() }, [load])

  const create = async () => {
    setBusy(true)
    try { await api('/api/backup', { json: { note } }); setNote(''); show('ok', 'Backup created and verified'); load() }
    catch (e) { show('error', e.message) } finally { setBusy(false) }
  }
  const doVerify = async (name) => {
    try { const r = await api(`/api/backup/${name}/verify`); setVerify({ ...verify, [name]: r }); show(r.valid ? 'ok' : 'error', r.valid ? 'Backup is valid' : `Invalid: ${r.message}`) }
    catch (e) { show('error', e.message) }
  }
  const doRestore = async () => {
    setBusy(true)
    try {
      const r = await api(`/api/backup/${target.name}/restore`, { json: { confirm: `RESTORE ${target.name}` } })
      show('ok', `Restored. Rollback point: ${r.rollback_point}`); setTarget(null); load()
    } catch (e) { show('error', e.message); setTarget(null) } finally { setBusy(false) }
  }

  return (
    <div className="space-y-5">
      {toast}
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / SUPER ADMIN" title="Data Backup & Recovery"
        subtitle="Consistent online backups of the production database with integrity verification, retention and safe restore." />
      {error && <Banner kind="error">{error}</Banner>}
      <Banner kind="warn">Restoring replaces the live database. A rollback backup is created automatically first; restore is refused while an analysis is running.</Banner>

      <section className="card flex flex-wrap items-end gap-3 p-4">
        <div className="min-w-[240px] flex-1"><label className="label" htmlFor="b-note">Note (optional)</label>
          <input id="b-note" className="input w-full" maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. before shift handover" /></div>
        <button type="button" className="btn btn-primary" onClick={create} disabled={busy}>{busy ? 'Working...' : 'Create backup now'}</button>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3"><h2 className="font-semibold">Backup history</h2>
          <p className="text-xs text-slate-500">Newest {list?.retention_count} manual backups are kept (System Settings). Rollback points are never auto-deleted.</p></div>
        {!list ? error ? <div className="p-4"><button type="button" className="btn btn-ghost" onClick={load}>Retry loading backups</button></div> : <Loading /> : list.items.length === 0 ? <Empty text="No backups yet." /> : (
          <table className="w-full"><thead><tr><th>File</th><th>Type</th><th>Created (UTC)</th><th>By</th><th>Size</th><th>Verified</th><th>Actions</th></tr></thead>
            <tbody>{list.items.map((b) => {
              const v = verify[b.name]
              return (<tr key={b.name}><td className="font-mono text-xs">{b.name}{b.note && <div className="font-sans text-slate-400">{b.note}</div>}</td>
                <td><Pill cls={b.kind === 'prerestore' ? 'bg-amber-100 text-amber-900' : 'bg-blue-100 text-blue-800'}>{b.kind === 'prerestore' ? 'ROLLBACK POINT' : 'MANUAL'}</Pill></td>
                <td>{formatIST(b.created_at)}</td><td>{b.created_by}</td><td>{size(b.size_bytes)}</td>
                <td>{v ? <Pill cls={v.valid ? 'bg-green-100 text-green-800' : 'bg-red-100 text-red-800'}>{v.valid ? 'VALID' : 'INVALID'}</Pill> : <span className="text-slate-300">—</span>}</td>
                <td className="space-x-1"><button type="button" className="btn btn-ghost !py-1" onClick={() => doVerify(b.name)}>Verify</button>
                  <a className="btn btn-ghost !py-1" href={`/api/backup/${b.name}/download`}>Download</a>
                  <button type="button" className="btn btn-danger !py-1" onClick={() => setTarget(b)}>Restore</button></td></tr>)
            })}</tbody></table>)}
      </section>

      <ConfirmDialog open={!!target} danger title="Restore database?" confirmLabel="Restore now" busy={busy}
        typed={target ? `RESTORE ${target.name}` : ''} onConfirm={doRestore} onCancel={() => setTarget(null)}>
        This replaces all current data with <b>{target?.name}</b>. Data entered after that backup will be lost unless you later restore the automatic rollback point.
      </ConfirmDialog>
    </div>
  )
}
