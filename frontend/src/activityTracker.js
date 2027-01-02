/**
 * Centralized, non-blocking, privacy-first frontend activity tracking utility.
 * Never records passwords, keystrokes, JWT tokens, cookies, mouse coordinates,
 * or sensitive form values. Deduplicates rapid React re-render / StrictMode events.
 */
import { useEffect, useRef } from 'react'

const RECENT_CACHE = new Map()
const DEDUPE_MS = 2000

export function trackActivity({
  actionType = 'BUTTON_CLICK',
  module = 'GENERAL',
  page = '',
  route = '',
  previousPage = '',
  description = '',
  result = 'SUCCESS',
  failureReason = '',
  relatedRecordId = '',
  metadata = {},
} = {}) {
  try {
    const key = `${actionType}|${route}|${page}|${description}`
    const now = Date.now()
    const prev = RECENT_CACHE.get(key)
    if (prev && now - prev < DEDUPE_MS) return
    RECENT_CACHE.set(key, now)
    if (RECENT_CACHE.size > 300) {
      const cutoff = now - 10000
      for (const [k, t] of RECENT_CACHE.entries()) {
        if (t < cutoff) RECENT_CACHE.delete(k)
      }
    }

    fetch('/api/activity/event', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        action_type: actionType,
        module,
        page,
        route,
        previous_page: previousPage,
        description,
        result,
        failure_reason: failureReason,
        related_record_id: String(relatedRecordId || ''),
        metadata,
      }),
    }).catch(() => { /* never block or break UI if tracking is temporarily unreachable */ })
  } catch {
    // swallow silently
  }
}

export function usePageActivityTracking(user, pathname, pageTitle = '') {
  const prevPathRef = useRef('')

  useEffect(() => {
    if (!user || !pathname) return
    if (prevPathRef.current === pathname) return
    const previousPage = prevPathRef.current
    prevPathRef.current = pathname
    trackActivity({
      actionType: 'PAGE_VIEW',
      module: pathname.split('/')[1]?.toUpperCase() || 'DASHBOARD',
      page: pageTitle || pathname,
      route: pathname,
      previousPage,
      description: `Opened ${pageTitle || pathname}`,
    })
  }, [user, pathname, pageTitle])
}
