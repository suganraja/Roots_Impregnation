import { forwardRef, useCallback, useEffect, useRef } from 'react'

// 1x1 empty image: idha set panna pazhaya image load cut aagum
const BLANK = 'data:image/gif;base64,R0lGODlhAQABAAAAACw='

// Global Live stream URL-a mattum kandupidikka
const LIVE_STREAM = /^(\/api\/global-live\/cameras\/[^/?]+)\/stream/

// ---------- Live video: stream-ku badhila frame frame-a load pannum <img> ----------
const StreamImg = forwardRef(function StreamImg({ src, ...props }, forwardedRef) {
  const innerRef = useRef(null)          // <img> element-a pudichi vekka

  const setRefs = useCallback((node) => {
    innerRef.current = node
    if (typeof forwardedRef === 'function') forwardedRef(node)
    else if (forwardedRef) forwardedRef.current = node
  }, [forwardedRef])

  useEffect(() => {
    const img = innerRef.current
    if (!img) return
    const match = src?.match(LIVE_STREAM)

    // Matha streams: pazhaya maadhiriye
    if (!match) {
      if (img.getAttribute('src') !== src) img.src = src
      return () => { img.src = BLANK }
    }

    let timer
    // Pudhu frame kekkum; ?t= potta browser cache use pannaadhu
    const loadFrame = () => { img.src = `${match[1]}/frame?t=${Date.now()}` }
    // Oru frame vandha apram dhaan adutha request
    const next = () => { clearTimeout(timer); timer = setTimeout(loadFrame, 500) }

    img.addEventListener('load', next)
    img.addEventListener('error', next)
    loadFrame()

    return () => {                       // page vittu pogum bodhu niruthum
      clearTimeout(timer)
      img.removeEventListener('load', next)
      img.removeEventListener('error', next)
      img.src = BLANK
    }
  }, [src])

  // Live stream-na src-a React set pannaadhu (mela irukkura code set pannum)
  return <img ref={setRefs} src={LIVE_STREAM.test(src ?? '') ? undefined : src} {...props} />
})

export default StreamImg
