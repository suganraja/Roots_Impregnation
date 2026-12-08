import { useCallback, useEffect, useRef, useState } from 'react'

/**
 * Polygon zone editor drawn over a real CCTV frame.
 * - Pick a zone in the list, then "Draw" and click points on the frame (double-click or "Finish" to close).
 * - Drag a vertex to reshape, drag inside a polygon to move it, double-click a vertex to delete it,
 *   double-click an edge to insert a vertex, use Scale +/- to resize the selected polygon.
 * Coordinates are kept in the pixels of the frame image (natural size), independent of how it is displayed.
 */
const HIT = 10

export default function ZoneEditor({ imageUrl, zones, setZones, selected, setSelected, onImageSize }) {
  const canvasRef = useRef(null)
  const imgRef = useRef(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [drawing, setDrawing] = useState(false)
  const drag = useRef(null)

  // load image
  useEffect(() => {
    if (!imageUrl) { imgRef.current = null; setSize({ w: 0, h: 0 }); return }
    const im = new Image()
    im.onload = () => {
      imgRef.current = im
      setSize({ w: im.naturalWidth, h: im.naturalHeight })
      onImageSize?.(im.naturalWidth, im.naturalHeight)
    }
    im.src = imageUrl
  }, [imageUrl]) // eslint-disable-line

  const scale = useCallback(() => {
    const c = canvasRef.current
    return c && size.w ? c.clientWidth / size.w : 1
  }, [size])

  const draw = useCallback(() => {
    const c = canvasRef.current
    if (!c || !imgRef.current) return
    const k = c.clientWidth / size.w
    c.width = size.w * k
    c.height = size.h * k
    const g = c.getContext('2d')
    g.drawImage(imgRef.current, 0, 0, c.width, c.height)
    zones.forEach((z, zi) => {
      if (!z.points.length) return
      g.beginPath()
      z.points.forEach(([x, y], i) => (i ? g.lineTo(x * k, y * k) : g.moveTo(x * k, y * k)))
      const closed = !(drawing && zi === selected)
      if (closed) g.closePath()
      g.globalAlpha = 0.25
      g.fillStyle = z.color
      if (closed) g.fill()
      g.globalAlpha = 1
      g.lineWidth = zi === selected ? 3 : 2
      g.strokeStyle = z.color
      g.stroke()
      if (zi === selected) z.points.forEach(([x, y]) => { g.beginPath(); g.arc(x * k, y * k, 5, 0, 7); g.fillStyle = '#fff'; g.fill(); g.strokeStyle = z.color; g.stroke() })
      const [lx, ly] = z.points.reduce((a, p) => [Math.min(a[0], p[0]), Math.min(a[1], p[1])], [1e9, 1e9])
      g.font = 'bold 14px sans-serif'
      const label = `${z.zone_id} ${z.name}`
      const tw = g.measureText(label).width
      g.fillStyle = z.color
      g.fillRect(lx * k, ly * k - 20, tw + 10, 20)
      g.fillStyle = '#fff'
      g.fillText(label, lx * k + 5, ly * k - 5)
    })
  }, [zones, selected, size, drawing])

  useEffect(() => { draw() }, [draw])
  useEffect(() => { const f = () => draw(); window.addEventListener('resize', f); return () => window.removeEventListener('resize', f) }, [draw])

  const pos = (e) => {
    const r = canvasRef.current.getBoundingClientRect()
    const k = scale()
    return [(e.clientX - r.left) / k, (e.clientY - r.top) / k]
  }
  const update = (fn) => setZones((zs) => zs.map((z, i) => (i === selected ? fn(z) : z)))
  const inside = (pt, poly) => {
    let c = false
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const [xi, yi] = poly[i], [xj, yj] = poly[j]
      if (yi > pt[1] !== yj > pt[1] && pt[0] < ((xj - xi) * (pt[1] - yi)) / (yj - yi) + xi) c = !c
    }
    return c
  }

  const onDown = (e) => {
    if (!size.w) return
    const p = pos(e), k = scale()
    if (drawing) { update((z) => ({ ...z, points: [...z.points, p] })); return }
    // vertex of selected zone
    const z = zones[selected]
    if (z) {
      const vi = z.points.findIndex(([x, y]) => Math.hypot((x - p[0]) * k, (y - p[1]) * k) < HIT)
      if (vi >= 0) { drag.current = { type: 'v', vi }; canvasRef.current.setPointerCapture(e.pointerId); return }
    }
    // polygon body (topmost containing zone)
    for (let i = zones.length - 1; i >= 0; i--) {
      if (zones[i].points.length >= 3 && inside(p, zones[i].points)) {
        setSelected(i)
        drag.current = { type: 'm', last: p, zi: i }
        canvasRef.current.setPointerCapture(e.pointerId)
        return
      }
    }
  }
  const onMove = (e) => {
    const d = drag.current
    if (!d) return
    const p = pos(e)
    if (d.type === 'v') update((z) => ({ ...z, points: z.points.map((q, i) => (i === d.vi ? p : q)) }))
    if (d.type === 'm') {
      const dx = p[0] - d.last[0], dy = p[1] - d.last[1]
      d.last = p
      setZones((zs) => zs.map((z, i) => (i === d.zi ? { ...z, points: z.points.map(([x, y]) => [x + dx, y + dy]) } : z)))
    }
  }
  const onUp = () => { drag.current = null }
  const onDbl = (e) => {
    const p = pos(e), k = scale()
    if (drawing) { finish(true); return }
    const z = zones[selected]
    if (!z) return
    const vi = z.points.findIndex(([x, y]) => Math.hypot((x - p[0]) * k, (y - p[1]) * k) < HIT)
    if (vi >= 0 && z.points.length > 3) { update((zz) => ({ ...zz, points: zz.points.filter((_, i) => i !== vi) })); return }
    // insert on nearest edge
    let best = -1, bd = 12 / k
    z.points.forEach((a, i) => {
      const b = z.points[(i + 1) % z.points.length]
      const l2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 || 1
      const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / l2))
      const d = Math.hypot(p[0] - (a[0] + t * (b[0] - a[0])), p[1] - (a[1] + t * (b[1] - a[1])))
      if (d < bd) { bd = d; best = i }
    })
    if (best >= 0) update((zz) => { const pts = [...zz.points]; pts.splice(best + 1, 0, p); return { ...zz, points: pts } })
  }
  const finish = (fromDbl) => {
    // a double-click adds two points at the same spot; drop the duplicate
    update((z) => {
      let pts = z.points
      if (fromDbl && pts.length >= 2) {
        const a = pts[pts.length - 1], b = pts[pts.length - 2]
        if (Math.hypot(a[0] - b[0], a[1] - b[1]) < 4) pts = pts.slice(0, -1)
      }
      return { ...z, points: pts }
    })
    setDrawing(false)
  }
  const startDraw = () => { update((z) => ({ ...z, points: [] })); setDrawing(true) }
  const rescale = (f) => update((z) => {
    const cx = z.points.reduce((s, p) => s + p[0], 0) / z.points.length
    const cy = z.points.reduce((s, p) => s + p[1], 0) / z.points.length
    return { ...z, points: z.points.map(([x, y]) => [cx + (x - cx) * f, cy + (y - cy) * f]) }
  })
  const clear = () => { update((z) => ({ ...z, points: [] })); setDrawing(false) }
  const z = zones[selected]
  const ready = size.w > 0

  return (
    <div>
      <div className="flex flex-wrap gap-2 mb-2">
        <button className="btn btn-amber" disabled={!ready || !z} onClick={startDraw}>{z?.points.length ? 'Redraw' : 'Draw'} {z?.zone_id}</button>
        <button className="btn btn-primary" disabled={!drawing || (z?.points.length || 0) < 3} onClick={() => finish(false)}>Finish polygon</button>
        <button className="btn btn-ghost" disabled={!z?.points.length || drawing} onClick={() => rescale(1.05)}>Scale +</button>
        <button className="btn btn-ghost" disabled={!z?.points.length || drawing} onClick={() => rescale(0.95)}>Scale −</button>
        <button className="btn btn-ghost" disabled={!z?.points.length} onClick={clear}>Clear zone</button>
        <span className="text-xs text-slate-500 self-center">
          {drawing ? 'Click to add points, double-click to finish.' : 'Drag vertices to reshape, drag inside to move, double-click an edge to add a point, double-click a vertex to remove it.'}
        </span>
      </div>
      <div className="border border-slate-300 rounded-md overflow-hidden bg-slate-900 min-h-[200px]">
        {!ready && <div className="text-slate-400 text-sm p-8 text-center">Load a frame (from an uploaded video, the live camera, or an image file) to start drawing zones.</div>}
        <canvas ref={canvasRef} className={`w-full block ${ready ? '' : 'hidden'} ${drawing ? 'cursor-crosshair' : 'cursor-default'}`}
          style={{ touchAction: 'none' }} onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onDoubleClick={onDbl} />
      </div>
    </div>
  )
}
