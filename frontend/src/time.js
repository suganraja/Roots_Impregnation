const PROJECT_TIME_ZONE = 'Asia/Kolkata'

export function parseTimestamp(value) {
  if (value == null || value === '') return null
  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value
  }
  const raw = String(value).trim()
  if (!raw) return null
  // Handle already-formatted DD-MM-YYYY HH:MM:SS (Asia/Kolkata) safely if passed back
  const dmyMatch = raw.match(/^(\d{2})-(\d{2})-(\d{4})(?:\s+(\d{2}):(\d{2}):(\d{2}))?$/)
  if (dmyMatch) {
    const [, dd, mm, yyyy, hh = '00', mi = '00', ss = '00'] = dmyMatch
    const iso = `${yyyy}-${mm}-${dd}T${hh}:${mi}:${ss}+05:30`
    const parsed = new Date(iso)
    return Number.isNaN(parsed.getTime()) ? null : parsed
  }
  // Naive ISO or "YYYY-MM-DD HH:MM:SS" from SQLite utc_now() is stored as UTC
  let normalized = raw.includes(' ') && !raw.includes('T') ? raw.replace(' ', 'T') : raw
  const hasOffset = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized)
  if (normalized.includes('T') && !hasOffset) {
    normalized = `${normalized}Z`
  }
  const date = new Date(normalized)
  return Number.isNaN(date.getTime()) ? null : date
}

function getISTParts(value) {
  const date = parseTimestamp(value)
  if (!date) return null
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: PROJECT_TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(date)
  return Object.fromEntries(parts.map(part => [part.type, part.value]))
}

export function formatTime(value) {
  const v = getISTParts(value)
  if (!v) return '—'
  return `${v.hour}:${v.minute}:${v.second}`
}

export function formatDate(value) {
  const v = getISTParts(value)
  if (!v) return '—'
  return `${v.day}-${v.month}-${v.year}`
}

export function formatDateTime(value) {
  const v = getISTParts(value)
  if (!v) return '—'
  return `${v.day}-${v.month}-${v.year} ${v.hour}:${v.minute}:${v.second}`
}

export function getCurrentProjectTime() {
  return formatTime(new Date())
}

// Backward-compatible aliases so all existing pages adopt the standard format
export const formatIST = formatDateTime
export const formatISTDate = formatDate
export const formatISTTime = formatTime

export function getISTDateInputValue(date = new Date()) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: PROJECT_TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(date)
  const values = Object.fromEntries(parts.map(part => [part.type, part.value]))
  return `${values.year}-${values.month}-${values.day}`
}
