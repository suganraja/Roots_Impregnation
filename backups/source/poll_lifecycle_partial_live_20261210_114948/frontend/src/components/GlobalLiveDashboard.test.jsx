import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import GlobalLiveDashboard from './GlobalLiveDashboard.jsx'
import { LiveMonitoringStateProvider } from '../liveMonitoringState.jsx'

describe('Global LIVE dashboard structure', () => {
  it('renders five live camera feeds and the report table', () => {
    const markup = renderToStaticMarkup(createElement(
      LiveMonitoringStateProvider,
      null,
      createElement(GlobalLiveDashboard),
    ))

    for (const cameraId of ['CAM-01', 'CAM-02', 'CAM-03', 'CAM-04', 'CAM-05']) {
      expect(markup).toContain(`alt="${cameraId} live feed"`)
      expect(markup).toContain(`/api/global-live/cameras/${cameraId}/stream`)
    }

    expect(markup).toContain('Global LIVE report')
    expect(markup).toContain('Batch ID</th>')
    expect(markup).toContain('Required Process Complete</th>')
    expect(markup).toContain('Status</th>')
  })
})
