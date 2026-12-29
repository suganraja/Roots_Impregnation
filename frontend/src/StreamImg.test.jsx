import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

describe('StreamImg continuous MJPEG implementation', () => {
  it('uses direct MJPEG /stream playback without /frame polling or 500ms delay', () => {
    const src = readFileSync(resolve(process.cwd(), 'src/StreamImg.jsx'), 'utf8')
    expect(src).toContain('LIVE_STREAM')
    expect(src).toContain('img.src = BLANK')
    expect(src).toContain('retryDelay')
    expect(src).not.toContain('/frame?t=')
    expect(src).not.toContain('setTimeout(loadFrame, 500)')
  })
})
