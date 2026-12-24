import { forwardRef, useCallback, useEffect, useRef } from 'react'

// 1x1 empty image: idha set panna pazhaya stream connection cut aagum
const BLANK = 'data:image/gif;base64,R0lGODlhAQABAAAAACw='

// ---------- Page vittu pogum bodhu stream-a close pannum <img> ----------
const StreamImg = forwardRef(function StreamImg({ src, ...props }, forwardedRef) {
  const innerRef = useRef(null)          // <img> element-a pudichi vekka

  const setRefs = useCallback((node) => {
    innerRef.current = node
    if (typeof forwardedRef === 'function') {
      forwardedRef(node)
    } else if (forwardedRef) {
      forwardedRef.current = node
    }
  }, [forwardedRef])

  useEffect(() => {
    const img = innerRef.current         // cleanup-kku element-a save pannikkurom
    if (!img) return
    if (img.getAttribute('src') !== src) img.src = src   // stream start
    return () => { img.src = BLANK }                     // stream stop
  }, [src])

  return <img ref={setRefs} src={src} {...props} />
})

export default StreamImg