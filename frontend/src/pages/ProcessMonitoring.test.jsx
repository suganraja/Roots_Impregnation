import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../api.jsx', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    useLive: () => ({ connected: true }),
    useAuth: () => ({ user: { username: 'admin', role: 'ADMIN' } }),
    usePoll: (fetcher, intervalMs, deps, cacheKey) => {
      if (cacheKey === 'process:global-status') {
        return [
          {
            active_batches_count: 1,
            active_baskets_count: 2,
            completed_baskets_count: 3,
            baskets_on_hold_count: 1,
            occupancy: [
              { zone_id: 'Z1', occupancy: 2, capacity: 2, capacity_configured: true, basket_ids: ['BASKET-001', 'BASKET-002'] },
              { zone_id: 'Z2', occupancy: 0, capacity: 1, capacity_configured: true, basket_ids: [] },
              { zone_id: 'Z3', occupancy: 0, capacity: 1, capacity_configured: true, basket_ids: [] },
              { zone_id: 'Z4', occupancy: 0, capacity: 1, capacity_configured: true, basket_ids: [] },
              { zone_id: 'Z5', occupancy: 0, capacity: 1, capacity_configured: true, basket_ids: [] },
              { zone_id: 'Z6', occupancy: 0, capacity: 1, capacity_configured: true, basket_ids: [] },
              { zone_id: 'Z7', occupancy: 0, capacity: 1, capacity_configured: true, basket_ids: [] },
            ],
          },
          null,
          vi.fn(),
        ]
      }
      if (cacheKey === 'process:global-baskets') {
        return [
          [
            {
              batch_id: 'BATCH-001',
              basket_id: 'BASKET-001',
              current_zone: 'Z1',
              status: 'ACTIVE',
              tracking_status: 'TRACKING',
              review_required: false,
            },
          ],
          null,
          vi.fn(),
        ]
      }
      if (cacheKey === 'process:alerts') {
        return [
          {
            items: [
              { id: 1, alert_type: 'IDENTITY_UNRESOLVED', basket_id: 'BASKET-002', zone_id: 'Z1', severity: 'warning', status: 'ACTIVE' },
              { id: 2, alert_type: 'TARGET_ZONE_FULL', basket_id: 'BASKET-003', zone_id: 'Z1', severity: 'error', status: 'ACTIVE' },
            ],
            summary: { critical: 1, warning: 1, active: 2, total_visible: 2 },
          },
          null,
          vi.fn(),
        ]
      }
      if (cacheKey === 'process:water-status-summary') {
        return [{ items: [{ zone_id: 'Z1', status: 'OK', replacement_duration_s: 3600 }] }, null, vi.fn()]
      }
      if (String(cacheKey).startsWith('process:duration:')) {
        return [{ total: 12, items: [{ basket_id: 'BASKET-001', zone_id: 'Z1' }] }, null, vi.fn()]
      }
      return [null, null, vi.fn()]
    },
  }
})

import ProcessMonitoring from './ProcessMonitoring.jsx'

describe('Polished Process Monitoring UI', () => {
  it('renders 4 essential sections, accurate alert counts, water status, and 3 collapsed secondary sections', () => {
    const html = renderToStaticMarkup(
      createElement(MemoryRouter, { initialEntries: ['/process'] }, createElement(ProcessMonitoring)),
    )

    for (const heading of [
      'Process Monitoring',
      'Production Overview',
      'Seven Tank Live Status',
      'Active Basket Monitoring',
      'Process Alerts',
      'Water Monitoring',
      'Process History',
      'Configured Process Sequence',
    ]) {
      expect(html).toContain(heading)
    }

    // Header status indicators
    expect(html).toContain('System Online')
    expect(html).toContain('Live WebSocket')
    expect(html).toContain('Refresh')

    // 4 KPIs
    for (const kpi of ['Active Batches', 'Active Baskets', 'Completed Baskets', 'Baskets on Hold']) {
      expect(html).toContain(kpi)
    }

    // Compact 7-tank cards (basket IDs hidden until expanded)
    expect(html).toContain('2/2')
    expect(html).toContain('100%')
    expect(html).toContain('View All')

    // Consistent alert summary counts
    expect(html).toMatch(/Critical:\s*(?:<!--\s*-->)?1/)
    expect(html).toMatch(/Warning:\s*(?:<!--\s*-->)?1/)
    expect(html).toMatch(/Active:\s*(?:<!--\s*-->)?2/)

    // Compact 6-column Active Basket Monitoring
    for (const col of ['Basket ID', 'Batch ID', 'Current Tank', 'Duration', 'Status', 'Details']) {
      expect(html).toContain(`>${col}</th>`)
    }

    // Collapsed secondary summaries
    expect(html).toContain('Monitored Tanks:')
    expect(html).toContain('Verified Normal')
    expect(html).toContain('Total Recorded Visits:')
    expect(html).toContain('View History')
    expect(html).toContain('Z1 → Z2 → Z3 → Z4 → Z5 → Z6 → Z7')
    expect(html).toContain('aria-expanded="false"')
  })
})
