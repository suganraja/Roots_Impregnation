import { useEffect, useState } from 'react'
import { api } from '../api.jsx'

export function useParams() {
  const [p, setP] = useState(null)
  useEffect(() => { api('/api/sessions/defaults').then(setP).catch(() => {}) }, [])
  return [p, setP]
}
const F = [['conf', 'Detection confidence', 0.05, 0.95, 0.05], ['iou', 'IoU threshold', 0.1, 0.95, 0.05], ['process_fps', 'Analysed FPS', 1, 15, 1],
  ['enter_fraction', 'Entry: min share inside zone', 0.5, 1, 0.05], ['exit_fraction', 'Exit: max share inside zone', 0, 0.3, 0.01],
  ['enter_confirm_s', 'Entry confirm (s)', 0, 30, 0.5], ['exit_confirm_s', 'Exit confirm (s)', 0, 30, 0.5]]
export default function Params({ p, setP }) {
  if (!p) return null
  return (
    <details className="card p-3"><summary className="cursor-pointer font-semibold text-sm">Detection &amp; zone-rule settings</summary>
      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3 mt-3">
        {F.map(([k, l, mn, mx, st]) => (<div key={k}><label className="label">{l}</label><input type="number" className="input w-full" min={mn} max={mx} step={st} value={p[k]} onChange={(e) => setP({ ...p, [k]: +e.target.value })} /></div>))}
      </div></details>
  )
}
