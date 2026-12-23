import { ZONE_COLORS, fmtDur } from '../api.jsx'
import { formatDateTime, formatTime } from '../time.js'
import { StatusBadge } from './ui.jsx'

/**
 * THE report table - one format everywhere (live analysis, Batches page, Dashboard):
 *   Batch ID | Basket ID | Zone name | Entry time | Exit time | Actual time | Total Duration | Tracking | Status
 * `rows` come from the backend (/api/report or the live session `rows`), one row per basket per tank visit.
 * Batch ID = BATCH-… (baskets processed together). Basket ID = RCPL-… (one physical basket, same in every tank).
 */
const hm = (t) => formatTime(t)

export default function ReportTable({ rows = [], empty = 'No records yet.', onRowClick, onBatchIdClick }) {
  let prevBatch = null, prevBasket = null
  return (
    <div className="card overflow-x-auto">
      <style>{`
  #rcpl-report-table {
    width: 100%;
    min-width: 1230px;
    table-layout: fixed;
    border-collapse: collapse;
  }
  #rcpl-report-table th {
    font-family: Arial, sans-serif !important;
    font-size: 14px !important;
    font-weight: 700;
    line-height: 1.4;
    padding: 14px 12px;
    text-align: left;
    white-space: normal;
    overflow-wrap: anywhere;
    vertical-align: middle;
  }
  #rcpl-report-table td {
    font-family: Arial, sans-serif !important;
    font-size: 14px !important;
    line-height: 1.5;
    padding: 13px 12px;
    vertical-align: middle;
    overflow-wrap: anywhere;
  }
  #rcpl-report-table th:nth-child(4),
  #rcpl-report-table th:nth-child(5),
  #rcpl-report-table td:nth-child(4),
  #rcpl-report-table td:nth-child(5) {
    white-space: nowrap;
  }
  #rcpl-report-table td:nth-child(6),
  #rcpl-report-table td:nth-child(7) {
    white-space: nowrap;
  }
`}</style>
      <table id="rcpl-report-table" className="w-full">
        <colgroup>
          <col style={{ width: '180px' }} />
          <col style={{ width: '160px' }} />
          <col style={{ width: '150px' }} />
          <col style={{ width: '125px' }} />
          <col style={{ width: '125px' }} />
          <col style={{ width: '120px' }} />
          <col style={{ width: '130px' }} />
          <col style={{ width: '130px' }} />
          <col style={{ width: '110px' }} />
        </colgroup>
        <thead>
          <tr>
            <th>Batch ID</th><th>Basket ID</th><th>Zone name</th><th>Entry time</th><th>Exit time</th>
            <th>Actual time</th><th>Total Duration</th><th>Tracking</th><th>Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan="9" className="text-slate-500 text-center py-6">{empty}</td></tr>}
          {rows.map((r) => {
            const sameBatch = r.batch_id === prevBatch
            const sameBasket = sameBatch && r.basket_id === prevBasket
            prevBatch = r.batch_id; prevBasket = r.basket_id
            return (
              <tr key={`${r.basket_id}-${r.zone_id}-${r.visit_no}`} onClick={onRowClick ? () => onRowClick(r) : undefined}
                className={`${sameBasket ? '' : 'border-t-2 border-slate-200'} ${onRowClick ? 'cursor-pointer hover:bg-slate-50' : ''}`}>
                <td className={`font-semibold ${sameBatch ? 'text-slate-300' : ''}`}>
                  {r.batch_id && onBatchIdClick ? (
                    <button
                      type="button"
                      className={`rt-batch-id-button ${sameBatch ? 'is-repeat' : ''}`}
                      title={`Open report for ${r.batch_id}`}
                      onClick={(event) => {
                        event.stopPropagation()
                        onBatchIdClick(r)
                      }}
                    >
                      {r.batch_id}
                    </button>
                  ) : (r.batch_id || '?')}
                </td>
                <td className={`font-semibold ${sameBasket ? 'text-slate-300' : ''}`}>{r.basket_id}</td>
                <td>{r.zone_id
                  ? <span className="inline-flex items-center gap-2 text-[15px] leading-6"><span className="w-2.5 h-2.5 rounded-full" style={{ background: ZONE_COLORS[r.zone_id] || '#64748b' }} />{r.zone_name}</span>
                  : <span className="text-slate-400">—</span>}</td>
                <td className="whitespace-nowrap" title={r.entry_at ? formatDateTime(r.entry_at) : ''}>{hm(r.entry_at)}</td>
                <td className="whitespace-nowrap" title={r.exit_at ? formatDateTime(r.exit_at) : ''}>{r.exit_at ? hm(r.exit_at) : r.running ? <span className="text-blue-700">in tank</span> : '—'}</td>
                <td className="whitespace-nowrap">{r.running
                  ? <span className="text-blue-700 font-semibold">{fmtDur(r.actual_s)} <span className="inline-block w-1.5 h-1.5 bg-blue-500 rounded-full animate-pulse" /></span>
                  : fmtDur(r.actual_s)}</td>
                <td className="whitespace-nowrap">{fmtDur(r.total_s)}</td>
                <td>{r.tracking.startsWith('hidden') ? <span className="text-amber-600">{r.tracking}</span> : r.tracking}</td>
                <td><StatusBadge status={r.status} /></td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
