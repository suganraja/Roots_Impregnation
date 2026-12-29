import { forwardRef, useCallback, useEffect, useRef } from 'react'

// 1x1 transparent GIF: immediately closes active MJPEG HTTP stream on unmount
const BLANK = 'data:image/gif;base64,R0lGODlhAQABAAAAACw='

// Matches Global Live MJPEG stream URLs
const LIVE_STREAM = /^(\/api\/global-live\/cameras\/[^/?]+)\/stream/

// ---------- Live CCTV video: true continuous MJPEG playback with safe auto-reconnect ----------
const StreamImg = forwardRef(function StreamImg({ src, ...props }, forwardedRef) {
  const innerRef = useRef(null)

  const setRefs = useCallback((node) => {
    innerRef.current = node
    if (typeof forwardedRef === 'function') forwardedRef(node)
    else if (forwardedRef) forwardedRef.current = node
  }, [forwardedRef])

  useEffect(() => {
    const img = innerRef.current
    if (!img) return undefined

    if (!src) {
      img.src = BLANK
      return undefined
    }

    const isLiveStream = LIVE_STREAM.test(src)
    if (!isLiveStream) {
      if (img.getAttribute('src') !== src) img.src = src
      return () => { img.src = BLANK }
    }

    let timer = null
    let cancelled = false
    let retryDelay = 1000

    const connect = () => {
      if (cancelled) return
      const sep = src.includes('?') ? '&' : '?'
      img.src = `${src}${sep}_s=${Date.now()}`
    }

    const handleLoad = () => {
      retryDelay = 1000
    }

    const handleError = () => {
      if (cancelled) return
      clearTimeout(timer)
      timer = setTimeout(connect, retryDelay)
      retryDelay = Math.min(retryDelay * 2, 8000)
    }

    img.addEventListener('load', handleLoad)
    img.addEventListener('error', handleError)
    connect()

    return () => {
      cancelled = true
      clearTimeout(timer)
      img.removeEventListener('load', handleLoad)
      img.removeEventListener('error', handleError)
      img.src = BLANK
    }
  }, [src])

  return <img ref={setRefs} src={LIVE_STREAM.test(src ?? '') ? undefined : src} {...props} />
})

export default StreamImg
