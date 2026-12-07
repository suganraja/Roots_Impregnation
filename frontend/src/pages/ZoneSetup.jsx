import { useEffect, useState } from 'react'
import { api } from '../api.jsx'
import ZoneEditor from '../components/ZoneEditor.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import './ZoneSetup.css'

export default function ZoneSetup() {
  const camId = 'CAM-01'
  const [zones, setZones] = useState([])
  const [selected, setSelected] = useState(0)
  const [uploads, setUploads] = useState([])
  const [src, setSrc] = useState({ kind: 'none' })
  const [t, setT] = useState(0)
  const [imageUrl, setImageUrl] = useState(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [msg, setMsg] = useState(null)
  const [saved, setSaved] = useState(null)

  useEffect(() => {
    api(`/api/cameras/${camId}/zones`).then((d) => {
      setZones(d.zones)
      setSaved(d.zones.filter((z) => z.points.length).length)
      const fw = d.zones.find((z) => z.frame_width)
      if (fw) setSize({ w: fw.frame_width, h: fw.frame_height })
    }).catch((e) => setMsg({ kind: 'error', text: e.message }))
    api('/api/uploads').then(setUploads).catch(() => {})
  }, [])

  const loadFrame = (kind, id, time = 0) => {
    setSrc({ kind, id })
    if (kind === 'video') setImageUrl(`/api/uploads/${id}/snapshot?t=${time}&_=${Date.now()}`)
    if (kind === 'camera') setImageUrl(`/api/cameras/${camId}/snapshot?_=${Date.now()}`)
  }
  const fromFile = (f) => { if (f) { setSrc({ kind: 'file' }); setImageUrl(URL.createObjectURL(f)) } }

  const patch = (i, p) => setZones((zs) => zs.map((z, k) => (k === i ? { ...z, ...p } : z)))

  const save = async () => {
    if (!size.w) { setMsg({ kind: 'error', text: 'Load a frame first so the camera resolution is known.' }); return }
    // zones drawn on an older frame size are rescaled to the current frame so everything shares one resolution
    const out = zones.map((z) => {
      if (z.points.length && z.frame_width && z.frame_width !== size.w) {
        const sx = size.w / z.frame_width, sy = size.h / z.frame_height
        return { ...z, points: z.points.map(([x, y]) => [x * sx, y * sy]) }
      }
      return z
    })
    try {
      const d = await api(`/api/cameras/${camId}/zones`, { method: 'PUT', json: { frame_width: size.w, frame_height: size.h, zones: out.filter((z) => z.points.length >= 3) } })
      setZones(d.zones)
      setSaved(d.zones.filter((z) => z.points.length).length)
      setMsg({ kind: 'ok', text: `Saved ${d.zones.filter((z) => z.points.length).length} zone(s) at ${size.w}×${size.h}. They are restored automatically after a restart.` })
    } catch (e) { setMsg({ kind: 'error', text: e.message }) }
  }

  return (
    <div className="zone-setup-page">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / CONFIGURATION"
        title="Zone & Tank Setup"
        subtitle="Draw a polygon around each tank's working area on a real CCTV frame. A basket counts as inside when most of its box is inside the polygon, so draw the area the whole basket occupies, not just the rim."
      />
      {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
      <div className="zone-workspace-grid">
        <div className="zone-frame-panel">
          <div className="zone-source-toolbar">
            <div className="zone-source-card zone-source-video">
              <label className="label">Frame from uploaded video</label>
              <select className="input" value={src.kind === 'video' ? src.id : ''} onChange={(e) => e.target.value && loadFrame('video', e.target.value, t)}>
                <option value="">Select video…</option>
                {uploads.map((u) => <option key={u.id} value={u.id}>{u.filename}</option>)}
              </select>
            </div>
            {src.kind === 'video' && (
              <div className="zone-source-time">
                <label className="label">Time (s)</label>
                <input type="number" min="0" className="input w-24" value={t} onChange={(e) => setT(+e.target.value)} onBlur={() => loadFrame('video', src.id, t)} />
              </div>
            )}
            <div className="zone-source-card zone-source-live"><button className="btn btn-ghost" onClick={() => loadFrame('camera')}>Live camera frame</button></div>
            <div className="zone-source-card zone-source-image"><label className="btn btn-ghost cursor-pointer">Image file…<input type="file" accept="image/*" hidden onChange={(e) => fromFile(e.target.files[0])} /></label></div>
            {size.w > 0 && <span className="text-xs text-slate-500">Resolution {size.w}×{size.h}</span>}
          </div>
          <ZoneEditor imageUrl={imageUrl} zones={zones} setZones={setZones} selected={selected} setSelected={setSelected}
            onImageSize={(w, h) => setSize({ w, h })} />
        </div>
        <div className="zone-side-panel">
          <div className="zone-config-panel">
            <div className="zone-config-heading"><div><span className="zone-eyebrow">TANK CONFIGURATION</span><h2>Zone definitions</h2><p>Configure the working area for each process tank.</p></div><span className="zone-count-chip">{zones.length} ZONES</span></div>
            {zones.map((z, i) => (
              <div key={z.zone_id} onClick={() => setSelected(i)} className={`zone-config-card ${i === selected ? 'zone-config-selected' : ''}`}>
                <div className="zone-config-card-heading">
                  <input type="color" value={z.color} onChange={(e) => patch(i, { color: e.target.value })} className="w-6 h-6 p-0 border-0 bg-transparent" />
                  <span className="font-mono text-xs bg-slate-200 rounded px-1.5">{z.zone_id}</span>
                  <input className="input flex-1 min-w-0" value={z.name} onChange={(e) => patch(i, { name: e.target.value })} />
                </div>
                <div className="zone-config-meta">{z.process} · {z.points.length >= 3 ? `${z.points.length} points` : <span className="text-red-600">not drawn</span>}</div>
              </div>
            ))}
            <button className="btn btn-primary zone-save-button" onClick={save}>Save all zone configurations</button>
            {saved !== null && <div className="text-xs text-slate-500">{saved} of {zones.length} zones currently saved on the server.</div>}
          </div>
          <div className="zone-process-info-card"><span className="zone-process-info-icon" aria-hidden="true">i</span><p>The process order is Z1 → Z2 → Z3 → Z4. Extra tanks can be added later by adding zone definitions; the state machine follows the saved order.</p></div>
        </div>
      </div>
    </div>
  )
}
