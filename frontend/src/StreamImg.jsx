import { useEffect, useRef } from 'react'

// 1x1 empty image: idha set panna pazhaya stream connection cut aagum
const BLANK = 'data:image/gif;base64,R0lGODlhAQABAAAAACw='

// ---------- Page vittu pogum bodhu stream-a close pannum <img> ----------
export default function StreamImg({ src, ...props }) {
  const ref = useRef(null)          // <img> element-a pudichi vekka

  useEffect(() => {
    const img = ref.current         // cleanup-kku element-a save pannikkurom
    if (img.getAttribute('src') !== src) img.src = src   // stream start
    return () => { img.src = BLANK }                     // stream stop
  }, [src])

  return <img ref={ref} src={src} {...props} />
}