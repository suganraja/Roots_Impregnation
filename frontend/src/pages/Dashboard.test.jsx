import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../api.jsx', () => ({
  api: vi.fn(async () => ({})),
  fmtDur: (s) => `${Math.round(Number(s || 0))}s`,
  useAuth: () => ({ user: { username: 'admin', role: 'ADMIN' } }),
  useLive: () => ({ connected: true }),
  usePoll: (fn, _ms, _deps, key) => {
    if (String(key).startsWith('master-dashboard:today') || String(key).startsWith('master-dashboard:')) {
      return [
        {
          kpis: {
            total_baskets: 12,
            total_baskets_delta_pct: 10.5,
            completed_baskets: 9,
            completed_baskets_delta_pct: 5.0,
            active_baskets: 3,
            avg_cycle_time_s: 600,
            cameras_online: 5,
            cameras_total: 5,
            system_health_pct: 100,
            production_efficiency_pct: 75,
            active_zones_occupied: 2,
            total_zones: 7,
            active_alerts: 1,
            active_critical_alerts: 1,
            evidence_captures: 6,
            target_baskets: 40,
            target_cycle_time_s: 900,
          },
          production_overview: [{ label: '09:00', production: 4, completed: 3, pending: 1, target: 5 }],
          last_7_days: [{ label: 'Mon', date: '21-12-2026', production: 10, completed: 8, pending: 2, target: 40, achievement_pct: 25, tank_visits: 22 }],
          tank_occupancy: [
            { zone_id: 'Z1', name: 'VIP Tank', occupancy: 1, capacity: 2, pct: 50, inflow: 2, outflow: 1, cleaning_status: 'PENDING' },
            { zone_id: 'Z2', name: 'Drain Tank 1', occupancy: 0, capacity: 1, pct: 0, inflow: 0, outflow: 0, cleaning_status: 'N/A' },
            { zone_id: 'Z3', name: 'Drain Tank 2', occupancy: 0, capacity: 1, pct: 0, inflow: 0, outflow: 0, cleaning_status: 'N/A' },
            { zone_id: 'Z4', name: 'Cold Water 1', occupancy: 1, capacity: 1, pct: 100, inflow: 1, outflow: 0, cleaning_status: 'APPROVED' },
            { zone_id: 'Z5', name: 'Hot Water 1', occupancy: 0, capacity: 1, pct: 0, inflow: 0, outflow: 0, cleaning_status: 'PENDING' },
            { zone_id: 'Z6', name: 'Cold Water 2', occupancy: 0, capacity: 1, pct: 0, inflow: 0, outflow: 0, cleaning_status: 'PENDING' },
            { zone_id: 'Z7', name: 'Hot Water 2', occupancy: 0, capacity: 1, pct: 0, inflow: 0, outflow: 0, cleaning_status: 'PENDING' },
          ],
          basket_traceability: [
            { basket_id: 'RPT-BS-001-01', batch_id: 'RPT-BT-001', previous_zone: '—', current_zone: 'Z1', duration_s: 120, status: 'ACTIVE' },
          ],
          active_session: {
            batch_id: 'RPT-BT-001',
            basket_id: 'RPT-BS-001-01',
            current_zone: 'Z1',
            current_zone_name: 'VIP Tank',
            start_time: '09:15:00',
            duration_s: 120,
            visited_zones: ['Z1'],
          },
          tank_water_care: [
            { zone_id: 'Z1', tank_name: 'VIP Tank', state: 'OK', sensor_configured: false },
          ],
          cleaning_workflows: [
            { zone_id: 'Z1', tank_name: 'VIP Tank', drain_done: true, wash_done: false, status: 'IN_PROGRESS' },
            { zone_id: 'Z4', tank_name: 'Cold Water 1', drain_done: false, wash_done: false, status: 'PENDING' },
            { zone_id: 'Z5', tank_name: 'Hot Water 1', drain_done: false, wash_done: false, status: 'PENDING' },
            { zone_id: 'Z6', tank_name: 'Cold Water 2', drain_done: false, wash_done: false, status: 'PENDING' },
            { zone_id: 'Z7', tank_name: 'Hot Water 2', drain_done: false, wash_done: false, status: 'PENDING' },
          ],
          recent_events: [
            { id: 1, time: '09:15:00', event: 'Zone Entry', basket_id: 'RPT-BS-001-01', zone_id: 'Z1' },
          ],
          camera_health: [
            { camera_id: 'CAM-01', online: true },
            { camera_id: 'CAM-02', online: true },
            { camera_id: 'CAM-03', online: true },
            { camera_id: 'CAM-04', online: true },
            { camera_id: 'CAM-05', online: true },
          ],
          alerts: [
            { alert_key: 'WATER_REPLACEMENT_DUE:Z1', alert_type: 'WATER_REPLACEMENT_DUE', severity: 'WARNING', zone_id: 'Z1', message: 'VIP Tank due', status: 'ACTIVE', occurred_at: '26-12-2026 09:10:00' },
            { alert_key: 'WATER_OVERDUE:Z4', alert_type: 'WATER_OVERDUE', severity: 'CRITICAL', zone_id: 'Z4', message: 'Cold Water 1 overdue', status: 'ACKNOWLEDGED', occurred_at: '26-12-2026 09:15:00' },
            { alert_key: 'CAMERA_OFFLINE:CAM-05', alert_type: 'CAMERA_OFFLINE', severity: 'CRITICAL', camera_id: 'CAM-05', message: 'CAM-05 resolved', status: 'RESOLVED', occurred_at: '26-12-2026 09:05:00' },
          ],
          evidence_strip: [
            { id: 7, basket_id: 'RPT-BS-001-01', zone_id: 'Z1', zone_name: 'VIP Tank', captured_at: '26-12-2026 09:15:00', image_url: '/api/global-live/evidence/image/7' },
          ],
        },
        null,
        vi.fn(),
      ]
    }
    if (key === 'master-dashboard:process-status') {
      return [
        {
          active_batches_count: 1,
          active_baskets_count: 2,
          in_progress_visits_count: 2,
          completed_baskets_count: 9,
          identity_hold_count: 0,
          active_baskets: [
            {
              basket_id: 'RPT-BS-001-01',
              batch_id: 'RPT-BT-001',
              current_zone: 'Z1',
              current_camera_id: 'CAM-01',
              elapsed_s: 120,
              status: 'ACTIVE',
              tracking_status: 'TRACKING',
              visited_zones: ['Z1'],
            },
          ],
        },
        null,
        vi.fn(),
      ]
    }
    return [null, null, vi.fn()]
  },
}))

import Dashboard from './Dashboard.jsx'
import BasketImageCapture from './BasketImageCapture.jsx'
import Notifications from './Notifications.jsx'

describe('Master Dashboard & BasketImageCapture', () => {
  it('renders all master dashboard sections, 5 cameras, cleaning workflow, alerts, and evidence strip', () => {
    const markup = renderToStaticMarkup(
      createElement(MemoryRouter, null, createElement(Dashboard)),
    )

    expect(markup).toContain('RCPL GLOBAL LIVE')
    expect(markup).toContain('Intelligent Impregnation Monitoring &amp; Production Control')
    expect(markup).not.toContain('Critical and Warning Alerts')
    expect(markup).not.toContain('No active critical alerts')
    expect(markup.indexOf('RCPL GLOBAL LIVE')).toBeLessThan(markup.indexOf('Overall Production Overview'))
    expect(markup).toContain('Overall Production Overview')
    expect(markup).toContain('Total Batches')
    expect(markup).toContain('Total Baskets')
    expect(markup).toContain('Active / Completed Baskets')
    expect(markup).toContain('Average Duration')
    expect(markup).toContain('Current Tank Occupancy')
    expect(markup).not.toContain('Operational Summary')
    expect(markup).not.toContain('Global LIVE real-time operational metrics')
    expect(markup).not.toContain('Active Batches')
    expect(markup).not.toContain('In-progress Visits')
    expect(markup).not.toContain('Identity Holds')
    expect(markup).not.toContain('Connected Cameras')
    expect(markup).toContain('AI Process Dashboard')
    expect(markup).toContain('Live Tank Movement (Z1 → Z2 → Z3 → Z4 → Z5 → Z6 → Z7)')
    expect(markup).toContain('Five Live Camera Feeds')
    for (const cam of ['CAM-01', 'CAM-02', 'CAM-03', 'CAM-04', 'CAM-05']) {
      expect(markup).toContain(cam)
    }
    expect(markup).toContain('Active Session')
    expect(markup).toContain('RPT-BS-001-01')
    expect(markup).not.toContain('Basket Traceability')
    expect(markup).not.toContain('Recent basket journey and duration')
    expect(markup).toContain('Tank &amp; Water Care')
    expect(markup).not.toContain('Cleaning Verification Workflow')
    expect(markup).not.toContain('Reset Workflow')
    expect(markup).toContain('Recent Detection Events')
    expect(markup).not.toContain('Camera Health')
    expect(markup).toContain('Alerts &amp; Escalations')
    expect(markup).toContain('Reports &amp; Analytics')
    expect(markup).toContain('Basket Image Capture')

    // Verify exact 9-section order
    const orderedTitles = [
      'Overall Production Overview',
      'Active Session',
      'AI Process Dashboard',
      'Five Live Camera Feeds',
      'Tank &amp; Water Care',
      'Recent Detection Events',
      'Alerts &amp; Escalations',
      'Reports &amp; Analytics',
      'Basket Image Capture',
    ]
    let prevIdx = -1
    for (const title of orderedTitles) {
      const idx = markup.indexOf(title)
      expect(idx).toBeGreaterThan(prevIdx)
      prevIdx = idx
    }

    // Verify Live Tank Movement contains ALL 7 zones (Z1..Z7)
    const liveMoveStart = markup.indexOf('Live Tank Movement (Z1')
    const liveMoveEnd = markup.indexOf('Alerts &amp; Overdue')
    const liveMoveSlice = markup.slice(liveMoveStart, liveMoveEnd)
    for (const z of ['Z1', 'Z2', 'Z3', 'Z4', 'Z5', 'Z6', 'Z7']) {
      expect(liveMoveSlice).toContain(z)
    }

    // Verify Tank & Water Care contains Z1, Z4, Z5, Z6, Z7 and NOT Z2 or Z3
    const waterStart = markup.indexOf('Tank &amp; Water Care')
    const waterEnd = markup.indexOf('Recent Detection Events')
    const waterSlice = markup.slice(waterStart, waterEnd)
    for (const z of ['Z1', 'Z4', 'Z5', 'Z6', 'Z7']) {
      expect(waterSlice).toContain(z)
    }
    for (const z of ['Z2', 'Z3']) {
      expect(waterSlice).not.toContain(z)
    }
  })

  it('renders BasketImageCapture page cleanly', () => {
    const markup = renderToStaticMarkup(
      createElement(MemoryRouter, null, createElement(BasketImageCapture)),
    )
    expect(markup).toContain('Basket Image Capture')
    expect(markup).toContain('All Zones (Z1–Z7)')
  })

  it('renders Notification Center with deep-link severity query parameter', () => {
    const markup = renderToStaticMarkup(
      createElement(
        MemoryRouter,
        { initialEntries: ['/notifications?severity=CRITICAL&alertId=WATER_OVERDUE%3AZ4'] },
        createElement(Notifications),
      ),
    )
    expect(markup).toContain('Notification Center')
  })
})
