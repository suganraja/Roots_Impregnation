import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, fmtDur } from '../src/api.jsx'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('api helper', () => {
  it('sends JSON requests and returns JSON responses', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({ authenticated: true }),
    })
    vi.stubGlobal('fetch', fetchMock)

    await expect(api('/api/auth/login', { json: { username: 'operator' } }))
      .resolves.toEqual({ authenticated: true })

    expect(fetchMock).toHaveBeenCalledWith('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: 'operator' }),
    })
  })

  it('preserves the server error message and status', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false,
      status: 401,
      statusText: 'Unauthorized',
      json: async () => ({ detail: 'Invalid username or password' }),
    }))

    await expect(api('/api/auth/login')).rejects.toMatchObject({
      message: 'Invalid username or password',
      status: 401,
    })
  })
})

describe('fmtDur', () => {
  it('formats seconds as a zero-padded duration', () => {
    expect(fmtDur(3661)).toBe('01:01:01')
    expect(fmtDur(-1)).toBe('00:00:00')
    expect(fmtDur(null)).toBe('—')
  })
})
