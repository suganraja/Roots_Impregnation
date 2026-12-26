import { useCallback, useEffect, useState } from 'react'
import { api, fmtDur, useAuth } from '../api.jsx'
import { formatIST } from '../time.js'
import { StatusBadge, ZoneChip } from './ui.jsx'

export const WATER_MONITORED_ZONES = ['Z1', 'Z4', 'Z5', 'Z6', 'Z7']

export default function TankWaterMonitoring({ initialItems = null } = {}) {
  const { user } = useAuth()
  const isAdmin = user?.role === 'ADMIN' || user?.role === 'SUPER_ADMIN'
  const [items, setItems] = useState(() => (
    Array.isArray(initialItems)
      ? initialItems.filter(row => WATER_MONITORED_ZONES.includes(row.zone_id))
      : []
  ))
  const [draftHours, setDraftHours] = useState({})
  const [savingZone, setSavingZone] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const data = await api('/api/global-live/water/status')
      const rows = (Array.isArray(data?.items) ? data.items : [])
        .filter(row => WATER_MONITORED_ZONES.includes(row.zone_id))
      setItems(rows)
      setDraftHours((prev) => {
        const next = { ...prev }
        for (const row of rows) {
          if (next[row.zone_id] === undefined) {
            next[row.zone_id] = row.replacement_duration_s != null
              ? String(Math.round((row.replacement_duration_s / 3600) * 100) / 100)
              : ''
          }
        }
        return next
      })
      setError('')
    } catch (err) {
      setError(err?.message || 'Unable to load tank water status')
    }
  }, [])

  useEffect(() => {
    load()
    const timer = setInterval(load, 10000)
    return () => clearInterval(timer)
  }, [load])

  const saveLimit = async (zoneId) => {
    const raw = String(draftHours[zoneId] ?? '').trim()
    const hours = raw === '' ? null : Number(raw)
    if (hours !== null && (!Number.isFinite(hours) || hours <= 0)) {
      setError(`Invalid replacement hours for ${zoneId}`)
      return
    }
    setSavingZone(zoneId)
    setError('')
    try {
      await api(`/api/global-live/water/config/${encodeURIComponent(zoneId)}`, {
        method: 'PUT',
        body: {
          replacement_duration_s: hours !== null ? Math.round(hours * 3600) : null,
        },
      })
      await load()
    } catch (err) {
      setError(err?.message || `Failed to save water config for ${zoneId}`)
    } finally {
      setSavingZone('')
    }
  }

  return (
    <section className="card overflow-x-auto" data-testid="tank-water-monitoring">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
        <div>
          <h2 className="font-semibold">Tank Water Replacement Monitoring</h2>
          <p className="mt-1 text-xs text-slate-500">
            Camera-observed water lifecycle and independent admin-configurable replacement limits.
          </p>
        </div>
        <a
          href="/api/global-live/water/report.csv"
          className="rounded border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          Export Water CSV
        </a>
      </div>

      {error && (
        <div className="border-b border-red-200 bg-red-50 px-4 py-2 text-xs text-red-700">
          {error}
        </div>
      )}

      <table className="w-full">
        <thead>
          <tr>
            <th>Tank</th>
            <th>Camera</th>
            <th>Water State</th>
            <th>Water Age</th>
            <th>Replacement Limit (hrs)</th>
            <th>Cycle Started</th>
            <th>Camera Status</th>
            {isAdmin && <th>Admin Config</th>}
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.zone_id}>
              <td>
                <div className="flex items-center gap-2">
                  <ZoneChip id={item.zone_id} />
                  <span className="text-xs text-slate-600">{item.tank_name}</span>
                </div>
              </td>
              <td className="font-mono text-xs">{item.camera_id}</td>
              <td><StatusBadge status={item.state || 'WATER_FILLED'} /></td>
              <td className="font-mono text-xs">{item.water_age_s != null ? fmtDur(item.water_age_s) : '—'}</td>
              <td className="font-mono text-xs">
                {item.replacement_duration_s != null ? `${(item.replacement_duration_s / 3600).toFixed(1)} h` : 'Not set'}
              </td>
              <td className="font-mono text-xs">{item.cycle_started_at ? formatIST(item.cycle_started_at) : '—'}</td>
              <td>
                <StatusBadge status={item.camera_offline ? 'CAMERA_OFFLINE' : 'ONLINE'} />
              </td>
              {isAdmin && (
                <td>
                  <div className="flex items-center gap-1.5">
                    <input
                      type="number"
                      min="0.1"
                      step="0.5"
                      value={draftHours[item.zone_id] ?? ''}
                      onChange={(e) => setDraftHours((p) => ({ ...p, [item.zone_id]: e.target.value }))}
                      placeholder="hrs"
                      className="w-20 rounded border border-slate-300 px-2 py-1 text-xs"
                    />
                    <button
                      type="button"
                      disabled={savingZone === item.zone_id}
                      onClick={() => saveLimit(item.zone_id)}
                      className="rounded bg-slate-800 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-700 disabled:opacity-50"
                    >
                      {savingZone === item.zone_id ? 'Saving…' : 'Save'}
                    </button>
                  </div>
                </td>
              )}
            </tr>
          ))}
          {items.length === 0 && (
            <tr>
              <td colSpan={isAdmin ? 8 : 7} className="py-5 text-center text-sm text-slate-400">
                No tank water monitoring records available.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  )
}
