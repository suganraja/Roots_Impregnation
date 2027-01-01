import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'

export const DEFAULT_REQUEST_TIMEOUT_MS = 30000
export const LOGIN_REQUEST_TIMEOUT_MS = 30000
export const CAMERA_REQUEST_TIMEOUT_MS = 60000
const pollSnapshotCache = new Map()

export const isUnauthorizedSessionError = error => error?.status === 401

export async function api(path, opts = {}) {
  const { timeoutMs = DEFAULT_REQUEST_TIMEOUT_MS, signal: callerSignal, ...init } = opts
  if (init.json !== undefined) {
    init.method = init.method || 'POST'
    init.headers = { 'Content-Type': 'application/json', ...(init.headers || {}) }
    init.body = JSON.stringify(init.json)
    delete init.json
  }

  const controller = new AbortController()
  let timedOut = false
  const abortFromCaller = () => controller.abort(callerSignal?.reason)
  if (callerSignal?.aborted) {
    abortFromCaller()
  } else {
    callerSignal?.addEventListener('abort', abortFromCaller, { once: true })
  }
  const timer = timeoutMs > 0
    ? setTimeout(() => {
      timedOut = true
      controller.abort()
    }, timeoutMs)
    : null

  try {
    const r = await fetch(path, { ...init, signal: controller.signal })
    if (!r.ok) {
      let msg = r.statusText
      try {
        const j = await r.json()
        msg = typeof j.detail === 'string' ? j.detail : j.detail?.message || JSON.stringify(j.detail || j)
      } catch { /* ignore */ }
      const e = new Error(msg)
      e.status = r.status
      throw e
    }
    const ct = r.headers.get('content-type') || ''
    return ct.includes('json') ? await r.json() : r
  } catch (error) {
    if (timedOut) {
      const timeoutError = new Error(`The server did not respond within ${Math.ceil(timeoutMs / 1000)} seconds`)
      timeoutError.name = 'TimeoutError'
      timeoutError.code = 'REQUEST_TIMEOUT'
      timeoutError.status = 0
      throw timeoutError
    }
    if (error instanceof TypeError) {
      error.status = 0
      error.name = 'NetworkError'
    }
    throw error
  } finally {
    if (timer !== null) clearTimeout(timer)
    callerSignal?.removeEventListener('abort', abortFromCaller)
  }
}

const AuthCtx = createContext({
  user: null,
  loading: true,
  authError: null,
  retrySession: () => {},
  login: async () => {},
  logout: async () => {},
})

export const useAuth = () => useContext(AuthCtx)

export function createPollRunner(fn, onData, onError) {
  let pending = false
  let controller = null

  const run = async () => {
    if (pending) return
    pending = true
    const requestController = new AbortController()
    controller = requestController
    try {
      const data = await fn(requestController.signal)
      onData(data)
    } catch (error) {
      if (error?.name !== 'AbortError') onError(error)
    } finally {
      if (controller === requestController) controller = null
      pending = false
    }
  }

  return {
    run,
    cancel: () => controller?.abort(),
  }
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)
  const [authError, setAuthError] = useState(null)
  const [sessionCheck, setSessionCheck] = useState(0)
  const loginPromise = useRef(null)
  const logoutPromise = useRef(null)

  useEffect(() => {
    let active = true
    setLoading(true)
    setAuthError(null)

    api('/api/auth/me')
      .then((data) => {
        if (active) {
          setUser(data.user || null)
          setAuthError(null)
        }
      })
      .catch((error) => {
        if (!active) return
        if (isUnauthorizedSessionError(error)) {
          setUser(null)
          setAuthError(null)
        } else {
          setAuthError(error?.message || 'The login session could not be verified')
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => { active = false }
  }, [sessionCheck])

  // Sync logout across browser tabs
  useEffect(() => {
    const onStorage = (event) => {
      if (event.key === 'rcpl.auth.logout') {
        pollSnapshotCache.clear()
        setUser(null)
        setAuthError(null)
      }
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  const retrySession = useCallback(() => {
    setSessionCheck(value => value + 1)
  }, [])

  const login = async (username, password) => {
    if (loginPromise.current) return loginPromise.current
    const request = (async () => {
      const data = await api('/api/auth/login', {
        json: { username, password },
        timeoutMs: LOGIN_REQUEST_TIMEOUT_MS,
      })
      pollSnapshotCache.clear()
      setUser(data.user || null)
      setAuthError(null)
      return data.user
    })()
    loginPromise.current = request
    try {
      return await request
    } finally {
      loginPromise.current = null
    }
  }

  const logout = useCallback(async () => {
    if (logoutPromise.current) return logoutPromise.current
    const request = (async () => {
      try {
        await api('/api/auth/logout', { method: 'POST', credentials: 'same-origin' })
      } catch {
        // Always clear client session even if the server is temporarily unreachable or the token already expired.
      } finally {
        pollSnapshotCache.clear()
        setUser(null)
        setAuthError(null)
        try {
          window.localStorage?.setItem('rcpl.auth.logout', String(Date.now()))
        } catch { /* ignore storage errors */ }
        try {
          if (typeof window !== 'undefined' && window.location.pathname !== '/') {
            window.history.replaceState(null, '', '/')
          }
        } catch { /* ignore history errors */ }
      }
    })()
    logoutPromise.current = request
    try {
      return await request
    } finally {
      logoutPromise.current = null
    }
  }, [])

  return (
    <AuthCtx.Provider value={{ user, loading, authError, retrySession, login, logout }}>
      {children}
    </AuthCtx.Provider>
  )
}
export function fmtDur(sec) {
  if (sec === null || sec === undefined || Number.isNaN(sec)) return '—'
  const s = Math.max(0, Math.round(sec))
  const h = String(Math.floor(s / 3600)).padStart(2, '0')
  const m = String(Math.floor((s % 3600) / 60)).padStart(2, '0')
  return `${h}:${m}:${String(s % 60).padStart(2, '0')}`
}

export const ZONE_NAMES = {
  Z1: 'VIP Tank', Z2: 'Drain Tank 1', Z3: 'Drain Tank 2',
  Z4: 'Cold Water 1', Z5: 'Hot Water 1', Z6: 'Cold Water 2', Z7: 'Hot Water 2',
}
export const ZONE_COLORS = {
  Z1: '#EF4444', Z2: '#F97316', Z3: '#EAB308', Z4: '#22C55E',
  Z5: '#3B82F6', Z6: '#A855F7', Z7: '#EC4899',
}

/* Camera -> assigned zones (mirrors the backend ownership map; the API is the source of truth). */
export const CAMERA_ZONES = {
  'CAM-01': ['Z1', 'Z2'],
  'CAM-02': ['Z3'],
  'CAM-03': ['Z4'],
  'CAM-04': ['Z5'],
  'CAM-05': ['Z6', 'Z7'],
}

/* ---------- live updates over WebSocket (auto-reconnect) ---------- */
const LiveCtx = createContext({ connected: false, sessions: {}, subscribe: () => () => {} })
export const useLive = () => useContext(LiveCtx)

export function LiveProvider({ children }) {
  const { user, loading } = useAuth()
  const [connected, setConnected] = useState(false)
  const [sessions, setSessions] = useState({})
  const ref = useRef(null)
  const handlers = useRef(new Map())

  useEffect(() => {
    let closed = false
    let timer
    let ping

    if (loading || !user) {
      setConnected(false)
      setSessions({})
      ref.current?.close()
      ref.current = null
      return () => {}
    }

    const connect = () => {
      if (closed) return

      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      const ws = new WebSocket(`${proto}://${location.host}/ws`)
      ref.current = ws

      ws.onopen = () => {
        if (closed) {
          ws.close()
          return
        }
        setConnected(true)
        ws.send('hello')
      }

      ws.onmessage = (ev) => {
        try {
          const m = JSON.parse(ev.data)
          if (m.type === 'session') {
            setSessions((p) => ({ ...p, [m.session.id]: m.session }))
          }
          const set = handlers.current.get(m.type)
          if (set) {
            for (const handler of set) handler(m)
          }
        } catch { /* ignore */ }
      }

      ws.onclose = () => {
        if (ref.current === ws) ref.current = null
        setConnected(false)
        if (!closed) timer = setTimeout(connect, 2000)
      }

      ws.onerror = () => ws.close()
    }

    connect()
    ping = setInterval(() => {
      if (ref.current?.readyState === 1) ref.current.send('ping')
    }, 20000)

    return () => {
      closed = true
      clearTimeout(timer)
      clearInterval(ping)
      const ws = ref.current
      ref.current = null
      ws?.close()
    }
  }, [user, loading])

  const subscribe = useCallback((type, handler) => {
    let set = handlers.current.get(type)
    if (!set) {
      set = new Set()
      handlers.current.set(type, set)
    }
    set.add(handler)
    return () => { set.delete(handler) }
  }, [])

  return (
    <LiveCtx.Provider value={{ connected, sessions, subscribe }}>
      {children}
    </LiveCtx.Provider>
  )
}

export function usePoll(fn, ms, deps = [], cacheKey = null) {
  const { user } = useAuth()
  const userCacheId = user?.id ?? user?.username
  const scopedCacheKey = cacheKey && userCacheId != null
    ? `${userCacheId}:${user.role}:${cacheKey}`
    : null
  const [snapshot, setSnapshot] = useState(() => ({
    key: scopedCacheKey,
    data: scopedCacheKey && pollSnapshotCache.has(scopedCacheKey)
      ? pollSnapshotCache.get(scopedCacheKey)
      : null,
  }))
  const [error, setError] = useState(null)
  const pollerRef = useRef(null)
  const data = snapshot.key === scopedCacheKey
    ? snapshot.data
    : scopedCacheKey && pollSnapshotCache.has(scopedCacheKey)
      ? pollSnapshotCache.get(scopedCacheKey)
      : null
  const refresh = useCallback(() => pollerRef.current?.run(), [])

  useEffect(() => {
    let alive = true
    setError(null)
    const poller = createPollRunner(
      signal => fn(signal),
      value => {
        if (!alive) return
        if (scopedCacheKey) pollSnapshotCache.set(scopedCacheKey, value)
        setSnapshot({ key: scopedCacheKey, data: value })
        setError(null)
      },
      requestError => {
        if (alive) setError(requestError.message)
      },
    )
    pollerRef.current = poller
    poller.run()
    const timer = setInterval(poller.run, ms)
    return () => {
      alive = false
      clearInterval(timer)
      poller.cancel()
      if (pollerRef.current === poller) pollerRef.current = null
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, scopedCacheKey])
  return [data, error, refresh]
}
