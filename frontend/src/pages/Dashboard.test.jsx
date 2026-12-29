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
    if (String(key).startsWith('master-dashboard:range=') || String(key).startsWith('master-dashboard:today')) {
      return [
        {
          kpis: {
            total_batches: 3,
            total_batches_delta_pct: 12.0,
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
            overdue_baskets_count: 1,
            water_change_due_count: 1,
            target_baskets: 40,
            target_cycle_time_s: 900,
          },
          overdue_summary: {
            overdue_basket_count: 1,
            affected_batch_count: 1,
            limit_reached_count: 0,
            in_progress_count: 1,
            most_delayed: {
              batch_id: 'RPT-BT-001',
              basket_id: 'RPT-BS-001-01',
              current_zone: 'Z1',
              zone_name: 'VIP Tank',
              entry_at: '09:15:00',
              allowed_s: 60,
              actual_s: 180,
              overdue_s: 120,
              status: 'OVERDUE',
            },
            items: [
              {
                batch_id: 'RPT-BT-001',
                basket_id: 'RPT-BS-001-01',
                current_zone: 'Z1',
                zone_name: 'VIP Tank',
                entry_at: '09:15:00',
                allowed_s: 60,
                actual_s: 180,
                overdue_s: 120,
                status: 'OVERDUE',
              },
            ],
          },
          water_change_summary: {
            tanks_due_count: 1,
            upcoming_count: 1,
            overdue_count: 1,
            configured_count: 2,
            earliest_due: {
              zone_id: 'Z1',
              tank_name: 'VIP Tank',
              next_due_date: '25-12-2026',
              status: 'OVERDUE',
            },
            items: [
              { zone_id: 'Z1', tank_name: 'VIP Tank', last_change_date: '22-12-2026', interval_label: '3d', next_due_date: '25-12-2026', overdue_days: 1, days_remaining: 0, status: 'OVERDUE' },
              { zone_id: 'Z4', tank_name: 'Cold Water 1', last_change_date: '25-12-2026', interval_label: '3d', next_due_date: '28-12-2026', overdue_days: 0, days_remaining: 2, status: 'UPCOMING' },
              { zone_id: 'Z5', tank_name: 'Hot Water 1', last_change_date: null, interval_label: 'Not Configured', next_due_date: null, status: 'NOT_CONFIGURED' },
              { zone_id: 'Z6', tank_name: 'Cold Water 2', last_change_date: null, interval_label: 'Not Configured', next_due_date: null, status: 'NOT_CONFIGURED' },
              { zone_id: 'Z7', tank_name: 'Hot Water 2', last_change_date: null, interval_label: 'Not Configured', next_due_date: null, status: 'NOT_CONFIGURED' },
            ],
          },
          production_overview: [{ label: '09:00', production: 4, completed: 3, pending: 1, target: 5 }],
          last_7_days: [{ label: 'Mon', date: '21-12-2026', production: 10, completed: 8, pending: 2, target: 40, achievement_pct: 25, tank_visits: 22 }],
          tank_occupancy: [
            {
              zone_id: 'Z1',
              name: 'VIP Tank',
              camera_id: 'CAM-01',
              occupancy: 2,
              capacity: 2,
              pct: 100,
              status: 'OCCUPIED',
              slots: [
                { batch_id: 'RPT-BT-001', basket_id: 'RPT-BS-001-01', entry_at: '09:15:00', duration_s: 120, status: 'OCCUPIED' },
                { batch_id: 'RPT-BT-001', basket_id: 'RPT-BS-001-02', entry_at: '09:16:00', duration_s: 60, status: 'OCCUPIED' },
              ],
              latest_event: { event_type: 'ZONE_ENTER', basket_id: 'RPT-BS-001-02', occurred_at: '09:16:00' },
              inflow: 2,
              outflow: 0,
              cleaning_status: 'PENDING',
            },
            { zone_id: 'Z2', name: 'Drain Tank 1', camera_id: 'CAM-01', occupancy: 0, capacity: 1, pct: 0, status: 'IDLE', slots: [], inflow: 0, outflow: 0, cleaning_status: 'N/A' },
            { zone_id: 'Z3', name: 'Drain Tank 2', camera_id: 'CAM-02', occupancy: 0, capacity: 1, pct: 0, status: 'IDLE', slots: [], inflow: 0, outflow: 0, cleaning_status: 'N/A' },
            {
              zone_id: 'Z4',
              name: 'Cold Water 1',
              camera_id: 'CAM-03',
              occupancy: 1,
              capacity: 1,
              pct: 100,
              status: 'OCCUPIED',
              slots: [{ batch_id: 'RPT-BT-002', basket_id: 'RPT-BS-002-01', entry_at: '09:10:00', duration_s: 300, status: 'OCCUPIED' }],
              inflow: 1,
              outflow: 0,
              cleaning_status: 'APPROVED',
            },
            { zone_id: 'Z5', name: 'Hot Water 1', camera_id: 'CAM-04', occupancy: 0, capacity: 1, pct: 0, status: 'IDLE', slots: [], inflow: 0, outflow: 0, cleaning_status: 'PENDING' },
            { zone_id: 'Z6', name: 'Cold Water 2', camera_id: 'CAM-05', occupancy: 0, capacity: 1, pct: 0, status: 'IDLE', slots: [], inflow: 0, outflow: 0, cleaning_status: 'PENDING' },
            { zone_id: 'Z7', name: 'Hot Water 2', camera_id: 'CAM-05', occupancy: 0, capacity: 1, pct: 0, status: 'IDLE', slots: [], inflow: 0, outflow: 0, cleaning_status: 'PENDING' },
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
    if (String(key).startsWith('master-dashboard:tank-duration')) {
      return [
        {
          summary: {
            total_visits: 2,
            completed_on_time: 1,
            early_exits: 0,
            completed_late: 0,
            currently_overdue: 1,
            currently_in_progress: 0,
          },
          tank_summary: [
            { zone_id: 'Z1', tank_name: 'VIP Tank', is_alternative: false, configured_limit_s: 1800, total_visits: 2, active_count: 1, overdue_count: 1 },
            { zone_id: 'Z2', tank_name: 'Drain Tank 1', is_alternative: false, configured_limit_s: null, total_visits: 0, active_count: 0, overdue_count: 0 },
            { zone_id: 'Z3', tank_name: 'Drain Tank 2', is_alternative: false, configured_limit_s: null, total_visits: 0, active_count: 0, overdue_count: 0 },
            { zone_id: 'Z4', tank_name: 'Cold Water 1', is_alternative: false, configured_limit_s: 1800, total_visits: 0, active_count: 0, overdue_count: 0 },
            { zone_id: 'Z5', tank_name: 'Hot Water 1', is_alternative: false, configured_limit_s: 1800, total_visits: 0, active_count: 0, overdue_count: 0 },
            { zone_id: 'Z6', tank_name: 'Cold Water 2', is_alternative: true, configured_limit_s: 1800, total_visits: 0, active_count: 0, overdue_count: 0 },
            { zone_id: 'Z7', tank_name: 'Hot Water 2', is_alternative: true, configured_limit_s: 1800, total_visits: 0, active_count: 0, overdue_count: 0 },
          ],
          items: [
            {
              id: 1,
              visit_no: 1,
              batch_id: 'RPT-BT-001',
              basket_id: 'RPT-BS-001-01',
              zone_id: 'Z1',
              tank_name: 'VIP Tank',
              entry_at: '28-12-2026 09:00:00',
              exit_at: null,
              actual_s: 2400,
              limit_s: 1800,
              diff_s: 600,
              status: 'OVERDUE',
              is_active: true,
            },
            {
              id: 2,
              visit_no: 1,
              batch_id: 'RPT-BT-001',
              basket_id: 'RPT-BS-001-02',
              zone_id: 'Z1',
              tank_name: 'VIP Tank',
              entry_at: '28-12-2026 08:00:00',
              exit_at: '28-12-2026 08:30:00',
              actual_s: 1800,
              limit_s: 1800,
              diff_s: 0,
              status: 'COMPLETED_ON_TIME',
              is_active: false,
            },
          ],
          total: 2,
          page: 1,
          pages: 1,
        },
        null,
        vi.fn(),
      ]
    }
    if (String(key).startsWith('master-dashboard:movement-evidence')) {
      return [
        {
          items: [
            {
              id: 101,
              event_time: '26-12-2026 09:15:00',
              batch_id: 'RPT-BT-001',
              basket_id: 'RPT-BS-001-01',
              event_type: 'ZONE_ENTER',
              source_zone: '—',
              destination_zone: 'Z1',
              camera_id: 'CAM-01',
              process_status: 'ACTIVE',
              evidence: {
                id: 7,
                evidence_id: 7,
                capture_status: 'SAVED',
                image_url: '/api/global-live/evidence/image/7',
                resolution: '1280x720',
                captured_at: '26-12-2026 09:15:00',
                event_type: 'ZONE_ENTER',
                zone_id: 'Z1',
                camera_id: 'CAM-01',
              },
            },
            {
              id: 102,
              event_time: '26-12-2026 09:14:00',
              batch_id: 'RPT-BT-002',
              basket_id: 'RPT-BS-002-01',
              event_type: 'ZONE_EXIT',
              source_zone: 'Z3',
              destination_zone: 'Z4',
              camera_id: 'CAM-02',
              process_status: 'ACTIVE',
              evidence: {
                id: 8,
                evidence_id: 8,
                capture_status: 'IMAGE_CAPTURE_FAILED',
                image_url: null,
                resolution: null,
                captured_at: '26-12-2026 09:14:00',
                event_type: 'ZONE_EXIT',
                zone_id: 'Z3',
                camera_id: 'CAM-02',
              },
            },
          ],
          total: 2,
          page: 1,
          pages: 1,
        },
        null,
        vi.fn(),
      ]
    }
    return [null, null, vi.fn()]
  },
}))

import Dashboard, { fetchMovementAndEvidence } from './Dashboard.jsx'
import BasketImageCapture from './BasketImageCapture.jsx'
import Notifications from './Notifications.jsx'

describe('Master Dashboard & BasketImageCapture', () => {
  it('renders all master dashboard sections, 5 cameras, cleaning workflow, alerts, and evidence strip', () => {
    const markup = renderToStaticMarkup(
      createElement(MemoryRouter, null, createElement(Dashboard)),
    )

    expect(markup).toContain('RCPL GLOBAL LIVE')
    expect(markup).toContain('Overview of production activity, batches and factory operations.')
    expect(markup).not.toContain('data-testid="global-header-clock"')
    expect(markup).not.toContain('26-12-2026 09:20:00')
    expect(markup).toContain('Overall Production Overview')
    expect(markup).toContain('Total Batches')
    expect(markup).toContain('Total Baskets')
    expect(markup).toContain('Active / Completed Baskets')
    expect(markup).toContain('Overdue Baskets')
    expect(markup).toContain('1 batches')
    expect(markup).toContain('Water Change Due')
    expect(markup).toContain('1 upcoming • 1 overdue')
    expect(markup).toContain('Next due: 25-12-2026')
    expect(markup).not.toContain('Average Duration')
    expect(markup).not.toContain('Current Tank Occupancy')
    expect(markup).not.toContain('Production Trend')
    expect(markup).not.toContain('Last 7 Days Report')
    expect(markup).toContain('Tank-wise Basket Duration &amp; Time Limit Monitoring')
    expect(markup).toContain('repeat(7, minmax(148px, 1fr))')
    expect(markup).toContain('min-width:1096px')
    expect(markup).toContain('All Tanks')
    expect(markup).not.toContain('Total Confirmed Tank Visits')
    expect(markup).not.toContain('Currently In Progress')
    expect(markup).toContain('All 7 Process Tanks')
    expect(markup).toContain('COMPLETED_ON_TIME')
    expect(markup).toContain('OVERDUE')
    for (const col of [
      'Batch ID',
      'Basket ID',
      'Tank / Zone ID',
      'Tank Name',
      'Entry Date &amp; Time',
      'Exit Date &amp; Time',
      'Actual Duration',
      'Configured Time Limit',
      'Time Difference',
      'Status',
    ]) {
      expect(markup).toContain(`${col}</th>`)
    }
    expect(markup).not.toContain('Active Session')
    expect(markup).not.toContain('Open Live Monitoring')
    expect(markup).not.toContain('AI Process Dashboard')
    expect(markup).not.toContain('Open Full AI Process Dashboard')
    expect(markup).toContain('RPT-BS-001-01')
    expect(markup).toContain('Tank Occupancy Status')
    expect(markup).not.toContain('Live Tank Movement')
    expect(markup).toContain('Live Basket Movement &amp; Evidence')
    expect(markup).not.toContain('Confirmed Movement Image Evidence')
    expect(markup).toContain('Advanced Filters')
    expect(markup).toContain('2 confirmed events')
    expect(markup).toContain('IMAGE_CAPTURE_FAILED')
    expect(markup).toContain('/api/global-live/evidence/image/7')
    expect(markup).toContain('Five Live Camera Feeds')
    for (const cam of ['CAM-01', 'CAM-02', 'CAM-03', 'CAM-04', 'CAM-05']) {
      expect(markup).toContain(cam)
    }
    expect(markup).toContain('Tank &amp; Water Care')
    expect(markup).toContain('Five monitored tanks (Z1, Z4, Z5, Z6, Z7)')
    expect(markup).not.toContain('Recent Detection Events')
    expect(markup).not.toContain('Confirmed zone entry and exit events only')
    expect(markup).toContain('Alerts &amp; Escalations')
    expect(markup).toContain('Reports &amp; Analytics')
    for (const card of [
      'Production Reports',
      'Traceability Reports',
      'Tank Water Reports',
      'Digital Log',
      'Basket Image Capture',
    ]) {
      expect(markup).toContain(card)
    }

    // Verify exact remaining section order without Active Session and AI Process Dashboard
    const orderedTitles = [
      'Overall Production Overview',
      'Tank Occupancy Status',
      'Five Live Camera Feeds',
      'Live Basket Movement &amp; Evidence',
      'Tank &amp; Water Care',
      'Alerts &amp; Escalations',
      'Reports &amp; Analytics',
    ]
    let prevIdx = -1
    for (const title of orderedTitles) {
      const idx = markup.indexOf(title)
      expect(idx).toBeGreaterThan(prevIdx)
      prevIdx = idx
    }

    // Verify Live Basket Movement & Image Evidence renders only once and uses #171717 dark-black heading boxes + white/light-orange theme
    expect(markup.match(/id="live-basket-movement-evidence"/g)?.length).toBe(1)
    expect(markup).toContain('#252525')
    expect(markup).toContain('#171717')
    expect(markup).toContain('#FFFFFF')
    expect(markup).toContain('#FFF7F0')
    expect(markup).toContain('#FFFAF6')
    expect(markup).toContain('#F28C45')
    expect(markup).toContain('#F2DDCE')

    // Verify Tank Occupancy Status contains ALL 7 zones (Z1..Z7) and 2 Z1 slots
    const occStart = markup.indexOf('Tank Occupancy Status')
    const occEnd = markup.indexOf('Five Live Camera Feeds')
    const occSlice = markup.slice(occStart, occEnd)
    for (const z of ['Z1', 'Z2', 'Z3', 'Z4', 'Z5', 'Z6', 'Z7']) {
      expect(occSlice).toContain(z)
    }
    expect(occSlice).toContain('2 / 2 Slots')
    expect(occSlice).toContain('Slot 1')
    expect(occSlice).toContain('Slot 2')
    expect(occSlice).toContain('RPT-BS-001-01')
    expect(occSlice).toContain('RPT-BS-001-02')
    expect(occSlice).toContain('1 / 1 Slots')
    expect(occSlice).toContain('0 / 1 Slots')

    // Verify Tank & Water Care contains Z1, Z4, Z5, Z6, Z7 and NOT Z2 or Z3
    const waterStart = markup.indexOf('Tank &amp; Water Care')
    const waterEnd = markup.indexOf('Alerts &amp; Escalations')
    const waterSlice = markup.slice(waterStart, waterEnd)
    for (const z of ['Z1', 'Z4', 'Z5', 'Z6', 'Z7']) {
      expect(waterSlice).toContain(z)
    }
    for (const z of ['Z2', 'Z3']) {
      expect(waterSlice).not.toContain(z)
    }
  })

  it('falls back to timeline + recent evidence when /movement-evidence returns 404 and applies filters & sorting', async () => {
    const request = vi.fn(async (url) => {
      if (url.startsWith('/api/global-live/runtime/movement-evidence')) {
        const err = new Error('Not found')
        err.status = 404
        throw err
      }
      if (url.startsWith('/api/global-live/runtime/process/timeline')) {
        return [
          {
            basket_id: 'BS-1',
            batch_id: 'BT-1',
            event_type: 'ZONE_ENTER',
            camera_id: 'CAM-01',
            zone_id: 'Z1',
            occurred_at: '2026-12-28T05:00:00Z',
            detail: { event_key: 'ek-1' },
          },
          {
            basket_id: 'BS-2',
            batch_id: 'BT-2',
            event_type: 'TRACKING_LOST',
            camera_id: 'CAM-02',
            zone_id: 'Z3',
            occurred_at: '2026-12-28T05:01:00Z',
            detail: {},
          },
        ]
      }
      if (url.startsWith('/api/global-live/evidence/recent')) {
        return {
          items: [
            {
              id: 55,
              event_key: 'ek-1',
              basket_id: 'BS-1',
              zone_id: 'Z1',
              camera_id: 'CAM-01',
              event_type: 'ZONE_ENTER',
              capture_status: 'SAVED',
              image_url: '/api/global-live/evidence/image/55',
              width: 1280,
              height: 720,
              captured_at: '28-12-2026 10:30:00',
            },
          ],
        }
      }
      return {}
    })

    const res = await fetchMovementAndEvidence(request, { zone: 'Z1', event_type: 'ZONE_ENTER', sort_dir: 'desc' })
    expect(res.total).toBe(1)
    expect(res.items[0].basket_id).toBe('BS-1')
    expect(res.items[0].evidence?.image_url).toBe('/api/global-live/evidence/image/55')
    expect(res.items[0].evidence?.resolution).toBe('1280x720')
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
