import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../api.jsx', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    useLive: () => ({ connected: true, subscribe: () => () => {} }),
    usePoll: (fetcher, intervalMs, deps, cacheKey) => {
      if (String(cacheKey).startsWith('notifications:list:')) {
        return [
          {
            total: 2,
            unread_count: 1,
            items: [
              {
                id: 101,
                severity: 'WARNING',
                category: 'REVIEW',
                title: 'Process alert: Basket review',
                message: 'BASKET-01 requires review',
                link: '/live',
                created_at: '2026-12-29T09:00:00+05:30',
                read: false,
              },
              {
                id: 102,
                severity: 'CRITICAL',
                category: 'SYSTEM',
                title: 'Database restored from backup.db',
                message: 'By superadmin',
                link: '/backup',
                created_at: '2026-12-29T08:30:00+05:30',
                read: true,
              },
            ],
          },
          null,
          vi.fn(),
        ]
      }
      return [null, null, vi.fn()]
    },
  }
})

import Notifications from './Notifications.jsx'

describe('Notification Center (Anomalies Excluded)', () => {
  it('renders non-anomaly notifications and excludes anomaly wording/categories', () => {
    const html = renderToStaticMarkup(
      createElement(MemoryRouter, { initialEntries: ['/notifications'] }, createElement(Notifications)),
    )

    expect(html).toContain('Notification Center')
    expect(html).toContain('Acknowledge all for this user')
    expect(html).toContain('Process alert: Basket review')
    expect(html).toContain('Database restored from backup.db')
    expect(html).not.toContain('real anomalies')
    expect(html).not.toContain('AMBIGUOUS_IDENTITY')
    expect(html).not.toContain('<option>ANOMALY</option>')
  })
})
