import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, Layers, RefreshCw } from 'lucide-react'
import { api } from '../api.jsx'
import { formatIST } from '../time.js'

const ghostBtn = 'inline-flex items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] px-3 py-1.5 text-xs font-semibold text-[#171717] transition hover:border-[#FED7AA] hover:bg-[#FFF7ED] hover:text-[#EA580C]'

function StateBadge({ state }) {
  const s = String(state || 'WAITING').toUpperCase()
  const cls = s === 'COMPLETED' || s === 'CONFIRMED' || s === 'PROCESSING'
    ? 'border-[#FED7AA] bg-[#FFF7ED] text-[#EA580C]'
    : s === 'HOLD' || s === 'EXCEPTION' || s === 'TIMEOUT_EXCEPTION' || s === 'CAMERA_DISCONNECTED'
      ? 'border-red-200 bg-red-50 text-red-700'
      : 'border-[#E5E7EB] bg-[#F8FAFC] text-[#737373]'
  return <span className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold tracking-wide ${cls}`}>{s.replace(/_/g, ' ')}</span>
}

function fmt(val) {
  return val ? formatIST(val) : '—'
}

export default function Method2Queue() {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api('/api/method2/dashboard')
      setData(res)
    } catch (err) {
      setError(err?.status === 404
        ? 'Route /api/method2/dashboard is not loaded yet. Restart Uvicorn (reload=False) to activate Method 2 queue APIs.'
        : (err.message || 'Unable to load Method 2 dashboard'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
    const id = setInterval(load, 10000)
    return () => clearInterval(id)
  }, [load])

  async function resolveExc(excId) {
    try {
      await api(`/api/method2/exceptions/${excId}/resolve`, {
        json: { status: 'RESOLVED', resolution_note: 'Resolved via Method 2 Queue dashboard' },
      })
      load()
    } catch (err) {
      setError(err.message || 'Could not resolve exception')
    }
  }

  return (
    <div className="space-y-4 text-[#171717]">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm">
        <div className="flex items-center gap-2.5">
          <span className="rounded-lg border border-[#FED7AA] bg-[#FFF7ED] p-2 text-[#F97316]"><Layers size={18} /></span>
          <div>
            <h1 className="text-base font-bold">Method 2 – Pre-Assigned Batch Queue &amp; Zone Waiting State</h1>
            <p className="text-xs text-[#737373]">Live Z1 two-basket confirmation, expected routes, independent zone waiting queues, and exceptions.</p>
          </div>
        </div>
        <button type="button" onClick={load} className={ghostBtn}>
          <RefreshCw size={13} className={loading ? 'animate-spin text-[#F97316]' : ''} /> Refresh
        </button>
      </div>

      {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-xs font-medium text-red-700">{error}</div>}

      {data && (
        <>
          {/* VIP Tank (Z1) */}
          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
            <h2 className="text-sm font-bold">VIP Tank (Z1) – Two-Basket Confirmation (Capacity: {data.vip_tank.capacity})</h2>
            {data.vip_tank.waiting_baskets.length === 0 ? (
              <p className="text-xs text-[#737373]">No pending first basket waiting for a second basket in Z1.</p>
            ) : (
              <div className="grid gap-2 sm:grid-cols-2">
                {data.vip_tank.waiting_baskets.map(b => (
                  <div key={b.id} className="rounded-lg border border-[#FED7AA] bg-[#FFF7ED]/60 p-3 text-xs">
                    <div className="flex items-center justify-between">
                      <strong className="font-mono">{b.temp_track_id}</strong>
                      <StateBadge state={b.status} />
                    </div>
                    <div className="mt-1 text-[#737373]">Camera: {b.camera_id} · Original Entry: {fmt(b.original_entry_at)}</div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* 7 Zone Waiting Queues */}
          <section className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {data.zones.map(z => (
              <div key={z.zone_id} className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-3.5 shadow-sm space-y-2">
                <div className="flex items-center justify-between border-b border-[#F8FAFC] pb-2">
                  <div>
                    <h3 className="text-xs font-bold">{z.zone_id} – {z.name}</h3>
                    <p className="text-[10px] text-[#737373]">{z.camera_id} · Capacity {z.capacity}</p>
                  </div>
                  <span className="text-[10px] font-semibold text-[#737373]">Done: {z.completed_count}</span>
                </div>
                <div className="space-y-1 text-[11px]">
                  <div className="font-semibold text-[#EA580C]">Active ({z.active.length})</div>
                  {z.active.map(a => (
                    <div key={a.id} className="rounded border border-[#FED7AA] bg-[#FFF7ED] px-2 py-1 font-mono">
                      {a.batch_id} / {a.basket_id} <StateBadge state={a.queue_state} />
                    </div>
                  ))}
                  {!z.active.length && <p className="text-[#737373]">Empty</p>}
                </div>
                <div className="space-y-1 text-[11px]">
                  <div className="font-semibold text-[#171717]">Waiting Queue ({z.waiting.length})</div>
                  {z.waiting.slice(0, 5).map(w => (
                    <div key={w.id} className="flex items-center justify-between rounded border border-[#E5E7EB] bg-[#F8FAFC] px-2 py-1 font-mono">
                      <span>#{w.queue_position} {w.batch_id}/{w.basket_id}</span>
                      <StateBadge state={w.queue_state} />
                    </div>
                  ))}
                  {!z.waiting.length && <p className="text-[#737373]">No waiting baskets</p>}
                </div>
              </div>
            ))}
          </section>

          {/* Active & Completed Batches */}
          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
            <h2 className="text-sm font-bold">Expected Route &amp; Batch Lifecycle ({data.batches.length})</h2>
            {!data.batches.length ? (
              <p className="text-xs text-[#737373]">No Method 2 batches created yet.</p>
            ) : (
              <div className="space-y-2 text-xs">
                {data.batches.map(b => (
                  <div key={b.batch_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] px-3 py-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <strong className="font-mono">{b.batch_id}</strong>
                      <span className="font-mono text-[#737373]">{b.baskets.join(', ')}</span>
                      <StateBadge state={b.status} />
                    </div>
                    <span className="font-mono text-[#737373]">Steps: {b.completed_steps} / {b.total_steps}</span>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Open Exceptions */}
          <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-4 shadow-sm space-y-2">
            <h2 className="flex items-center gap-2 text-sm font-bold">
              {data.open_exceptions.length ? <AlertTriangle size={15} className="text-red-600" /> : <CheckCircle2 size={15} className="text-[#F97316]" />}
              Open Exceptions ({data.open_exceptions.length})
            </h2>
            {!data.open_exceptions.length ? (
              <p className="text-xs text-[#737373]">No open Method 2 exceptions.</p>
            ) : (
              <div className="space-y-1.5 text-xs">
                {data.open_exceptions.map(e => (
                  <div key={e.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50/40 px-3 py-2">
                    <div>
                      <strong className="font-mono text-red-700">{e.exception_type}</strong>
                      <span className="ml-2 text-[#171717]">{e.reason}</span>
                    </div>
                    <button type="button" onClick={() => resolveExc(e.id)} className={ghostBtn}>Resolve</button>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}
