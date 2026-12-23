import { describe, expect, it } from 'vitest'
import {
  formatDate,
  formatDateTime,
  formatIST,
  formatISTDate,
  formatISTTime,
  formatTime,
  getCurrentProjectTime,
  parseTimestamp,
} from './time.js'

describe('Centralized Asia/Kolkata date & time formatting', () => {
  it('converts UTC Z timestamps to Asia/Kolkata HH:MM:SS and DD-MM-YYYY', () => {
    expect(formatTime('2026-12-23T03:44:35Z')).toBe('09:14:35')
    expect(formatDate('2026-12-23T03:44:35Z')).toBe('23-12-2026')
    expect(formatDateTime('2026-12-23T03:44:35Z')).toBe('23-12-2026 09:14:35')
  })

  it('handles explicit +05:30 timestamps without double conversion', () => {
    expect(formatTime('2026-12-23T09:14:35+05:30')).toBe('09:14:35')
    expect(formatDateTime('2026-12-23T09:14:35+05:30')).toBe('23-12-2026 09:14:35')
  })

  it('excludes milliseconds, AM/PM, IST, UTC, and offset suffixes', () => {
    const out = formatDateTime('2026-12-23T09:14:35.234+05:30')
    expect(out).toBe('23-12-2026 09:14:35')
    expect(out).not.toMatch(/IST|UTC|AM|PM|\.\d+|\+05:30/i)
    expect(formatIST('2026-12-23T09:14:35.234+05:30')).toBe('23-12-2026 09:14:35')
    expect(formatISTTime('2026-12-23T09:14:35.234+05:30')).toBe('09:14:35')
    expect(formatISTDate('2026-12-23T09:14:35.234+05:30')).toBe('23-12-2026')
  })

  it('distinguishes morning 09:00:00 and night 21:00:00 in 24-hour format and handles rollover', () => {
    expect(formatTime('2026-12-23T03:30:00Z')).toBe('09:00:00')
    expect(formatTime('2026-12-23T15:30:00Z')).toBe('21:00:00')
    expect(formatDateTime('2026-12-22T18:30:05Z')).toBe('23-12-2026 00:00:05')
    expect(formatTime('2026-12-23T18:29:58Z')).toBe('23:59:58')
  })

  it('handles naive UTC timestamps and invalid/null values safely', () => {
    expect(formatDateTime('2026-12-23 03:44:35')).toBe('23-12-2026 09:14:35')
    expect(parseTimestamp(null)).toBeNull()
    expect(parseTimestamp('not-a-date')).toBeNull()
    expect(formatTime(null)).toBe('—')
    expect(formatDate('')).toBe('—')
    expect(formatDateTime('invalid')).toBe('—')
    expect(getCurrentProjectTime()).toMatch(/^\d{2}:\d{2}:\d{2}$/)
  })
})
