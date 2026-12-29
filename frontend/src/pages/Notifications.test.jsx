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
            total: 4,
            unread_count: 3,
            critical_count: 1,
            warning_count: 2,
            items: [
              {
                id: 1,
                severity: 'CRITICAL',
                category: 'ANOMALY',
                source: 'Anomaly History',
                title: 'Anomaly: AMBIGUOUS_IDENTITY',
                message: 'Two baskets overlap (CAM-01)',
                link: '/notifications?category=ANOMALY',
                created_at: '2026-12-29T09:05:00+05:30',
                read: false,
              },
              {
                id: 2,
                severity: 'WARNING',
                category: 'PROCESS_ALERT',
                source: 'Global LIVE Process',
                title: 'Tank Capacity Full: Z1',
                message: 'Basket BASKET-01 | Zone Z1',
                link: '/live',
                created_at: '2026-12-29T09:02:00+05:30',
                read: false,
              },
              {
                id: 3,
                severity: 'WARNING',
                category: 'REVIEW',
                source: 'Identity Review',
                title: 'Identity Review Required: AMBIGUOUS_IDENTITY',
                message: 'Candidates: BASKET-01, BASKET-02',
                link: '/global-identity-reviews',
                created_at: '2026-12-29T09:00:00+05:30',
                read: false,
              },
              {
                id: 4,
                severity: 'INFO',
                category: 'SYSTEM',
                source: 'Database Backup',
                title: 'Backup created: backup.db',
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

describe('Unified Notification Center', () => {
  it('displays all 4 unified categories, KPIs, actions, and removes redundant preferences', () => {
    const html = renderToStaticMarkup(
      createElement(MemoryRouter, { initialEntries: ['/notifications'] }, createElement(Notifications)),
    )

    expect(html).toContain('Notification Center')
    expect(html).toContain('All important process alerts, anomalies, review items and system events in one place.')
    expect(html).toContain('Total notifications')
    expect(html).toContain('Unread notifications')
    expect(html).toContain('Critical notifications')
    expect(html).toContain('Warning notifications')
    expect(html).toContain('Anomaly: AMBIGUOUS_IDENTITY')
    expect(html).toContain('Tank Capacity Full: Z1')
    expect(html).toContain('Identity Review Required: AMBIGUOUS_IDENTITY')
    expect(html).toContain('Backup created: backup.db')
    expect(html).toContain('Acknowledge All')
    expect(html).toContain('Mark as Unread')
    expect(html).toContain('Open Related Record')
    // Redundant preferences removed
    expect(html).not.toContain('My preferences')
    expect(html).not.toContain('Show REVIEW')
    expect(html).not.toContain('Show SYSTEM')
    expect(html).not.toContain('Minimum severity')
  })
})
