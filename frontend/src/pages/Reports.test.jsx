import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import Reports from './Reports.jsx'

describe('Reports & Analytics page', () => {
  it('renders report category tabs, filters, export links including Download Excel, and empty-safe state', () => {
    const html = renderToStaticMarkup(
      createElement(MemoryRouter, { initialEntries: ['/reports'] }, createElement(Reports)),
    )

    expect(html).toContain('Reports &amp; Analytics')
    expect(html).toContain('Download Excel')
    expect(html).toContain('/api/master-dashboard/tank-duration-monitoring/export')
    expect(html).toContain('/api/reports/export.csv')
    expect(html).toContain('/api/reports/export.pdf')
    for (const tab of [
      'Production Summary',
      'Batch-wise Report',
      'Tank Duration &amp; Movement',
      'Delayed Baskets',
      'Zone &amp; Shift Analytics',
    ]) {
      expect(html).toContain(tab)
    }
    expect(html).toContain('Report filters')
  })
})
