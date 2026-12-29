import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../api.jsx', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    usePoll: (fetcher, intervalMs, deps, cacheKey) => {
      if (String(cacheKey).startsWith('evidence-page:list:')) {
        return [
          {
            summary: {
              total_images: 3,
              filtered_captures: 2,
              baskets_with_evidence: 1,
              missing_failed: 1,
            },
            items: [
              {
                id: 1,
                evidence_id: 1,
                basket_id: 'BASKET-20261228-0003',
                batch_id: 'BATCH-20261228-002',
                zone_id: 'Z1',
                zone_name: 'VIP Tank',
                camera_id: 'CAM-01',
                event_type: 'ZONE_ENTER',
                captured_at: '28-12-2026 15:59:30',
                capture_status: 'SAVED',
                verification_status: 'SAVED SUCCESSFULLY',
                width: 2560,
                height: 1440,
                image_url: '/api/global-live/evidence/image/1',
              },
              {
                id: 2,
                evidence_id: 2,
                basket_id: 'BASKET-20261228-0003',
                batch_id: 'BATCH-20261228-002',
                zone_id: 'Z1',
                zone_name: 'VIP Tank',
                camera_id: 'CAM-01',
                event_type: 'ZONE_EXIT',
                captured_at: '28-12-2026 16:29:30',
                capture_status: 'SAVED',
                verification_status: 'SAVED SUCCESSFULLY',
                width: 2560,
                height: 1440,
                image_url: '/api/global-live/evidence/image/2',
              },
            ],
            total: 2,
            page: 1,
            page_size: 20,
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

import BasketImageCapture from './BasketImageCapture.jsx'
import EvidenceCompareModal from '../components/EvidenceCompareModal.jsx'
import BasketEvidenceGalleryModal from '../components/BasketEvidenceGalleryModal.jsx'

describe('RCPL Industrial Evidence Management System', () => {
  it('renders BasketImageCapture gallery, real summary counts, filters, bulk checkboxes, and export links', () => {
    const html = renderToStaticMarkup(
      createElement(MemoryRouter, { initialEntries: ['/basket-evidence'] }, createElement(BasketImageCapture)),
    )

    expect(html).toContain('Basket Image Capture')
    expect(html).toContain('Total Images')
    expect(html).toContain('Filtered Captures')
    expect(html).toContain('Baskets With Evidence')
    expect(html).toContain('Missing / Failed')
    expect(html).toContain('Export Excel')
    expect(html).toContain('Export CSV')
    expect(html).toContain('/api/global-live/evidence/export.xlsx')
    expect(html).toContain('/api/global-live/evidence/export.csv')
    expect(html).toContain('BASKET-20261228-0003')
    expect(html).toContain('BATCH-20261228-002')
    expect(html).toContain('2560 × 1440')
    expect(html).toContain('SAVED SUCCESSFULLY')
    expect(html).toContain('Full View')
    expect(html).toContain('Compare')
    expect(html).toContain('Select evidence 1')
  })

  it('renders EvidenceCompareModal and BasketEvidenceGalleryModal loading states safely', () => {
    const cmpHtml = renderToStaticMarkup(
      createElement(EvidenceCompareModal, { basketId: 'BASKET-20261228-0003', onClose: vi.fn() }),
    )
    expect(cmpHtml).toContain('ENTRY / EXIT COMPARE')
    expect(cmpHtml).toContain('BASKET-20261228-0003')
    expect(cmpHtml).toContain('Sync Zoom')

    const galHtml = renderToStaticMarkup(
      createElement(BasketEvidenceGalleryModal, { basketId: 'BASKET-20261228-0003', onClose: vi.fn() }),
    )
    expect(galHtml).toContain('Basket Evidence Gallery &amp; Timeline')
    expect(galHtml).toContain('BASKET-20261228-0003')
  })
})
