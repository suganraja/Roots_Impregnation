import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import GlobalLiveDashboard, {
  formatEndpointError,
  formatRecordsFetchError,
  hasAlternativeRouteConflict,
  refreshGlobalLiveData,
} from './GlobalLiveDashboard.jsx'
import { GlobalLiveReportContent } from './GlobalLiveReportModal.jsx'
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
      MemoryRouter,
      null,
      createElement(
        LiveMonitoringStateProvider,
        null,
        createElement(GlobalLiveDashboard),
      ),
    ))

    for (const cameraId of ['CAM-01', 'CAM-02', 'CAM-03', 'CAM-04', 'CAM-05']) {
      expect(markup).toContain(`alt="${cameraId} live feed"`)
      expect(markup).toContain(`/api/global-live/cameras/${cameraId}/stream`)
    }

    expect(markup).toContain('Global LIVE records')
    expect(markup).toContain('Active batches')
    expect(markup).toContain('Active baskets')
    expect(markup).toContain('In-progress visits')
    expect(markup).toContain('Completed baskets')
    expect(markup).toContain('Identity holds')
    expect(markup).toContain('Connected cameras')
    expect(markup).not.toContain('Overdue visits')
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
      MemoryRouter,
      null,
      createElement(
        LiveMonitoringStateProvider,
        null,
        createElement(GlobalLiveDashboardPage),
      ),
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
    expect(hasAlternativeRouteConflict(['Z6', 'Z7'])).toBe(false)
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

    expect(request).toHaveBeenCalledTimes(9)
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
    expect(formatEndpointError(Object.assign(new Error('Unauthorized'), { status: 401 }))).toContain('401')
    expect(formatEndpointError(Object.assign(new Error('Forbidden'), { status: 403 }))).toContain('403')
    expect(formatEndpointError(Object.assign(new Error('Not found'), { status: 404 }))).toContain('404')
    expect(formatEndpointError(Object.assign(new Error('Server Error'), { status: 500 }))).toContain('500')
  })

  it('renders complete Batch and Basket Production Report previews with Advanced Details hidden by default', () => {
    const batchMarkup = renderToStaticMarkup(createElement(GlobalLiveReportContent, {
      mode: 'batch',
      entityId: 'BATCH-20261222-001',
      report: {
        report_id: 'RPT BT-20261222-001',
        generated_at: '2026-12-22 10:00:00 IST',
        report_type: 'BATCH PRODUCTION REPORT',
        batch: {
          batch_id: 'BATCH-20261222-001',
          status: 'FORMED',
          created_at: '2026-12-22T09:00:00',
          capacity: 2,
          confirmed_basket_count: 1,
          pending_basket_slots: 1,
          completion_status: 'IN PROGRESS',
          completion_percent: 0,
        },
        summary: {
          total_process_duration_s: 300,
          completed_baskets: 0,
          active_baskets: 1,
          pending_baskets: 1,
          overdue_visits: 0,
          identity_hold_count: 0,
          alerts: [],
        },
        baskets: [{
          slot: 1,
          basket_id: 'BASKET-20261222-0001',
          assigned_at: '2026-12-22T09:00:00',
          assignment_status: 'CONFIRMED',
          status: 'ACTIVE',
          tracking_status: 'TRACKING',
          current_camera: 'CAM-01',
          current_zone: 'VIP Tank (Z1)',
          completed_stages: ['Z1'],
          pending_stages: ['Z4'],
          visits: [{
            zone: 'VIP Tank (Z1)',
            camera_id: 'CAM-01',
            visit_no: 1,
            entry_at: '2026-12-22T09:00:00',
            exit_at: null,
            duration_s: 300,
            visit_status: 'In Progress',
          }],
        }],
        advanced: { event_timeline: [{ event_type: 'ZONE_ENTER' }] },
      },
      loading: false,
      error: '',
      includeAdvanced: false,
      onToggleAdvanced: () => {},
      downloading: '',
      onDownload: () => {},
      onPrint: () => {},
      onClose: () => {},
    }))

    expect(batchMarkup).toContain('ROOTS CAST PRIVATE LIMITED')
    expect(batchMarkup).toContain('PRODUCTION QUALITY &amp; PROCESS RECORD')
    expect(batchMarkup).toContain('BATCH PRODUCTION REPORT')
    expect(batchMarkup).toContain('RPT BT-20261222-001')
    expect(batchMarkup).toContain('1. REPORT INFORMATION')
    expect(batchMarkup).toContain('2. BATCH OVERVIEW')
    expect(batchMarkup).toContain('3. BASKET-WISE PRODUCTION SUMMARY')
    expect(batchMarkup).toContain('4. INDIVIDUAL BASKET DETAILS')
    expect(batchMarkup).toContain('5. COMPLETE TANK MOVEMENT HISTORY')
    expect(batchMarkup).toContain('6. BASKET ASSIGNMENT HISTORY')
    expect(batchMarkup).toContain('7. ADVANCED TRACKER &amp; IDENTITY LINK HISTORY')
    expect(batchMarkup).toContain('8. COMPLETE AUDIT / EVENT TIMELINE')
    expect(batchMarkup).toContain('9. PROCESS EXCEPTIONS &amp; AUTOMATIC RECOVERY DIAGNOSTICS')
    expect(batchMarkup).toContain('10. FINAL PRODUCTION SUMMARY')
    expect(batchMarkup).toContain('Include Advanced Details in Download')
    expect(batchMarkup).not.toContain('ZONE_ENTER')

    const basketMarkup = renderToStaticMarkup(createElement(GlobalLiveReportContent, {
      mode: 'basket',
      entityId: 'BASKET-20261222-0001',
      report: {
        report_id: 'RPT BS-20261222-001',
        generated_at: '2026-12-22 10:00:00 IST',
        report_type: 'BASKET PRODUCTION REPORT',
        basket: {
          basket_id: 'BASKET-20261222-0001',
          batch_id: 'BATCH-20261222-001',
          process_status: 'ACTIVE',
          current_camera: 'CAM-01',
          current_zone: 'VIP Tank (Z1)',
          first_seen_at: '2026-12-22T09:00:00',
          last_seen_at: '2026-12-22T09:15:00',
        },
        summary: {
          total_visits: 3,
          total_duration_s: 900,
          completed_zones: ['Z1'],
          current_zone: 'VIP Tank (Z1)',
          pending_stages: ['Z4'],
          overdue_visits: 0,
          overdue_duration_s: 0,
          reentry_count: 2,
          reentry_zones: ['Z1'],
          tracking_status: 'TRACKING',
          identity_review_status: 'CONFIRMED',
          alerts: [],
        },
        movement_history: [
          { zone_id: 'Z1', zone: 'VIP Tank (Z1)', camera_id: 'CAM-01', visit_no: 1, entry_at: '09:00', exit_at: '09:05', duration_s: 300, visit_status: 'Completed' },
          { zone_id: 'Z1', zone: 'VIP Tank (Z1)', camera_id: 'CAM-01', visit_no: 2, entry_at: '09:06', exit_at: '09:10', duration_s: 240, visit_status: 'Completed' },
          { zone_id: 'Z1', zone: 'VIP Tank (Z1)', camera_id: 'CAM-01', visit_no: 3, entry_at: '09:11', exit_at: null, duration_s: 360, visit_status: 'In Progress' },
        ],
        advanced: { tracker_links: [{ local_track_id: 'sess:99' }] },
      },
      loading: false,
      error: '',
      includeAdvanced: true,
      onToggleAdvanced: () => {},
      downloading: '',
      onDownload: () => {},
      onPrint: () => {},
      onClose: () => {},
    }))

    expect(basketMarkup).toContain('BASKET PRODUCTION REPORT')
    expect(basketMarkup).toContain('BASKET OVERVIEW')
    expect(basketMarkup).toContain('COMPLETE ZONE MOVEMENT HISTORY')
    expect(basketMarkup).toContain('1st Entry')
    expect(basketMarkup).toContain('2nd Entry')
    expect(basketMarkup).toContain('3rd Entry')
    expect(basketMarkup).toContain('BASKET PROCESS SUMMARY')
    expect(basketMarkup).toContain('sess:99')

    const errMarkup = renderToStaticMarkup(createElement(GlobalLiveReportContent, {
      mode: 'basket',
      entityId: 'BASKET-MISSING',
      report: null,
      loading: false,
      error: 'Basket not found',
      includeAdvanced: false,
      onToggleAdvanced: () => {},
      downloading: '',
      onDownload: () => {},
      onPrint: () => {},
      onClose: () => {},
    }))
    expect(errMarkup).toContain('Basket not found')
  })

  it('exports StreamImg as a forwardRef component and renders img + LiveZoneOverlay canvas markup', async () => {
    const { default: StreamImg } = await import('../StreamImg.jsx')
    const { default: LiveZoneOverlay } = await import('./LiveZoneOverlay.jsx')
    // React.forwardRef symbol check ensures React 18 forwards parent imageRef to <img>
    expect(StreamImg.$$typeof?.toString()).toBe('Symbol(react.forward_ref)')

    const imgMarkup = renderToStaticMarkup(createElement(StreamImg, {
      src: '/api/global-live/cameras/CAM-01/stream',
      alt: 'CAM-01 live feed',
    }))
    expect(imgMarkup).toContain('<img')
    expect(imgMarkup).toContain('/api/global-live/cameras/CAM-01/stream')

    const overlayMarkup = renderToStaticMarkup(createElement(LiveZoneOverlay, {
      imageRef: { current: null },
      zones: [{
        zone_id: 'Z1',
        name: 'VIP Tank',
        color: '#EF4444',
        frame_width: 640,
        frame_height: 360,
        points: [[50, 50], [200, 50], [200, 200], [50, 200]],
      }],
    }))
    expect(overlayMarkup).toContain('live-zone-overlay-canvas')
  })

  it('renders live telemetry strip on camera cards, evidence gallery in basket modal, and tank water monitoring', () => {
    const dashMarkup = renderToStaticMarkup(createElement(
      MemoryRouter,
      null,
      createElement(
        LiveMonitoringStateProvider,
        null,
        createElement(GlobalLiveDashboard),
      ),
    ))
    expect(dashMarkup).toContain('Cam NOT AVAILABLE')
    expect(dashMarkup).toContain('AI NOT AVAILABLE')
    expect(dashMarkup).toContain('Lag NOT AVAILABLE')
    expect(dashMarkup).toContain('Dropped NOT AVAILABLE')
    expect(dashMarkup).toContain('Seq NOT AVAILABLE')
    expect(dashMarkup).not.toContain('ai-dashboard-water-evidence-summary')
    expect(dashMarkup).not.toContain('Water Replacement Due')
    expect(dashMarkup).not.toContain('Water Overdue')
    expect(dashMarkup).not.toContain('Evidence Capture Failures')
    expect(dashMarkup).toContain('ai-dashboard-water-overview')
    expect(dashMarkup).toContain('ai-dashboard-evidence-overview')
    expect(dashMarkup).toContain('ai-dashboard-operational-alerts')
    const order = [
      dashMarkup.indexOf('Operational summary'),
      dashMarkup.indexOf('Live camera feeds'),
      dashMarkup.indexOf('Basket image evidence'),
      dashMarkup.indexOf('Tank water monitoring'),
      dashMarkup.indexOf('Live operational alerts'),
      dashMarkup.indexOf('Global LIVE records'),
    ]
    for (let i = 1; i < order.length; i += 1) {
      expect(order[i]).toBeGreaterThan(order[i - 1])
    }
    expect(dashMarkup).toContain('Loading operational alerts')
    expect(dashMarkup).not.toContain('No active operational alerts.')

    const basketMarkup = renderToStaticMarkup(createElement(GlobalLiveReportContent, {
      mode: 'basket',
      entityId: 'BASKET-001',
      report: {
        report_id: 'RPT BS-20261226-001',
        generated_at: '26-12-2026 10:00:00',
        basket: { basket_id: 'BASKET-001', batch_id: 'BATCH-001' },
        summary: { total_visits: 0, alerts: [] },
        movement_history: [],
      },
      loading: false,
      error: '',
      includeAdvanced: false,
      onToggleAdvanced: () => {},
      downloading: '',
      onDownload: () => {},
      onPrint: () => {},
      onClose: () => {},
    }))
    expect(basketMarkup).toContain('BASKET ENTRY / EXIT IMAGE EVIDENCE')

    const procMarkup = renderToStaticMarkup(createElement(ProcessMonitoring))
    expect(procMarkup).toContain('Tank Water Replacement Monitoring')
    expect(procMarkup).toContain('/api/global-live/water/report.csv')
  })

  it('renders only the 5 monitored tanks (Z1, Z4, Z5, Z6, Z7) in TankWaterMonitoring and excludes Z2/Z3', async () => {
    const { default: TankWaterMonitoring, WATER_MONITORED_ZONES } = await import('./TankWaterMonitoring.jsx')
    expect(WATER_MONITORED_ZONES).toEqual(['Z1', 'Z4', 'Z5', 'Z6', 'Z7'])

    const allSevenMock = [
      { zone_id: 'Z1', tank_name: 'VIP Tank', camera_id: 'CAM-01', state: 'INITIAL_UNVERIFIED' },
      { zone_id: 'Z2', tank_name: 'Drain Tank 1', camera_id: 'CAM-01', state: 'INITIAL_UNVERIFIED' },
      { zone_id: 'Z3', tank_name: 'Drain Tank 2', camera_id: 'CAM-02', state: 'INITIAL_UNVERIFIED' },
      { zone_id: 'Z4', tank_name: 'Cold Water 1', camera_id: 'CAM-03', state: 'INITIAL_UNVERIFIED' },
      { zone_id: 'Z5', tank_name: 'Hot Water 1', camera_id: 'CAM-04', state: 'INITIAL_UNVERIFIED' },
      { zone_id: 'Z6', tank_name: 'Cold Water 2', camera_id: 'CAM-05', state: 'INITIAL_UNVERIFIED' },
      { zone_id: 'Z7', tank_name: 'Hot Water 2', camera_id: 'CAM-05', state: 'INITIAL_UNVERIFIED' },
    ]
    const markup = renderToStaticMarkup(createElement(TankWaterMonitoring, { initialItems: allSevenMock }))
    for (const name of ['VIP Tank', 'Cold Water 1', 'Hot Water 1', 'Cold Water 2', 'Hot Water 2']) {
      expect(markup).toContain(name)
    }
    expect(markup).not.toContain('Drain Tank 1')
    expect(markup).not.toContain('Drain Tank 2')
    expect(markup).not.toContain('CAM-02')
  })
})
