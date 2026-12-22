import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import GlobalLiveDashboard, {
  formatRecordsFetchError,
  hasAlternativeRouteConflict,
  refreshGlobalLiveData,
} from './GlobalLiveDashboard.jsx'
import GlobalLiveDashboardPage from '../pages/GlobalLiveDashboard.jsx'
import GlobalIdentityReviews from '../pages/GlobalIdentityReviews.jsx'
import ProcessMonitoring from '../pages/ProcessMonitoring.jsx'
import ZoneSetup from '../pages/ZoneSetup.jsx'
import { LiveMonitoringStateProvider } from '../liveMonitoringState.jsx'
import { CAMERA_ZONES, ZONE_COLORS, ZONE_NAMES } from '../api.jsx'
import { GLOBAL_LIVE_REPORT_COLUMNS } from './globalLiveReport.js'

describe('Global LIVE dashboard structure', () => {
  it('renders five live camera feeds and the consolidated 10-column Global LIVE records table', () => {
    const markup = renderToStaticMarkup(createElement(
      LiveMonitoringStateProvider,
      null,
      createElement(GlobalLiveDashboard),
    ))

    for (const cameraId of ['CAM-01', 'CAM-02', 'CAM-03', 'CAM-04', 'CAM-05']) {
      expect(markup).toContain(`alt="${cameraId} live feed"`)
      expect(markup).toContain(`/api/global-live/cameras/${cameraId}/stream`)
    }

    expect(markup).toContain('Global LIVE records')
    expect(markup).toContain('Active batches')
    expect(markup).toContain('Identity holds')
    expect(markup).toContain('Overdue visits')
    for (const col of [
      'Batch ID', 'Basket ID', 'Camera', 'Current Zone', 'Entry Time',
      'Exit Time', 'Actual Time / Duration', 'Duration Limit',
      'Process Status', 'Tracking Status',
    ]) {
      expect(markup).toContain(`${col}</th>`)
    }
    expect(markup).toContain('/api/global-live/runtime/reports/export.csv')
    expect(markup).toContain('/api/global-live/runtime/reports/export.xlsx')
    expect(markup).toContain('/api/global-live/runtime/reports/export.pdf')
  })

  it('renders the complete AI Process Dashboard without duplicate record tables', () => {
    const markup = renderToStaticMarkup(createElement(
      LiveMonitoringStateProvider,
      null,
      createElement(GlobalLiveDashboardPage),
    ))

    expect(markup).toContain('AI Process Dashboard')
    for (const cameraId of ['CAM-01', 'CAM-02', 'CAM-03', 'CAM-04', 'CAM-05']) {
      expect(markup).toContain(`alt="${cameraId} live feed"`)
      expect(markup).toContain(`/api/global-live/cameras/${cameraId}/stream`)
      expect(markup).toContain(`aria-label="${cameraId} YOLO detections"`)
    }
    expect(markup).toContain('Global LIVE records')
    expect(markup).not.toContain('Global basket identity and process')
    expect(markup).not.toContain('Two-basket batch tracking')
    expect(markup).not.toContain('Global LIVE report')
    expect(markup).not.toContain('Factory process timeline')
    expect(markup).not.toContain('API connectivity')
    expect(markup).not.toContain('Loading identity reviews...')
    expect(markup).not.toContain('Loading zones...')
    expect(markup).not.toContain('Factory availability and occupancy')
    expect(markup).not.toContain('Zone basket occupancy')
    expect(markup).not.toContain('Identity review')
    expect(markup).not.toContain('Operational alerts')
    expect(markup).not.toContain('Camera Monitoring')
    expect(markup).not.toContain('Live Analysis Configuration')
    expect(markup).not.toContain('Start Analysis')
  })

  it('rejects selecting both alternative process routes while allowing either or neither', () => {
    expect(hasAlternativeRouteConflict([])).toBe(false)
    expect(hasAlternativeRouteConflict(['Z6'])).toBe(false)
    expect(hasAlternativeRouteConflict(['Z7'])).toBe(false)
    expect(hasAlternativeRouteConflict(['Z4', 'Z6'])).toBe(false)
    expect(hasAlternativeRouteConflict(['Z6', 'Z7'])).toBe(true)
  })

  it('renders identity review filters without exposing resolution controls by default', () => {
    const markup = renderToStaticMarkup(createElement(GlobalIdentityReviews))
    expect(markup).toContain('Global Identity Reviews')
    expect(markup).toContain('Pending')
    expect(markup).toContain('Confirmed')
    expect(markup).toContain('Rejected')
    expect(markup).toContain('without merging basket records')
    expect(markup).not.toContain('You may view reviews')
    expect(markup).not.toContain('Confirm identity')
  })

  it('updates successful sections when another Global LIVE request fails', async () => {
    const onEndpointStatus = vi.fn()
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

    const failures = await refreshGlobalLiveData(
      request,
      updateState,
      {},
      { onEndpointStatus },
    )

    expect(failures).toEqual(['report: Request timed out'])
    expect(onEndpointStatus).toHaveBeenCalledWith('cameras', expect.objectContaining({ state: 'ready' }))
    expect(onEndpointStatus).toHaveBeenCalledWith('report', { state: 'error', error: 'Request timed out' })
    expect(updateState).toHaveBeenCalledWith('cameras', [])
    expect(updateState).toHaveBeenCalledWith('zonesByCamera', {
      'CAM-01': [{ zone_id: 'Z4', is_active: true, points: [[0, 0], [1, 0], [1, 1]] }],
    })
    expect(updateState).not.toHaveBeenCalledWith('report', expect.anything())
  })

  it('applies date and ID filters to the persisted report request', async () => {
    const request = vi.fn(async path => {
      if (path.startsWith('/api/global-live/runtime/reports')) {
        return { columns: GLOBAL_LIVE_REPORT_COLUMNS, rows: [] }
      }
      if (path === '/api/global-live/cameras') return []
      return []
    })
    const updateState = vi.fn()

    await refreshGlobalLiveData(request, updateState, {
      date_from: '2026-12-01',
      date_to: '2026-12-11',
      q: 'BATCH-20261211-001',
    })

    expect(request).toHaveBeenCalledWith(
      '/api/global-live/runtime/reports?date_from=2026-12-01&date_to=2026-12-11&q=BATCH-20261211-001',
      expect.objectContaining({ timeoutMs: 20000 }),
    )
    expect(updateState).toHaveBeenCalledWith('report', {
      columns: GLOBAL_LIVE_REPORT_COLUMNS,
      rows: [],
    })
  })

  it('omits the full production report from live-only refreshes', async () => {
    const request = vi.fn(async () => [])
    const updateState = vi.fn()

    await refreshGlobalLiveData(
      request,
      updateState,
      {},
      { includeReport: false },
    )

    expect(request).toHaveBeenCalledTimes(6)
    expect(request).not.toHaveBeenCalledWith(
      '/api/global-live/runtime/reports',
    )
    expect(updateState).not.toHaveBeenCalledWith('report', expect.anything())
  })

  it('passes cancellation signals and does not update state after cancellation', async () => {
    const controller = new AbortController()
    const request = vi.fn((path, { signal }) => new Promise((resolve, reject) => {
      signal.addEventListener('abort', () => {
        const error = new Error('Aborted')
        error.name = 'AbortError'
        reject(error)
      }, { once: true })
    }))
    const updateState = vi.fn()
    const onEndpointStatus = vi.fn()
    const refresh = refreshGlobalLiveData(
      request,
      updateState,
      {},
      { signal: controller.signal, onEndpointStatus },
    )

    controller.abort()

    expect(await refresh).toEqual([])
    expect(request).toHaveBeenCalledWith(
      '/api/global-live/runtime/cameras',
      expect.objectContaining({
        signal: controller.signal,
        timeoutMs: 12000,
      }),
    )
    expect(updateState).not.toHaveBeenCalled()
    expect(onEndpointStatus).not.toHaveBeenCalledWith(
      'cameras',
      expect.objectContaining({ state: 'error' }),
    )
  })

  it('uses persisted Global LIVE sources in process monitoring', () => {
    const markup = renderToStaticMarkup(createElement(ProcessMonitoring))
    expect(markup).toContain('Global Basket Process Timeline')
    expect(markup).toContain('Saved assigned zones from all five cameras')
  })

  it('renders the zone setup workflow and seven-zone names', () => {
    const markup = renderToStaticMarkup(createElement(ZoneSetup))
    expect(markup).toContain('Zone &amp; Tank Setup')
    expect(markup).toContain('VIP Tank')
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

  it('formats 404 / Not found records API errors into a clear local records message', () => {
    const err404 = Object.assign(new Error('Not found'), { status: 404 })
    expect(formatRecordsFetchError(err404)).toBe(
      'Global LIVE Records unavailable — backend API route may be unavailable.',
    )
    expect(formatRecordsFetchError(new Error('Not found'))).toBe(
      'Global LIVE Records unavailable — backend API route may be unavailable.',
    )
    expect(formatRecordsFetchError(new Error('Network timeout'))).toBe('Network timeout')
  })
})
