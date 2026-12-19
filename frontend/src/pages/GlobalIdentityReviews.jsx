import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Check, RefreshCw, ShieldCheck, X } from 'lucide-react'
import { api, useAuth } from '../api.jsx'
import { formatIST } from '../time.js'

const IDENTITY_REVIEW_URL = '/api/global-live/runtime/identity-reviews'

export default function GlobalIdentityReviews() {
  const { user } = useAuth()
  const [reviews, setReviews] = useState([])
  const [selected, setSelected] = useState({})
  const [status, setStatus] = useState('PENDING')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const canResolve = ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)

  const loadReviews = useCallback(async (signal) => {
    setLoading(true)
    setError('')
    try {
      const rows = await api(
        `${IDENTITY_REVIEW_URL}?status=${encodeURIComponent(status)}`,
        { method: 'GET', signal, timeoutMs: 12000 },
      )
      if (!Array.isArray(rows)) {
        throw new Error('Identity review response was not a list')
      }
      setReviews(rows)
      setSelected(previous => Object.fromEntries(
        rows.map(review => [
          review.id,
          review.candidate_basket_ids?.includes(previous[review.id])
            ? previous[review.id]
            : review.candidate_basket_ids?.[0] || '',
        ]),
      ))
    } catch (requestError) {
      if (requestError?.name !== 'AbortError') {
        setError(requestError?.message || 'Unable to load identity reviews')
      }
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [status])

  useEffect(() => {
    const controller = new AbortController()
    loadReviews(controller.signal)
    return () => controller.abort()
  }, [loadReviews])

  async function resolveReview(review, action) {
    const reviewKey = `${review.id}:${action}`
    setBusy(reviewKey)
    setError('')
    try {
      const endpoint = action === 'confirm'
        ? `${IDENTITY_REVIEW_URL}/${review.id}/confirm`
        : `${IDENTITY_REVIEW_URL}/${review.id}/reject`
      await api(endpoint, action === 'confirm'
        ? { json: { basket_id: selected[review.id] }, timeoutMs: 12000 }
        : { method: 'POST', timeoutMs: 12000 })
      await loadReviews()
    } catch (requestError) {
      setError(requestError?.message || 'Unable to resolve identity review')
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="rounded-xl bg-orange-50 p-3 text-orange-700">
            <ShieldCheck size={22} aria-hidden="true" />
          </span>
          <div>
            <h1 className="text-xl font-semibold text-slate-900">Global Identity Reviews</h1>
            <p className="mt-1 text-sm text-slate-500">
              Resolve uncertain camera-to-basket associations without merging basket records.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <label htmlFor="identity-review-status" className="sr-only">Review status</label>
          <select
            id="identity-review-status"
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            value={status}
            onChange={event => setStatus(event.target.value)}
          >
            <option value="PENDING">Pending</option>
            <option value="CONFIRMED">Confirmed</option>
            <option value="REJECTED">Rejected</option>
          </select>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => loadReviews()}
            disabled={loading}
          >
            <RefreshCw size={16} className={loading ? 'animate-spin' : ''} />
            Refresh
          </button>
        </div>
      </header>

      {error && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          <span className="flex items-center gap-2"><AlertTriangle size={17} />{error}</span>
          <button type="button" className="underline" onClick={() => loadReviews()}>
            Retry
          </button>
        </div>
      )}

      {loading && !reviews.length ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Loading identity reviews...
        </div>
      ) : !reviews.length ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          No {status.toLowerCase()} identity reviews.
        </div>
      ) : (
        <div className="space-y-4">
          {reviews.map(review => {
            const candidates = Array.isArray(review.candidate_basket_ids)
              ? review.candidate_basket_ids
              : []
            const isPending = review.status === 'PENDING'
            return (
              <article key={review.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="font-semibold text-slate-900">Review #{review.id}</h2>
                      <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
                        {review.status}
                      </span>
                      <span className="text-xs text-slate-500">{review.review_type}</span>
                    </div>
                    <p className="mt-2 text-sm text-slate-700">{review.reason}</p>
                    <p className="mt-1 text-xs text-slate-500">
                      Camera {review.evidence?.camera_id || '—'} · Zone {review.evidence?.zone_id || '—'} ·
                      Tracker {review.evidence?.tracker || '—'} · Created {formatIST(review.created_at)}
                    </p>
                  </div>
                  {review.resolved_at && (
                    <span className="text-xs text-slate-500">Resolved {formatIST(review.resolved_at)}</span>
                  )}
                </div>

                <div className="mt-4 flex flex-wrap items-end gap-3">
                  {isPending && (
                    <>
                      <div className="min-w-[220px] flex-1">
                        <label htmlFor={`review-candidate-${review.id}`} className="mb-1 block text-xs font-medium text-slate-600">
                          Candidate basket
                        </label>
                        <select
                          id={`review-candidate-${review.id}`}
                          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                          value={selected[review.id] || ''}
                          onChange={event => setSelected(previous => ({
                            ...previous,
                            [review.id]: event.target.value,
                          }))}
                          disabled={!canResolve || !candidates.length || Boolean(busy)}
                        >
                          <option value="">Select a candidate</option>
                          {candidates.map(candidate => (
                            <option key={candidate} value={candidate}>{candidate}</option>
                          ))}
                        </select>
                      </div>
                      {canResolve && (
                        <>
                          <button
                            type="button"
                            className="btn btn-primary"
                            disabled={!selected[review.id] || Boolean(busy)}
                            onClick={() => resolveReview(review, 'confirm')}
                          >
                            <Check size={16} />
                            {busy === `${review.id}:confirm` ? 'Confirming…' : 'Confirm identity'}
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost"
                            disabled={Boolean(busy)}
                            onClick={() => resolveReview(review, 'reject')}
                          >
                            <X size={16} />
                            {busy === `${review.id}:reject` ? 'Rejecting…' : 'Reject'}
                          </button>
                        </>
                      )}
                    </>
                  )}
                  {review.resolution?.basket_id && (
                    <span className="text-sm text-slate-600">
                      Resolved basket: {review.resolution.basket_id}
                    </span>
                  )}
                </div>
              </article>
            )
          })}
        </div>
      )}
    </div>
  )
}