import { useCallback, useEffect, useRef, useState } from 'react'

const HIT_DISTANCE = 10
const DOUBLE_CLICK_DISTANCE = 8

export default function ZoneEditor({ imageUrl, zones, setZones, selectedIndex, onImageSize, resetKey = 0 }) {
  const canvasRef = useRef(null)
  const imgRef = useRef(null)
  const dragRef = useRef(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [drawing, setDrawing] = useState(false)
  const [cursorPoint, setCursorPoint] = useState(null)
  const [status, setStatus] = useState('Select a zone, then start drawing.')
  const selected = zones[selectedIndex ?? 0] || null

  const pushZoneChange = useCallback((next, options = {}) => {
    setZones(next, options)
  }, [setZones])

  useEffect(() => {
    if (!imageUrl) {
      imgRef.current = null
      setSize({ w: 0, h: 0 })
      return
    }
    const image = new Image()
    image.onload = () => {
      imgRef.current = image
      setSize({ w: image.naturalWidth, h: image.naturalHeight })
      onImageSize?.(image.naturalWidth, image.naturalHeight)
    }
    image.src = imageUrl
  }, [imageUrl, onImageSize])

  useEffect(() => {
    setDrawing(false)
    setCursorPoint(null)
    setStatus('Select a zone, then start drawing.')
  }, [resetKey])

  const updateSelected = useCallback((update, options = {}) => {
    if (!selected) return
    pushZoneChange((all) => all.map((zone, index) => index === (selectedIndex ?? 0) ? update(zone) : zone), options)
  }, [selected, selectedIndex, pushZoneChange])

  const pointFromEvent = useCallback((event) => {
    const canvas = canvasRef.current
    if (!canvas || !size.w || !size.h) return null
    const rect = canvas.getBoundingClientRect()
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) return null
    const x = Math.max(0, Math.min(size.w, ((event.clientX - rect.left) / rect.width) * size.w))
    const y = Math.max(0, Math.min(size.h, ((event.clientY - rect.top) / rect.height) * size.h))
    return [Number(x.toFixed(2)), Number(y.toFixed(2))]
  }, [size])

  const polygonArea = (points) => {
    let area = 0
    points.forEach(([x1, y1], index) => {
      const [x2, y2] = points[(index + 1) % points.length]
      area += x1 * y2 - x2 * y1
    })
    return Math.abs(area / 2)
  }

  const validatePolygon = useCallback((points) => {
    if (!points || points.length < 3) return 'Add at least three points.'
    const distinct = new Set(points.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`))
    if (distinct.size < 3) return 'A valid polygon needs three distinct vertices.'
    if (points.some(([x, y]) => x < 0 || y < 0 || x > size.w || y > size.h)) return 'Points must remain inside the camera image.'
    if (polygonArea(points) < 0.01) return 'Polygon has zero area.'
    return null
  }, [size])

  const draw = useCallback(() => {
    const canvas = canvasRef.current
    const image = imgRef.current
    if (!canvas || !image || !size.w || !size.h) return
    canvas.width = size.w
    canvas.height = size.h
    const context = canvas.getContext('2d')
    context.clearRect(0, 0, canvas.width, canvas.height)
    context.drawImage(image, 0, 0, canvas.width, canvas.height)

    zones.forEach((zone, zoneIndex) => {
      const points = zone.points || []
      if (!points.length) return
      context.beginPath()
      points.forEach(([x, y], index) => index ? context.lineTo(x, y) : context.moveTo(x, y))
      const closed = !(drawing && zoneIndex === (selectedIndex ?? 0))
      if (closed) context.closePath()
      if (closed) {
        context.globalAlpha = 0.22
        context.fillStyle = zone.color
        context.fill()
      }
      context.globalAlpha = 1
      context.lineWidth = zoneIndex === (selectedIndex ?? 0) ? 3 : 2
      context.strokeStyle = zone.color
      context.stroke()

      if (zoneIndex === (selectedIndex ?? 0)) {
        points.forEach(([x, y]) => {
          context.beginPath()
          context.arc(x, y, 5, 0, Math.PI * 2)
          context.fillStyle = '#ffffff'
          context.fill()
          context.strokeStyle = zone.color
          context.stroke()
        })
      }

      if (drawing && zoneIndex === (selectedIndex ?? 0) && cursorPoint && points.length) {
        const last = points[points.length - 1]
        context.beginPath()
        context.moveTo(last[0], last[1])
        context.lineTo(cursorPoint[0], cursorPoint[1])
        context.setLineDash([8, 6])
        context.strokeStyle = zone.color
        context.stroke()
        context.setLineDash([])
      }

      if (points.length) {
        const lx = Math.min(...points.map(point => point[0]))
        const ly = Math.min(...points.map(point => point[1]))
        const label = `${zone.zone_id} ${zone.name || ''}`
        context.font = 'bold 14px Arial'
        const textWidth = context.measureText(label).width
        context.fillStyle = zone.color
        context.fillRect(lx, Math.max(0, ly - 22), textWidth + 12, 22)
        context.fillStyle = '#ffffff'
        context.fillText(label, lx + 6, Math.max(15, ly - 7))
      }
    })
  }, [zones, size, drawing, selectedIndex, cursorPoint])

  useEffect(() => { draw() }, [draw])
  useEffect(() => {
    const redraw = () => window.requestAnimationFrame(draw)
    window.addEventListener('resize', redraw)
    return () => window.removeEventListener('resize', redraw)
  }, [draw])

  const startDrawing = () => {
    if (!selected) {
      setStatus('Select a zone before starting drawing.')
      return
    }
    updateSelected(zone => ({ ...zone, points: [] }), { record: true })
    setDrawing(true)
    setCursorPoint(null)
    setStatus('Drawing started. Click to add points.')
  }

  const finishDrawing = useCallback((fromDoubleClick = false) => {
    if (!selected) return
    let points = selected.points || []
    if (fromDoubleClick && points.length >= 2) {
      const last = points[points.length - 1]
      const previous = points[points.length - 2]
      if (Math.hypot(last[0] - previous[0], last[1] - previous[1]) <= DOUBLE_CLICK_DISTANCE) {
        points = points.slice(0, -1)
      }
    }
    const validationError = validatePolygon(points)
    if (validationError) {
      setStatus(validationError)
      return
    }
    updateSelected(zone => ({ ...zone, points }), { record: true })
    setDrawing(false)
    setCursorPoint(null)
    setStatus('Polygon completed.')
  }, [selected, updateSelected, validatePolygon])

  const undoLastPoint = () => {
    if (!drawing) {
      setStatus('Start drawing before undoing a point.')
      return
    }
    updateSelected(zone => ({ ...zone, points: (zone.points || []).slice(0, -1) }), { record: true })
    setStatus('Last point removed.')
  }

  const clearDrawing = () => {
    updateSelected(zone => ({ ...zone, points: [] }))
    setDrawing(false)
    setCursorPoint(null)
    setStatus('Current drawing cleared.')
  }

  const cancelDrawing = () => clearDrawing()

  const editExistingZone = () => {
    if (!selected) {
      setStatus('Select a zone before editing.')
      return
    }
    if (!(selected.points || []).length) {
      setStatus('This zone has no saved polygon. Use Start Drawing.')
      return
    }
    setDrawing(true)
    setCursorPoint(null)
    setStatus('Editing existing zone. Drag points or start a redraw.')
  }

  const pointInPolygon = (point, polygon) => {
    const [px, py] = point
    let inside = false
    for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
      const [xi, yi] = polygon[i]
      const [xj, yj] = polygon[j]
      const intersects = ((yi > py) !== (yj > py)) &&
        (px < ((xj - xi) * (py - yi)) / ((yj - yi) || Number.EPSILON) + xi)
      if (intersects) inside = !inside
    }
    return inside
  }

  const onPointerDown = (event) => {
    if (!size.w) return
    event.preventDefault()
    const point = pointFromEvent(event)
    if (!point) return

    if (drawing) {
      const current = selected?.points || []
      if (current.some(([x, y]) => Math.hypot(x - point[0], y - point[1]) < 1)) {
        setStatus('Duplicate point ignored.')
        return
      }
      updateSelected(zone => ({ ...zone, points: [...(zone.points || []), point] }), { record: true })
      setStatus(`${(current.length + 1)} point(s). Click to add more; double-click or Finish to complete.`)
      return
    }

    if (!selected) return
    const rect = canvasRef.current.getBoundingClientRect()
    const scaleX = rect.width / size.w
    const scaleY = rect.height / size.h
    const vertexIndex = selected.points.findIndex(([x, y]) =>
      Math.hypot((x - point[0]) * scaleX, (y - point[1]) * scaleY) < HIT_DISTANCE
    )
    if (vertexIndex >= 0) {
      dragRef.current = { type: 'vertex', index: vertexIndex }
      canvasRef.current.setPointerCapture(event.pointerId)
      pushZoneChange((all) => all, { begin: true })
      return
    }
    if (pointInPolygon(point, selected.points || [])) {
      dragRef.current = { type: 'move', start: point, points: (selected.points || []).map(p => [...p]) }
      canvasRef.current.setPointerCapture(event.pointerId)
      pushZoneChange((all) => all, { begin: true })
    }
  }

  const onPointerMove = (event) => {
    const point = pointFromEvent(event)
    if (!point) return
    if (drawing) setCursorPoint(point)
    const drag = dragRef.current
    if (!drag) return
    if (drag.type === 'vertex') {
      updateSelected(zone => ({
        ...zone,
        points: zone.points.map((vertex, index) => index === drag.index ? point : vertex),
      }), { record: false })
    } else if (drag.type === 'move') {
      const dx = point[0] - drag.start[0]
      const dy = point[1] - drag.start[1]
      updateSelected(zone => ({
        ...zone,
        points: drag.points.map(([x, y]) => [
          Math.max(0, Math.min(size.w, x + dx)),
          Math.max(0, Math.min(size.h, y + dy)),
        ]),
      }), { record: false })
    }
  }

  const onPointerUp = (event) => {
    dragRef.current = null
    if (canvasRef.current?.hasPointerCapture?.(event.pointerId)) {
      canvasRef.current.releasePointerCapture(event.pointerId)
    }
  }

  const onDoubleClick = (event) => {
    event.preventDefault()
    event.stopPropagation()
    if (drawing) {
      finishDrawing(true)
      return
    }
    const point = pointFromEvent(event)
    if (!point || !selected) return
    const rect = canvasRef.current.getBoundingClientRect()
    const scaleX = rect.width / size.w
    const scaleY = rect.height / size.h
    const index = selected.points.findIndex(([x, y]) =>
      Math.hypot((x - point[0]) * scaleX, (y - point[1]) * scaleY) < HIT_DISTANCE
    )
    if (index >= 0) {
      updateSelected(zone => ({
        ...zone,
        points: zone.points.filter((_, vertexIndex) => vertexIndex !== index),
      }), { record: true })
      setStatus('Vertex removed.')
    }
  }

  const resizePolygon = (factor) => {
    if (!selected || (selected.points || []).length < 3) return
    const points = selected.points
    const cx = points.reduce((sum, p) => sum + p[0], 0) / points.length
    const cy = points.reduce((sum, p) => sum + p[1], 0) / points.length
    updateSelected(zone => ({
      ...zone,
      points: zone.points.map(([x, y]) => [
        Math.max(0, Math.min(size.w, cx + (x - cx) * factor)),
        Math.max(0, Math.min(size.h, cy + (y - cy) * factor)),
      ]),
    }), { record: true })
  }

  const ready = Boolean(size.w && size.h && selected)

  return (
    <div>
      <div className="flex flex-wrap gap-2 mb-2">
        <button type="button" className="btn btn-amber" disabled={!ready} onClick={startDrawing}>
          Start Drawing
        </button>
        <button type="button" className="btn btn-primary" disabled={!drawing} onClick={() => finishDrawing(false)}>
          Finish Drawing
        </button>
        <button type="button" className="btn btn-ghost" disabled={!selected?.points?.length || drawing} onClick={editExistingZone}>
          Edit Existing Zone
        </button>
        <button type="button" className="btn btn-ghost" disabled={!selected?.points?.length || drawing} onClick={() => resizePolygon(0.95)}>
          Scale -
        </button>
        <button type="button" className="btn btn-ghost" disabled={!selected?.points?.length || drawing} onClick={() => resizePolygon(1.05)}>
          Scale +
        </button>
        <span className="text-xs text-slate-600 self-center" role="status">{status}</span>
      </div>
      <div className="border border-slate-300 rounded-md overflow-hidden bg-slate-900 min-h-[200px]">
        {!ready ? (
          <div className="text-slate-400 text-sm p-8 text-center">Load a live frame to start drawing zones.</div>
        ) : (
          <canvas
            ref={canvasRef}
            className={`block w-full ${drawing ? 'cursor-crosshair' : 'cursor-default'}`}
            style={{ touchAction: 'none', aspectRatio: `${size.w} / ${size.h}`, height: 'auto' }}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerCancel={onPointerUp}
            onDoubleClick={onDoubleClick}
            onContextMenu={event => event.preventDefault()}
          />
        )}
      </div>
    </div>
  )
}
