import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../api.jsx', () => ({
  api: vi.fn(async () => ({ settings: [] })),
}))

import SystemSettings from './SystemSettings.jsx'

describe('Centralized SystemSettings page', () => {
  it('renders search input and centralized heading without crashing', () => {
    const html = renderToStaticMarkup(
      createElement(MemoryRouter, null, createElement(SystemSettings)),
    )
    expect(html).toContain('System Settings')
    expect(html).toContain('Search settings categories or options...')
    expect(html).toContain('Showing 13 of 13 categories')
  })
})
