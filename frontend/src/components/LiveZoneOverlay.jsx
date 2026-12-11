import { useCallback, useEffect, useRef } from 'react'

/**
 * Draws saved Global LIVE zone polygons over a camera's live stream image.
 * Points are stored in ORIGINAL frame pixels and rescaled to the rendered
 * image on every draw, so overlays stay accurate under window resize,
 * image size and aspect-ratio changes. One overlay per camera tile - a
 * failing camera never touches the other cameras' overlays.
 */
export default function LiveZoneOverlay({ imageRef, zones }) {
  const canvasRef = useRef(null)

  const draw = useCallback(() => {
    const img = imageRef.current
    const canvas = canvasRef.current
    if (!img || !canvas || !zones) return

    const { left, top, width, height } = img.getBoundingClientRect()
    if (width <= 0 || height <= 0) return

    canvas.style.position = 'absolute'
    const parentRect = canvas.parentElement?.getBoundingClientRect()
    canvas.style.left = `${Math.round(left - (parentRect?.left || left))}px`
    canvas.style.top = `${Math.round(top - (parentRect?.top || top))}px`
    canvas.style.width = `${Math.round(width)}px`
    canvas.style.height = `${Math.round(height)}px`
    canvas.style.pointerEvents = 'none'
    canvas.width = Math.round(width)
    canvas.height = Math.round(height)

    const g = canvas.getContext('2d')
    g.clearRect(0, 0, canvas.width, canvas.height)

    const saved = zones.filter((z) => z && z.points && z.points.length >= 3)
    saved.forEach((z) => {
      const ow = z.frame_width || width
      const oh = z.frame_height || height
      const sx = width / ow
      const sy = height / oh
      const pts = z.points.map(([x, y]) => [x * sx, y * sy])
      if (pts.length < 3) return

      g.beginPath()
      pts.forEach((p, i) => (i === 0 ? g.moveTo(p[0], p[1]) : g.lineTo(p[0], p[1])))
      g.closePath()

      g.globalAlpha = 0.2
      g.fillStyle = z.color
      g.fill()

      g.globalAlpha = 1
      g.lineWidth = 2.5
      g.strokeStyle = z.color
      g.stroke()

      g.lineWidth = 1.5
      g.strokeStyle = '#ffffff'
      g.stroke()

      const [lx, ly] = pts.reduce(
        (a, p) => [Math.min(a[0], p[0]), Math.min(a[1], p[1])],
        [Infinity, Infinity]
      )
      const label = `${z.zone_id} ${z.name || ''}`
      g.font = 'bold 12px Arial'
      g.textBaseline = 'top'
      const tw = g.measureText(label).width
      g.fillStyle = z.color
      g.fillRect(lx, Math.max(0, ly - 18), tw + 10, 18)
      g.fillStyle = '#ffffff'
      g.fillText(label, lx + 5, Math.max(2, ly - 14))
    })
  }, [imageRef, zones])

  useEffect(() => {
    const img = imageRef.current
    if (!img) return
    img.addEventListener('load', draw)
    const onResize = () => window.requestAnimationFrame(draw)
    window.addEventListener('resize', onResize)
    const resizeObserver = typeof ResizeObserver !== 'undefined'
      ? new ResizeObserver(onResize)
      : null
    resizeObserver?.observe(img)
    draw()
    return () => {
      img.removeEventListener('load', draw)
      window.removeEventListener('resize', onResize)
      resizeObserver?.disconnect()
    }
  }, [draw])

  return <canvas ref={canvasRef} className="live-zone-overlay-canvas" />
}
