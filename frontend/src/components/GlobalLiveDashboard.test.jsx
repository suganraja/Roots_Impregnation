import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import GlobalLiveDashboard, { refreshGlobalLiveData } from './GlobalLiveDashboard.jsx'
import { LiveMonitoringStateProvider } from '../liveMonitoringState.jsx'
import { CAMERA_ZONES, ZONE_COLORS, ZONE_NAMES } from '../api.jsx'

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

  it('updates successful sections when another Global LIVE request fails', async () => {
    const request = async path => {
      if (path === '/api/global-live/runtime/reports') throw new Error('Request timed out')
      if (path === '/api/global-live/cameras') {
        return [{
          id: 'CAM-01',
          zones: [
            { zone_id: 'Z4', is_active: true, points: [[0, 0], [1, 0], [1, 1]] },
            { zone_id: 'Z5', is_active: false, points: [[0, 0], [1, 0], [1, 1]] },
          ],
        }]
      }
      return []
    }
    const updateState = vi.fn()

    const failures = await refreshGlobalLiveData(request, updateState)

    expect(failures).toEqual(['report: Request timed out'])
    expect(updateState).toHaveBeenCalledWith('cameras', [])
    expect(updateState).toHaveBeenCalledWith('zonesByCamera', {
      'CAM-01': [{ zone_id: 'Z4', is_active: true, points: [[0, 0], [1, 0], [1, 1]] }],
    })
    expect(updateState).not.toHaveBeenCalledWith('report', expect.anything())
  })

  it('preserves the exact seven-zone camera ownership and color mapping', () => {
    expect(CAMERA_ZONES).toEqual({
      'CAM-01': ['Z1', 'Z2'],
      'CAM-02': ['Z3'],
      'CAM-03': ['Z4'],
      'CAM-04': ['Z5'],
      'CAM-05': ['Z6', 'Z7'],
    })
    expect(ZONE_COLORS).toEqual({
      Z1: '#EF4444',
      Z2: '#F97316',
      Z3: '#EAB308',
      Z4: '#22C55E',
      Z5: '#3B82F6',
      Z6: '#A855F7',
      Z7: '#EC4899',
    })
    expect(Object.keys(ZONE_NAMES)).toEqual(['Z1', 'Z2', 'Z3', 'Z4', 'Z5', 'Z6', 'Z7'])
  })
})
