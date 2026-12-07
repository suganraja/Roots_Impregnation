import { ZONE_COLORS, ZONE_NAMES, fmtDur } from '../api.jsx'

const STATUS = {
  ACTIVE: 'bg-blue-100 text-blue-800',
  COMPLETED: 'bg-green-100 text-green-800',
  INCOMPLETE: 'bg-orange-100 text-orange-800',
}
export const StatusBadge = ({ status }) => (
  <span className={`px-2.5 py-1 rounded-full text-[13px] font-semibold leading-5 ${STATUS[status] || 'bg-slate-100 text-slate-700'}`}>{status}</span>
)
export const ZoneChip = ({ id }) =>
  id ? (
    <span className="inline-flex items-center gap-2 text-[15px] leading-6">
      <span className="w-2.5 h-2.5 rounded-full" style={{ background: ZONE_COLORS[id] || '#64748b' }} />
      {ZONE_NAMES[id] || id}
    </span>
  ) : <span className="text-slate-400">—</span>

export const Stat = ({ label, value, sub, accent }) => (
  <div className="card p-4">
    <div className="text-[13px] font-semibold uppercase tracking-wide text-slate-600">{label}</div>
    <div className="text-3xl font-bold mt-1" style={accent ? { color: accent } : {}}>{value}</div>
    {sub && <div className="text-sm leading-relaxed text-slate-600 mt-1">{sub}</div>}
  </div>
)

export const Banner = ({ kind = 'info', children }) => {
  const c = { info: 'bg-blue-50 border-blue-200 text-blue-800', error: 'bg-red-50 border-red-200 text-red-800', warn: 'bg-amber-50 border-amber-200 text-amber-900', ok: 'bg-green-50 border-green-200 text-green-800' }[kind]
  return <div className={`border rounded-md px-4 py-3 text-[15px] leading-relaxed ${c}`}>{children}</div>
}

/* One cell of the per-zone duration columns */
export function DurCell({ b, zone }) {
  const z = b.zones?.[zone]
  if (z?.duration_s != null) return <span className="text-[15px] leading-6">{fmtDur(z.duration_s)}</span>
  if (b.live && b.live.zone === zone && b.live.zone_elapsed_s != null)
    return <span className="text-[15px] leading-6 text-blue-700 font-semibold">{fmtDur(b.live.zone_elapsed_s)} <span className="inline-block w-1.5 h-1.5 bg-blue-500 rounded-full animate-pulse" /></span>
  if (z?.entry_at && !z.exit_at) return <span className="text-[15px] leading-6 text-blue-700">in zone</span>
  return <span className="text-[15px] leading-6 text-slate-400">—</span>
}
