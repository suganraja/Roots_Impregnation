import { describe, expect, it } from 'vitest'
import {
  GLOBAL_LIVE_REPORT_COLUMNS,
  normalizeGlobalLiveReport,
} from './globalLiveReport.js'

describe('Global LIVE report contract', () => {
  it('accepts and preserves the exact required column order', () => {
    const rows = [{ 'Basket ID': 'BASKET-001' }]
    expect(normalizeGlobalLiveReport({
      columns: [...GLOBAL_LIVE_REPORT_COLUMNS],
      rows,
    })).toEqual({ columns: GLOBAL_LIVE_REPORT_COLUMNS, rows })
  })

  it('rejects reordered or incomplete report columns', () => {
    expect(() => normalizeGlobalLiveReport({
      columns: [...GLOBAL_LIVE_REPORT_COLUMNS].reverse(),
      rows: [],
    })).toThrow(/11-column format/)
    expect(() => normalizeGlobalLiveReport({ columns: [], rows: [] }))
      .toThrow(/11-column format/)
  })
})
