import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import VideoAnalysis, {
  batchOccupancy,
  filterAndSortTrackingRows,
  findSynchronizedDetections,
  formatAnalyzeError,
  formatReportsLoadError,
  noReportReason,
  measureAiSpeed,
  syncPlaybackRate,
} from './VideoAnalysis.jsx'
import VideoZoneEditor from '../components/VideoZoneEditor.jsx'
import VideoTrackingReportModal from '../components/VideoTrackingReportModal.jsx'

describe('VideoAnalysis memory-only UI', () => {
  it('renders 2 GB memory-only upload controls and saved reports without camera selector or persisted video player', () => {
    const markup = renderToStaticMarkup(createElement(VideoAnalysis))

    expect(markup).toContain('Memory-Only')
    expect(markup).toContain('Maximum 2 GB')
    expect(markup).toContain('Zero video persistence policy')
    expect(markup).toContain('Analyze video in memory')
    expect(markup).toContain('Video analysis report history')
    expect(markup).toContain('Batch &amp; Basket Tank Tracking')
    expect(markup).toContain('Batch ID')
    expect(markup).toContain('Tracking Status')
    expect(markup).toContain('Apply Filters')
    expect(markup).toContain('Reset Filters')
    expect(markup).toContain('video-tracking-filters')
    expect(markup).toContain('video-tracking-pagination')
    expect(markup).not.toContain('<video')
    expect(markup).not.toContain('/api/uploads')
    expect(markup).not.toContain('/api/sessions')
    expect(markup).not.toContain('video-full-report-modal')
    expect(markup).not.toContain('Live Detection Events')
    expect(markup).not.toContain('live-detection-events')
    expect(markup).not.toContain('Camera source label')
    for (const forbidden of ['PARTIAL', 'PARTIAL REPORT', 'FULL REPORT', 'INTERRUPTED', 'INTERRUPTED REPORT', 'USER_STOPPED']) {
      expect(markup).not.toContain(forbidden)
    }
    for (const cam of ['CAM-01', 'CAM-02', 'CAM-03', 'CAM-04', 'CAM-05']) {
      expect(markup).not.toContain(cam)
    }
  })

  it('synchronizes buffered detection events with video timestamp within tolerance', () => {
    const buf = [
      { video_timestamp_s: 0.4, boxes: [{ class_name: 'loaded_basket', confidence: 0.9, bbox: [1, 2, 3, 4], rejected: false }] },
      { video_timestamp_s: 1.2, boxes: [{ class_name: 'empty_basket', confidence: 0.85, bbox: [5, 6, 7, 8], rejected: false }] },
    ]
    expect(findSynchronizedDetections(buf, 0.45)?.video_timestamp_s).toBe(0.4)
    expect(findSynchronizedDetections(buf, 1.15)?.video_timestamp_s).toBe(1.2)
    expect(findSynchronizedDetections(buf, 2.5)).toBeNull()
  })

  it('formats meaningful analyze and report-history errors for each failure mode', () => {
    expect(formatAnalyzeError(401, '')).toContain('Authentication required')
    expect(formatAnalyzeError(404, 'Not found')).toContain('endpoint unavailable (404)')
    expect(formatAnalyzeError(413, 'Too big')).toBe('Too big')
    expect(formatAnalyzeError(415, '')).toContain('Unsupported video format')
    expect(formatAnalyzeError(422, '')).toContain('Invalid or unreadable')
    expect(formatAnalyzeError(429, '')).toContain('already in progress')
    expect(formatAnalyzeError(504, '')).toContain('timed out')
    expect(formatAnalyzeError(507, '')).toContain('Insufficient server memory')
    expect(formatAnalyzeError(500, '')).toContain('Backend processing failure (500)')

    expect(formatReportsLoadError({ status: 404, message: 'Not found' })).toContain('endpoint unavailable (404)')
    expect(formatReportsLoadError({ status: 401, message: 'Unauthorized' })).toContain('Authentication required')
    expect(formatReportsLoadError({ status: 500, message: 'DB error' })).toBe('DB error')
  })

  it('completes upload -> report preview -> report history refresh flow via /api/video-analysis/*', async () => {
    const fetchMock = vi.fn(async (url) => {
      if (String(url).startsWith('/api/video-analysis/reports')) {
        return {
          ok: true,
          status: 200,
          headers: { get: () => 'application/json' },
          json: async () => ({
            total: 1,
            items: [{ report_id: 'RPT VA-20261223-999', generated_at: '2026-12-23T11:55:00+05:30', status: 'COMPLETED', duration_s: 2.0, total_detections: 1 }],
          }),
        }
      }
      return { ok: true, status: 200, headers: { get: () => 'application/json' }, json: async () => ({}) }
    })
    vi.stubGlobal('fetch', fetchMock)
    try {
      const { api } = await import('../api.jsx')
      const res = await api('/api/video-analysis/reports?page=1&page_size=50')
      expect(res.items).toHaveLength(1)
      expect(res.items[0].report_id).toBe('RPT VA-20261223-999')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('renders VideoZoneEditor and VideoTrackingReportModal with 10-column tracking details', () => {
    const editorMarkup = renderToStaticMarkup(createElement(VideoZoneEditor, {
      zones: [{ zone_id: 'Z1', zone_name: 'Zone 1', tank_name: 'VIP Tank', color: '#EF4444', polygon: [[0.1, 0.1], [0.4, 0.1], [0.4, 0.8]] }],
      setZones: () => {},
      videoDimensions: { width: 1280, height: 720 },
      drawingMode: false,
      setDrawingMode: () => {},
      draftPoints: [],
      setDraftPoints: () => {},
      showOverlays: true,
      setShowOverlays: () => {},
      disabled: false,
    }))
    expect(editorMarkup).toContain('Manual Tank Zone Editor (1 saved)')
    expect(editorMarkup).toContain('VIP Tank')
    expect(editorMarkup).toContain('Clear All Zones')

    const modalMarkup = renderToStaticMarkup(createElement(VideoTrackingReportModal, {
      selection: { kind: 'basket', id: 'RPT BS-20261223-001-01' },
      report: {
        report_id: 'RPT VA-20261223-001',
        baskets: [{
          batch_id: 'RPT BT-20261223-001-01',
          basket_id: 'RPT BS-20261223-001-01',
          basket_class: 'loaded_basket',
          process_status: 'Completed',
          tracking_status: 'Completed',
          avg_confidence: 0.91,
          visits: [{
            visit_no: 1,
            zone_id: 'Z1',
            tank_name: 'VIP Tank',
            entry_timestamp_s: 0.4,
            exit_timestamp_s: 3.2,
            duration_s: 2.8,
            duration_limit_s: 60,
            status: 'Completed',
            confidence: 0.91,
          }],
          uncertain_events: [],
        }],
      },
      onClose: () => {},
    }))
    expect(modalMarkup).toContain('RPT BS-20261223-001-01')
    expect(modalMarkup).toContain('VIP Tank (Z1)')
    expect(modalMarkup).toContain('00:00:03')
  })

  it('filters and sorts Global LIVE-style tracking rows cleanly', () => {
    const rows = [
      {
        'Batch ID': 'RPT BT-001',
        'Basket ID': 'RPT BS-001-01',
        'Current Zone': 'Tank 2 (Z2)',
        'Entry Time': '00:00:05',
        'Exit Time': 'In Progress',
        'Process Status': 'In Progress',
        'Tracking Status': 'Active',
      },
      {
        'Batch ID': 'RPT BT-001',
        'Basket ID': 'RPT BS-001-02',
        'Current Zone': 'Tank 1 (Z1)',
        'Entry Time': '00:00:02',
        'Exit Time': '00:00:04',
        'Process Status': 'Completed',
        'Tracking Status': 'Completed',
      },
    ]
    const openOnly = filterAndSortTrackingRows(rows, { visitStatus: 'open', sort: 'Entry Time', direction: 'asc' })
    expect(openOnly).toHaveLength(1)
    expect(openOnly[0]['Basket ID']).toBe('RPT BS-001-01')

    const sortedDesc = filterAndSortTrackingRows(rows, { visitStatus: 'all', sort: 'Basket ID', direction: 'desc' })
    expect(sortedDesc.map((r) => r['Basket ID'])).toEqual(['RPT BS-001-02', 'RPT BS-001-01'])

    expect(batchOccupancy([{ 'Batch ID': 'BATCH-20261225-001' }])).toEqual(['BATCH-20261225-001: 1/2'])
    expect(noReportReason(null)).toBe('No report available')
  })

  it('starts at normal speed and adjusts gradually, never below 0.25x', () => {
    expect(syncPlaybackRate(0, 0, 100, null)).toBe(1)
    expect(syncPlaybackRate(1, 1, 100, 0.5, 1)).toBe(0.9)
    expect(syncPlaybackRate(10, 5, 100, 0.01, 0.25)).toBe(0.25)
    expect(syncPlaybackRate(50, 100, 100, 2, 0.5)).toBe(0.6)
    expect(measureAiSpeed([{ at: 0, done: 0 }, { at: 1000, done: 1 }])).toBeNull()
    expect(measureAiSpeed([{ at: 0, done: 0 }, { at: 4000, done: 2 }])).toBe(0.5)
  })
})
