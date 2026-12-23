function formatHms(seconds) {
  if (seconds == null) return '—'
  const total = Math.max(0, Math.round(Number(seconds) || 0))
  const hrs = Math.floor(total / 3600)
  const mins = Math.floor((total % 3600) / 60)
  const secs = total % 60
  return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

export default function VideoTrackingReportModal({ selection, report, onClose }) {
  if (!selection || !report) return null

  const { kind, id } = selection
  const baskets = Array.isArray(report.baskets) ? report.baskets : []
  const matchingBaskets = kind === 'batch'
    ? baskets.filter((b) => b.batch_id === id)
    : baskets.filter((b) => b.basket_id === id)

  return (
    <div
      className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      data-testid="video-tracking-detail-modal"
    >
      <div className="bg-white rounded-xl shadow-xl max-w-4xl w-full max-h-[85vh] overflow-y-auto p-5 space-y-4">
        <div className="flex items-start justify-between border-b pb-3">
          <div>
            <div className="text-xs font-semibold uppercase text-slate-500">
              {kind === 'batch' ? 'Batch Movement Details' : 'Basket Movement History'}
            </div>
            <h3 className="text-lg font-bold text-slate-900">{id}</h3>
            <div className="text-xs text-slate-500">Report: {report.report_id}</div>
          </div>
          <button type="button" className="btn btn-ghost !py-1" onClick={onClose}>
            Close
          </button>
        </div>

        {matchingBaskets.length === 0 ? (
          <div className="text-sm text-slate-500">No basket visit records found for {id}.</div>
        ) : (
          matchingBaskets.map((b) => (
            <div key={b.basket_id} className="border border-slate-200 rounded-lg p-3 space-y-2">
              <div className="flex flex-wrap justify-between gap-2 text-sm">
                <div>
                  <strong>Basket:</strong> {b.basket_id} ({b.basket_class}) · <strong>Batch:</strong> {b.batch_id}
                </div>
                <div className="text-xs text-slate-600">
                  Status: {b.process_status} · Tracking: {b.tracking_status} · Avg Conf: {b.avg_confidence ?? '—'}
                </div>
              </div>

              {Array.isArray(b.visits) && b.visits.length > 0 ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs border-collapse">
                    <thead>
                      <tr className="border-b border-slate-200 text-left text-slate-600">
                        <th className="py-1.5 pr-2">Visit #</th>
                        <th className="py-1.5 pr-2">Zone / Tank</th>
                        <th className="py-1.5 pr-2">Entry Time</th>
                        <th className="py-1.5 pr-2">Exit Time</th>
                        <th className="py-1.5 pr-2">Duration</th>
                        <th className="py-1.5 pr-2">Limit</th>
                        <th className="py-1.5 pr-2">Status</th>
                        <th className="py-1.5 pr-2">Conf</th>
                      </tr>
                    </thead>
                    <tbody>
                      {b.visits.map((v) => (
                        <tr key={`${b.basket_id}-${v.visit_no}`} className="border-b border-slate-100">
                          <td className="py-1 pr-2">{v.visit_no}</td>
                          <td className="py-1 pr-2">{v.tank_name} ({v.zone_id})</td>
                          <td className="py-1 pr-2">{formatHms(v.entry_timestamp_s)}</td>
                          <td className="py-1 pr-2">{v.exit_timestamp_s != null ? formatHms(v.exit_timestamp_s) : 'In Progress'}</td>
                          <td className="py-1 pr-2">{v.duration_s != null ? formatHms(v.duration_s) : 'In Progress'}</td>
                          <td className="py-1 pr-2">{v.duration_limit_s != null ? formatHms(v.duration_limit_s) : 'Not Set'}</td>
                          <td className="py-1 pr-2">{v.status}</td>
                          <td className="py-1 pr-2">{v.confidence}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="text-xs text-slate-500">Basket detected without confirmed tank entry.</div>
              )}

              {Array.isArray(b.uncertain_events) && b.uncertain_events.length > 0 && (
                <div className="text-xs text-amber-800 bg-amber-50 p-2 rounded">
                  <strong>Uncertain / Identity Review:</strong>{' '}
                  {b.uncertain_events.map((u) => `${u.reason} (${formatHms(u.video_timestamp_s)})`).join('; ')}
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  )
}
