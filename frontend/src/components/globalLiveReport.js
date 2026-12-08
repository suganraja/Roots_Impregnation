export const GLOBAL_LIVE_REPORT_COLUMNS = [
  'Batch ID',
  'Basket ID',
  'Zone Name',
  'Last Processed Tank',
  'Required Process Complete',
  'Entry',
  'Exit',
  'Actual',
  'Total Duration',
  'Tracking',
  'Status',
]

export function normalizeGlobalLiveReport(report) {
  if (
    !report
    || !Array.isArray(report.columns)
    || report.columns.length !== GLOBAL_LIVE_REPORT_COLUMNS.length
    || report.columns.some((column, index) => column !== GLOBAL_LIVE_REPORT_COLUMNS[index])
    || !Array.isArray(report.rows)
  ) {
    throw new Error('Global LIVE report response does not match the required 11-column format.')
  }
  return { columns: GLOBAL_LIVE_REPORT_COLUMNS, rows: report.rows }
}
