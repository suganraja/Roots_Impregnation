import { useEffect, useMemo, useState } from 'react'
import { api, fmtDur, ZONE_NAMES } from '../api.jsx'
import { formatIST } from '../time.js'
import { Banner, StatusBadge } from '../components/ui.jsx'

function displayDate(value) {
  if (!value) return '—'
  return formatIST(value)
}

export default function Review() {
  const [records, error] = usePollReview()
  const [search, setSearch] = useState('')
  const [selectedId, setSelectedId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [detailError, setDetailError] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)

  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase()
    if (!term) return records

    return records.filter((item) => [
      item.basket_id,
      item.batch_id,
      item.review_reason,
      item.current_zone,
      item.current_zone_name,
      item.tracking,
      item.tracking_id,
    ].some((value) => String(value || '').toLowerCase().includes(term)))
  }, [records, search])

  useEffect(() => {
    if (!selectedId) {
      setDetail(null)
      setDetailError(null)
      return
    }

    let active = true
    setDetailLoading(true)
    setDetailError(null)

    api(`/api/baskets/${encodeURIComponent(selectedId)}`)
      .then((data) => {
        if (active) setDetail(data)
      })
      .catch((err) => {
        if (active) setDetailError(err.message || 'Unable to load basket details.')
      })
      .finally(() => {
        if (active) setDetailLoading(false)
      })

    return () => { active = false }
  }, [selectedId])

  const selected = records.find((item) => item.basket_id === selectedId)

  return (
    <div className="space-y-5">
      <div>
        <div className="page-eyebrow">RCPL INDUSTRIAL MONITOR / QUALITY CONTROL</div>
        <h1 className="page-title">Review &amp; Approval</h1>
        <p className="mt-2 text-sm text-slate-500">
          Review actual basket tracking exceptions and inspect their recorded tank visits.
          This page is read-only.
        </p>
      </div>

      {error && <Banner kind="error">Review Queue API: {error}</Banner>}
      {detailError && <Banner kind="error">Basket details API: {detailError}</Banner>}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        <div className="card p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Needs review</div>
          <div className="mt-1 text-3xl font-bold">{records.length}</div>
        </div>
        <div className="card p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Filtered records</div>
          <div className="mt-1 text-3xl font-bold">{filtered.length}</div>
        </div>
        <div className="card p-4 col-span-2 lg:col-span-1">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Selected basket</div>
          <div className="mt-1 truncate text-lg font-bold">{selected?.basket_id || 'None'}</div>
        </div>
      </div>

      <section className="card space-y-3 p-4">
        <div>
          <label className="label" htmlFor="review-search">Search review records</label>
          <input
            id="review-search"
            className="input w-full"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search basket ID, batch ID, reason, tank or tracking..."
          />
        </div>
        <p className="text-xs text-slate-500">
          Only records whose existing backend status is NEEDS_REVIEW are listed.
        </p>
      </section>

      <section className="card overflow-x-auto">
        <div className="border-b px-4 py-3">
          <h2 className="font-semibold">Review Queue</h2>
          <p className="mt-1 text-xs text-slate-500">
            Select a basket to inspect its recorded process details.
          </p>
        </div>
        <table className="w-full">
          <thead>
            <tr>
              <th>Basket ID</th>
              <th>Batch ID</th>
              <th>Basket No.</th>
              <th>Current tank</th>
              <th>Review reason</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((item) => (
              <tr
                key={item.id}
                className={`cursor-pointer hover:bg-slate-50 ${selectedId === item.basket_id ? 'bg-blue-50' : ''}`}
                onClick={() => setSelectedId(item.basket_id)}
              >
                <td className="whitespace-nowrap font-mono text-xs font-semibold">
                  {item.basket_id || '—'}
                </td>
                <td className="whitespace-nowrap font-mono text-xs">
                  {item.batch_id || '—'}
                </td>
                <td>{item.basket_no ?? '—'}</td>
                <td>{item.current_zone_name || (item.current_zone ? ZONE_NAMES[item.current_zone] : 'Unknown')}</td>
                <td className="min-w-[260px] max-w-md text-sm">
                  {item.review_reason || 'No review reason recorded'}
                </td>
                <td><StatusBadge status={item.status || 'UNKNOWN'} /></td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td colSpan="6" className="py-6 text-center text-sm text-slate-400">
                  {records.length ? 'No records match this search.' : 'No pending identity reviews.'}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>

      {selectedId && (
        <section className="card space-y-4 p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="font-semibold text-lg">Basket Review Details</h2>
              <p className="mt-1 font-mono text-sm text-slate-500">{selectedId}</p>
            </div>
            {detail?.status && <StatusBadge status={detail.status} />}
          </div>

          {detailLoading && <p className="text-sm text-slate-500">Loading basket details...</p>}

          {detail && (
            <>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <div className="rounded-lg border p-3">
                  <div className="text-xs text-slate-500">Batch ID</div>
                  <div className="mt-1 break-all font-mono text-sm">{detail.batch_id || '—'}</div>
                </div>
                <div className="rounded-lg border p-3">
                  <div className="text-xs text-slate-500">Basket number</div>
                  <div className="mt-1 font-semibold">{detail.basket_no ?? '—'}</div>
                </div>
                <div className="rounded-lg border p-3">
                  <div className="text-xs text-slate-500">Tracking</div>
                  <div className="mt-1 text-sm">{detail.tracking || '—'}</div>
                </div>
                <div className="rounded-lg border p-3">
                  <div className="text-xs text-slate-500">First detected</div>
                  <div className="mt-1 text-sm">{displayDate(detail.first_detected_at)}</div>
                </div>
                <div className="rounded-lg border p-3">
                  <div className="text-xs text-slate-500">Process started</div>
                  <div className="mt-1 text-sm">{displayDate(detail.process_start_at)}</div>
                </div>
                <div className="rounded-lg border p-3">
                  <div className="text-xs text-slate-500">Total duration</div>
                  <div className="mt-1 font-semibold">{fmtDur(detail.total_duration_s)}</div>
                </div>
              </div>

              <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                <div className="text-xs font-semibold uppercase tracking-wide text-amber-800">Recorded review reason</div>
                <p className="mt-1 text-sm text-amber-950">
                  {detail.review_reason || 'No review reason recorded.'}
                </p>
              </div>

              <div>
                <h3 className="mb-2 font-semibold">Tank Visit Timeline</h3>
                <div className="overflow-x-auto rounded-lg border">
                  <table className="w-full">
                    <thead>
                      <tr><th>Tank</th><th>Visit</th><th>Entry</th><th>Exit</th><th>Actual duration</th></tr>
                    </thead>
                    <tbody>
                      {(detail.visits || []).map((visit, index) => (
                        <tr key={`${visit.zone_id}-${visit.visit_no}-${index}`}>
                          <td>{visit.zone_name || ZONE_NAMES[visit.zone_id] || visit.zone_id || '—'}</td>
                          <td>{visit.visit_no ?? '—'}</td>
                          <td className="whitespace-nowrap font-mono text-xs">{displayDate(visit.entry_at)}</td>
                          <td className="whitespace-nowrap font-mono text-xs">
                            {visit.exit_at ? displayDate(visit.exit_at) : visit.running ? 'In tank' : '—'}
                          </td>
                          <td className="font-mono">{fmtDur(visit.actual_s)}</td>
                        </tr>
                      ))}
                      {(!detail.visits || detail.visits.length === 0) && (
                        <tr><td colSpan="5" className="py-5 text-center text-sm text-slate-400">No tank visits recorded.</td></tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              <div>
                <h3 className="mb-2 font-semibold">Recorded Events</h3>
                <div className="space-y-2">
                  {(detail.events || []).map((event) => (
                    <div key={event.id} className="rounded-lg border p-3">
                      <div className="flex flex-wrap justify-between gap-2">
                        <span className="text-sm font-semibold">{event.type || 'Event'}</span>
                        <span className="text-xs text-slate-500">{displayDate(event.at)}</span>
                      </div>
                      <p className="mt-1 text-sm text-slate-600">{event.detail || '—'}</p>
                    </div>
                  ))}
                  {(!detail.events || detail.events.length === 0) && (
                    <p className="text-sm text-slate-400">No additional events recorded.</p>
                  )}
                </div>
              </div>
            </>
          )}
        </section>
      )}

      <p className="text-xs text-slate-500">
        Read-only mode: no approval, rejection, batch status change, or database write is performed.
      </p>
    </div>
  )
}

// Keep polling behaviour consistent with the other operational pages.
function usePollReview() {
  const [records, setRecords] = useState([])
  const [error, setError] = useState(null)

  useEffect(() => {
    let active = true

    const load = async () => {
      try {
        const data = await api('/api/batches?status=NEEDS_REVIEW')
        if (active) {
          setRecords(Array.isArray(data) ? data : [])
          setError(null)
        }
      } catch (err) {
        if (active) setError(err.message || 'Unable to load review queue.')
      }
    }

    load()
    const timer = setInterval(load, 10000)

    return () => {
      active = false
      clearInterval(timer)
    }
  }, [])

  return [records, error]
}
