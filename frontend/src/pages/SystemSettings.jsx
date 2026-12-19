/* System Settings (SUPER_ADMIN). Only server-validated settings that the backend really uses. */
import { useEffect, useState } from 'react'
import { api } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { Loading, PageHeader, useToast } from '../components/common.jsx'

export default function SystemSettings() {
  const [toast, show] = useToast()
  const [items, setItems] = useState(null)
  const [vals, setVals] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const load = () => api('/api/settings').then((d) => {
    setItems(d.settings); setVals(Object.fromEntries(d.settings.map((s) => [s.key, s.value]))); setError(null)
  }).catch((e) => setError(e.message))
  useEffect(() => { load() }, [])

  // ---- only changed keys are sent ----
  const save = async (e) => {
    e.preventDefault()
    const changed = Object.fromEntries(items.filter((s) => vals[s.key] !== s.value).map((s) => [s.key, vals[s.key]]))
    if (!Object.keys(changed).length) return show('info', 'Nothing changed')
    setBusy(true)
    try {
      await api('/api/settings', { method: 'PUT', json: { values: changed } })
      show('ok', 'Settings saved'); load()
    } catch (err) { show('error', err.message) } finally { setBusy(false) }
  }

  const groups = items ? [...new Set(items.map((s) => s.group))] : []
  return (
    <div className="space-y-5">
      {toast}
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / SUPER ADMIN" title="System Settings"
        subtitle="Application, security, notification, connectivity and backup settings. Secrets and camera credentials are never shown here." />
      {error && <Banner kind="error">{error} <button type="button" className="btn btn-ghost !py-1" onClick={load}>Retry</button></Banner>}
      {!items ? error ? null : <Loading /> : (
        <form onSubmit={save} className="space-y-5">
          {groups.map((g) => (
            <section key={g} className="card p-4">
              <h2 className="mb-3 font-semibold">{g}</h2>
              <div className="grid gap-4 md:grid-cols-2">
                {items.filter((s) => s.group === g).map((s) => (
                  <div key={s.key}>
                    <label className="label" htmlFor={s.key}>{s.label}</label>
                    {s.type === 'bool' ? (
                      <label className="flex items-center gap-2 text-sm"><input id={s.key} type="checkbox" checked={!!vals[s.key]} onChange={(e) => setVals({ ...vals, [s.key]: e.target.checked })} />Enabled</label>
                    ) : s.type === 'int' ? (
                      <input id={s.key} type="number" className="input w-full" min={s.min} max={s.max} value={vals[s.key]} onChange={(e) => setVals({ ...vals, [s.key]: e.target.value === '' ? '' : Number(e.target.value) })} />
                    ) : (
                      <input id={s.key} className="input w-full" maxLength={s.max} value={vals[s.key]} onChange={(e) => setVals({ ...vals, [s.key]: e.target.value })} />
                    )}
                    {s.type === 'int' && <p className="mt-1 text-xs text-slate-400">Allowed {s.min} - {s.max} (default {s.default})</p>}
                  </div>))}
              </div>
            </section>))}
          <button className="btn btn-primary" disabled={busy}>{busy ? 'Saving...' : 'Save settings'}</button>
        </form>)}
    </div>
  )
}
