import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../api.jsx', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    usePoll: (fetcher, intervalMs, deps, cacheKey) => {
      if (String(cacheKey).startsWith('batches:consolidated:')) {
        return [
          {
            summary: {
              total_batches: 2,
              unique_baskets: 3,
              zones_recorded: 4,
              filtered_visits: 3,
            },
            items: [
              {
                id: 101,
                visit_no: 1,
                batch_id: 'BATCH-20261228-001',
                basket_id: 'BASKET-001',
                zone_id: 'Z1',
                tank_name: 'VIP Tank',
                entry_at: '28-12-2026 10:00:00',
                exit_at: '28-12-2026 10:30:00',
                actual_s: 1800,
                limit_s: 1800,
                diff_s: 0,
                diff_kind: 'on_time',
                status: 'COMPLETED_ON_TIME',
                is_active: false,
              },
              {
                id: 102,
                visit_no: 1,
                batch_id: '—',
                basket_id: 'BASKET-002',
                zone_id: 'Z2',
                tank_name: 'Drain Tank 1',
                entry_at: '28-12-2026 10:35:00',
                exit_at: null,
                actual_s: 420,
                limit_s: null,
                diff_s: null,
                diff_kind: null,
                status: 'NOT_CONFIGURED',
                is_active: true,
              },
            ],
            total: 2,
            page: 1,
            page_size: 15,
            pages: 1,
          },
          null,
          vi.fn(),
        ]
      }
      return [null, null, vi.fn()]
    },
  }
})

import Batches, { BasketDetailsModal } from './Batches.jsx'
import EvidenceLightbox from '../components/EvidenceLightbox.jsx'

describe('Simplified Production Batches report', () => {
  it('renders only the 4 summary cards, filters, consolidated 9-column table, Excel export, and pagination', () => {
    const html = renderToStaticMarkup(
      createElement(MemoryRouter, { initialEntries: ['/batches'] }, createElement(Batches)),
    )

    expect(html).toContain('Production Batches')
    expect(html).toContain('Download Excel')
    expect(html).toContain('/api/master-dashboard/tank-duration-monitoring/export')

    // 4 summary cards only
    for (const label of ['Total Batches', 'Unique Baskets', 'Total Tank Visits', 'Tank Zones Recorded']) {
      expect(html).toContain(label)
    }

    // Removed sections
    expect(html).not.toContain('Two-basket batch tracking')
    expect(html).not.toContain('Live updates · 2 sec')

    // Consolidated 9 columns
    for (const col of [
      'Batch ID',
      'Basket ID',
      'Tank / Zone',
      'Entry Date &amp; Time',
      'Exit Date &amp; Time',
      'Actual Duration',
      'Configured Time Limit',
      'Time Difference',
      'Status',
    ]) {
      expect(html).toContain(`<th>${col}</th>`)
    }

    // Data rules: Unassigned, In Tank, Not Configured, real statuses, and interactive Basket/Batch buttons
    expect(html).toContain('BATCH-20261228-001')
    expect(html).toContain('title="View basket visit history">BASKET-001</button>')
    expect(html).toContain('title="View basket visit history">BASKET-002</button>')
    expect(html).toContain('Unassigned')
    expect(html).toContain('In Tank')
    expect(html).toContain('Not Configured')
    expect(html).toContain('COMPLETED_ON_TIME')
    expect(html).toContain('NOT_CONFIGURED')
    expect(html).toContain('Showing 2 of 2 confirmed visits')
  })

  it('renders BasketDetailsModal loading state for selected Basket ID', () => {
    const html = renderToStaticMarkup(
      createElement(BasketDetailsModal, { id: 'BASKET-001', onClose: vi.fn() }),
    )
    expect(html).toContain('Basket Details')
    expect(html).toContain('BASKET-001')
    expect(html).toContain('Loading basket details...')
  })

  it('renders EvidenceLightbox with full metadata, zoom/nav controls, and missing image/metadata fallbacks', () => {
    const items = [
      {
        id: 42,
        evidence_id: 42,
        event_type: 'ZONE_ENTER',
        basket_id: 'BASKET-001',
        batch_id: 'BATCH-20261228-001',
        zone_id: 'Z1',
        zone_name: 'VIP Tank',
        camera_id: 'CAM-01',
        captured_at: '29-12-2026 09:15:00',
        file_name: 'entry_z1.jpg',
        image_format: 'JPEG',
        visit_number: 2,
        width: 2560,
        height: 1440,
        capture_status: 'SAVED',
        image_url: '/api/global-live/evidence/image/42',
      },
      {
        id: 43,
        event_type: 'ZONE_EXIT',
        capture_status: 'MISSING_FRAME',
        image_url: null,
      },
    ]

    const html0 = renderToStaticMarkup(
      createElement(EvidenceLightbox, { items, initialIndex: 0, basketId: 'BASKET-001', onClose: vi.fn() }),
    )
    expect(html0).toContain('/api/global-live/evidence/image/42')
    expect(html0).toContain('ENTRY')
    expect(html0).toContain('ZONE_ENTER')
    expect(html0).toContain('BASKET-001')
    expect(html0).toContain('BATCH-20261228-001')
    expect(html0).toContain('Z1 – VIP Tank')
    expect(html0).toContain('CAM-01')
    expect(html0).toContain('v2')
    expect(html0).toContain('29-12-2026')
    expect(html0).toContain('09:15:00')
    expect(html0).toContain('SAVED')
    expect(html0).toContain('entry_z1.jpg')
    expect(html0).toContain('2560 × 1440')
    expect(html0).toContain('aria-label="Zoom in"')
    expect(html0).toContain('aria-label="Zoom out"')
    expect(html0).toContain('aria-label="Fit to screen"')
    expect(html0).toContain('aria-label="Previous image"')
    expect(html0).toContain('aria-label="Next image"')
    expect(html0).toContain('aria-label="Close image preview"')

    const html1 = renderToStaticMarkup(
      createElement(EvidenceLightbox, { items, initialIndex: 1, basketId: 'BASKET-001', onClose: vi.fn() }),
    )
    expect(html1).toContain('EXIT')
    expect(html1).toContain('Evidence image unavailable (MISSING_FRAME)')
    expect(html1).toContain('Not Available')
  })
})
