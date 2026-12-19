/* Live Connection: real service health (backend, DB, WebSocket, model, cameras, machines). Polls every 5 s.
   "CONFIGURED" never means reachable - reachability comes only from real tests. Nothing is simulated. */
import { api, useLive, usePoll } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { Loading, PageHeader, Pill } from '../components/common.jsx'
import { formatIST } from '../time.js'

const CLS = {
  ONLINE: 'bg-green-100 text-green-800', HEALTHY: 'bg-green-100 text-green-800', STREAMING: 'bg-green-100 text-green-800', CONNECTED: 'bg-green-100 text-green-800',
  CONFIGURED: 'bg-blue-100 text-blue-800', DEGRADED: 'bg-amber-100 text-amber-900', DISCONNECTED: 'bg-red-100 text-red-800', OFFLINE: 'bg-red-100 text-red-800',
  CONNECTING: 'bg-blue-100 text-blue-800', RECONNECTING: 'bg-amber-100 text-amber-900', ERROR: 'bg-red-100 text-red-800',
  NOT_CONFIGURED: 'bg-slate-200 text-slate-600',
}
const S = ({ v }) => <Pill cls={CLS[v] || 'bg-slate-100 text-slate-700'}>{String(v).replace('_', ' ')}</Pill>
const uptime = (s) => `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`

export default function LiveConnection() {
  const { connected } = useLive()
  const [d, error, refresh] = usePoll(
    signal => api('/api/connection', { signal }),
    5000,
    [],
    'live-connection',
  )
  const card = (title, status, lines) => (
    <div className="card p-4"><div className="flex items-center justify-between"><h3 className="rcpl-live-card-title">{title}</h3><S v={status} /></div>
      <div className="rcpl-live-card-details mt-2 space-y-1 text-slate-600">{lines.map((l) => <div key={l}>{l}</div>)}</div></div>)

  return (
    <div id="rcpl-live-monitoring-typography" className="space-y-5">
      <style>{`
        #rcpl-live-monitoring-typography,
        #rcpl-live-monitoring-typography * {
          font-family: Arial, sans-serif;
        }
        #rcpl-live-monitoring-typography .rcpl-live-card-title {
          font-size: 18px;
          line-height: 1.4;
          font-weight: 700;
        }
        #rcpl-live-monitoring-typography .rcpl-live-card-details {
          font-size: 14px;
          line-height: 1.6;
        }
        #rcpl-live-monitoring-typography .rcpl-live-section-title {
          font-size: 20px;
          line-height: 1.35;
          font-weight: 700;
        }
        #rcpl-live-monitoring-typography .rcpl-live-description {
          font-size: 14px;
          line-height: 1.5;
        }
        #rcpl-live-monitoring-typography .rcpl-live-table {
          min-width: 840px;
          width: 100%;
          table-layout: fixed;
          border-collapse: collapse;
        }
        #rcpl-live-monitoring-typography .rcpl-live-table th {
          padding: 13px 12px;
          font-size: 14px;
          line-height: 1.4;
          font-weight: 700;
          text-align: left;
          white-space: normal;
          overflow-wrap: break-word;
        }
        #rcpl-live-monitoring-typography .rcpl-live-table td {
          padding: 13px 12px;
          font-size: 14px;
          line-height: 1.5;
          vertical-align: middle;
          white-space: normal;
          overflow-wrap: anywhere;
        }
        #rcpl-live-monitoring-typography .rcpl-live-stale {
          font-size: 13px;
          line-height: 1.4;
          font-weight: 600;
        }
        @media (max-width: 640px) {
          #rcpl-live-monitoring-typography .rcpl-live-table th,
          #rcpl-live-monitoring-typography .rcpl-live-table td {
            padding: 11px 10px;
          }
        }
      `}</style>
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / CONNECTIVITY" title="Live Connection" subtitle="Real-time health of every service and device link. Refreshes every 5 seconds." />
      {error && <Banner kind="error">Cannot reach the backend: {error}{!d && <> <button type="button" className="btn btn-ghost !py-1" onClick={refresh}>Retry</button></>}</Banner>}
      {!d ? <Loading /> : (
        <>
          <div className="flex flex-wrap items-center gap-3 text-sm"><span>Overall</span><S v={d.overall} /><span className="text-slate-400">Checked {formatIST(d.checked_at)}</span></div>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {card('Backend API', d.backend.status, [`Uptime ${uptime(d.backend.uptime_s)}`, `Version ${d.backend.version}`])}
            {card('Database', d.database.status, [d.database.engine, d.database.latency_ms != null ? `Latency ${d.database.latency_ms} ms` : d.database.error || ''])}
            {card('WebSocket', connected ? 'CONNECTED' : 'DISCONNECTED', [`This browser: ${connected ? 'connected' : 'reconnecting'}`, `Server clients: ${d.websocket.connected_clients}`])}
            {card('Detection model', d.detection_model.loaded ? 'ONLINE' : 'OFFLINE', [d.detection_model.error || 'best.pt loaded', `Active analyses: ${d.analysis.active_sessions}`, d.storage.data_dir_free_gb != null ? `Free disk: ${d.storage.data_dir_free_gb} GB` : ''].filter(Boolean))}
          </div>

          <section className="card overflow-x-auto"><div className="border-b px-4 py-3"><h2 className="rcpl-live-section-title">Cameras</h2><p className="rcpl-live-description text-slate-600">{d.note}</p></div>
            <table className="rcpl-live-table"><colgroup><col style={{ width: "110px" }} /><col style={{ width: "190px" }} /><col style={{ width: "130px" }} /><col style={{ width: "130px" }} /><col style={{ width: "100px" }} /><col style={{ width: "180px" }} /></colgroup><thead><tr><th>Camera</th><th>Name</th><th>Status</th><th>IP / ONVIF configured</th><th>Zones</th><th>Live session</th></tr></thead>
              <tbody>{d.cameras.map((c) => <tr key={c.id}><td className="font-medium">{c.id}</td><td>{c.name}</td><td><S v={c.status} /></td><td>{(c.connection_configured ?? c.rtsp_configured) ? 'Yes' : 'No'}</td><td>{c.zones_configured}</td><td>{c.live_session_state || '—'}</td></tr>)}</tbody></table></section>

          <section className="card overflow-x-auto"><div className="border-b px-4 py-3"><h2 className="rcpl-live-section-title">Machines</h2></div>
            {d.machines.length === 0 ? <div className="p-6 text-center text-sm text-slate-400">No machine registered. Status stays NOT CONFIGURED until a real controller adapter is set up.</div> : (
              <table className="rcpl-live-table"><colgroup><col style={{ width: "170px" }} /><col style={{ width: "140px" }} /><col style={{ width: "130px" }} /><col style={{ width: "190px" }} /><col style={{ width: "260px" }} /></colgroup><thead><tr><th>Machine</th><th>Protocol</th><th>Status</th><th>Last communication</th><th>Last error</th></tr></thead>
                <tbody>{d.machines.map((m) => <tr key={m.id}><td className="font-medium">{m.name}</td><td>{m.protocol}</td><td><S v={m.status} />{m.stale && <span className="rcpl-live-stale ml-2 text-amber-700">stale</span>}</td>
                  <td>{m.last_communication_at ? formatIST(m.last_communication_at) : 'Never'}</td><td className="min-w-[240px] whitespace-normal break-words">{m.last_error || '—'}</td></tr>)}</tbody></table>)}
          </section>
        </>)}
    </div>
  )
}
