// Tank-wise duration limit settings (ADMIN / SUPER_ADMIN save pannalam)
import { useEffect, useState } from 'react'
import { api, ZONE_NAMES } from '../api.jsx'

const URL = '/api/global-live/runtime/process/duration-limits'

export default function TankDurationSettings() {
  const [limits, setLimits] = useState(null)   // server value (seconds)
  const [draft, setDraft] = useState({})       // input value (minutes)
  const [message, setMessage] = useState('')

  // Saved limits-a load pannu
  const apply = (data) => {
    setLimits(data)
    setDraft(Object.fromEntries(Object.entries(data).map(([z, s]) => [z, s == null ? '' : String(s / 60)])))
  }
  useEffect(() => { api(URL).then(apply).catch(e => setMessage(e.message)) }, [])

  // Oru tank limit save (empty = Not configured)
  const save = async (zoneId) => {
    const text = String(draft[zoneId] ?? '').trim()
    try {
      apply(await api(`${URL}/${zoneId}`, { method: 'PUT', json: { limit_s: text === '' ? null : Number(text) * 60 } }))
      setMessage(`${zoneId} saved`)
    } catch (e) {
      setMessage(e.message)
    }
  }

  if (!limits) return <section className="card p-4 text-sm">{message || 'Loading duration limits…'}</section>

  return (
    <section className="card p-4">
      <h2 className="mb-3 font-semibold">Tank duration limits (minutes)</h2>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {Object.keys(limits).map(zoneId => (
          <div key={zoneId} className="flex items-end gap-2">
            <label className="flex-1 text-xs font-semibold">
              {zoneId} · {ZONE_NAMES[zoneId] || zoneId}
              <input type="number" min="0" step="0.5" className="input mt-1 w-full" placeholder="Not configured"
                value={draft[zoneId] ?? ''} onChange={e => setDraft({ ...draft, [zoneId]: e.target.value })} />
            </label>
            <button type="button" className="btn btn-primary" onClick={() => save(zoneId)}>Save</button>
          </div>
        ))}
      </div>
      {message && <p role="status" className="mt-2 text-sm">{message}</p>}
    </section>
  )
}
