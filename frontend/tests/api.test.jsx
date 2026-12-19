import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, createPollRunner, fmtDur, isUnauthorizedSessionError } from '../src/api.jsx'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('api helper', () => {
  it('only treats unauthorized session responses as expired sessions', () => {
    expect(isUnauthorizedSessionError({ status: 401 })).toBe(true)
    expect(isUnauthorizedSessionError({ status: 403 })).toBe(false)
    expect(isUnauthorizedSessionError({ status: 500 })).toBe(false)
    expect(isUnauthorizedSessionError({ name: 'TimeoutError', status: 0 })).toBe(false)
  })

  it('does not overlap poll requests and resumes after completion', async () => {
    let resolveRequest
    const request = vi.fn()
      .mockImplementationOnce(() => new Promise((resolve) => { resolveRequest = resolve }))
      .mockResolvedValue('loaded')
    const onData = vi.fn()
    const onError = vi.fn()
    const poll = createPollRunner(request, onData, onError)

    const first = poll.run()
    await poll.run()
    expect(request).toHaveBeenCalledTimes(1)

    resolveRequest('loaded')
    await first
    expect(onData).toHaveBeenCalledWith('loaded')
    await poll.run()
    expect(request).toHaveBeenCalledTimes(2)
  })

  it('aborts the active poll and ignores its cancellation error', async () => {
    const onData = vi.fn()
    const onError = vi.fn()
    const request = vi.fn(signal => new Promise((resolve, reject) => {
      signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
    }))
    const poll = createPollRunner(request, onData, onError)

    const pending = poll.run()
    poll.cancel()
    await pending

    expect(onData).not.toHaveBeenCalled()
    expect(onError).not.toHaveBeenCalled()
  })

  it('sends JSON requests and returns JSON responses', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({ authenticated: true }),
    })
    vi.stubGlobal('fetch', fetchMock)

    await expect(api('/api/auth/login', { json: { username: 'operator' } }))
      .resolves.toEqual({ authenticated: true })

    expect(fetchMock).toHaveBeenCalledWith('/api/auth/login', expect.objectContaining({
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: 'operator' }),
      signal: expect.any(AbortSignal),
    }))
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

  it('aborts a request that exceeds its timeout and reports a useful error', async () => {
    vi.stubGlobal('fetch', vi.fn((_, { signal }) => new Promise((resolve, reject) => {
      signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
    })))

    await expect(api('/api/slow', { timeoutMs: 5 }))
      .rejects.toMatchObject({
        name: 'TimeoutError',
        code: 'REQUEST_TIMEOUT',
        status: 0,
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
