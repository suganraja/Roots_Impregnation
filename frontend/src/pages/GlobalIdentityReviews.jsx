import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Check, CheckCircle2, RefreshCw, ShieldAlert, X } from 'lucide-react'
import { api, fmtDur, useAuth } from '../api.jsx'
import { PageHeader } from '../components/common.jsx'
import { formatIST } from '../time.js'

const IDENTITY_REVIEW_URL = '/api/global-live/runtime/identity-reviews'
const Z1_OCCUPANTS_URL = '/api/global-live/runtime/z1-occupants'
const RECONCILE_URL = (basketId) =>
  `/api/global-live/runtime/baskets/${encodeURIComponent(basketId)}/reconcile-absent`

export default function GlobalIdentityReviews() {
  const { user } = useAuth()
  const [reviews, setReviews] = useState([])
  const [z1Occupants, setZ1Occupants] = useState([])
  const [selected, setSelected] = useState({})
  const [status, setStatus] = useState('PENDING')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')

  // Reconcile Absent modal state
  const [reconcileTarget, setReconcileTarget] = useState(null)
  const [physicalVerified, setPhysicalVerified] = useState(false)
  const [ackNoAutoExit, setAckNoAutoExit] = useState(false)
  const [reason, setReason] = useState('')
  const [reconcileError, setReconcileError] = useState('')
  const [reconciling, setReconciling] = useState(false)

  const canResolve = ['ADMIN', 'SUPER_ADMIN'].includes(user?.role)

  const loadAll = useCallback(async (signal) => {
    setLoading(true)
    setError('')
    try {
      const [rows, occRes] = await Promise.all([
        api(`${IDENTITY_REVIEW_URL}?status=${encodeURIComponent(status)}`, { method: 'GET', signal, timeoutMs: 12000 }),
        api(Z1_OCCUPANTS_URL, { method: 'GET', signal, timeoutMs: 12000 }).catch(() => ({ items: [] })),
      ])
      if (!Array.isArray(rows)) {
        throw new Error('Identity review response was not a list')
      }
      setReviews(rows)
      setZ1Occupants(Array.isArray(occRes?.items) ? occRes.items : [])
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
    loadAll(controller.signal)
    return () => controller.abort()
  }, [loadAll])

  async function resolveReview(review, action) {
    const reviewKey = `${review.id}:${action}`
    setBusy(reviewKey)
    setError('')
    setSuccess('')
    try {
      const endpoint = action === 'confirm'
        ? `${IDENTITY_REVIEW_URL}/${review.id}/confirm`
        : `${IDENTITY_REVIEW_URL}/${review.id}/reject`
      await api(endpoint, action === 'confirm'
        ? { json: { basket_id: selected[review.id] }, timeoutMs: 12000 }
        : { method: 'POST', timeoutMs: 12000 })
      setSuccess(`Review #${review.id} ${action === 'confirm' ? 'confirmed' : 'rejected'}.`)
      await loadAll()
    } catch (requestError) {
      setError(requestError?.message || 'Unable to resolve identity review')
    } finally {
      setBusy('')
    }
  }

  function openReconcileModal(occ) {
    setReconcileTarget(occ)
    setPhysicalVerified(false)
    setAckNoAutoExit(false)
    setReason('')
    setReconcileError('')
  }

  function closeReconcileModal() {
    if (reconciling) return
    setReconcileTarget(null)
    setReconcileError('')
  }

  async function submitReconcile(event) {
    event.preventDefault()
    if (!reconcileTarget) return
    const trimmed = reason.trim()
    if (!physicalVerified || !ackNoAutoExit || trimmed.length < 15) {
      setReconcileError('Confirm both checkboxes and enter at least 15 characters for the operator reason.')
      return
    }
    setReconciling(true)
    setReconcileError('')
    setError('')
    setSuccess('')
    try {
      const res = await api(RECONCILE_URL(reconcileTarget.basket_id), {
        json: {
          basket_id: reconcileTarget.basket_id,
          zone_id: reconcileTarget.zone_id || 'Z1',
          physical_verification: true,
          acknowledge_no_auto_exit: true,
          reason: trimmed,
        },
        timeoutMs: 12000,
      })
      setSuccess(`Basket ${res.basket_id} safely marked RECONCILED_ABSENT (no physical exit or batch completion generated).`)
      setReconcileTarget(null)
      await loadAll()
    } catch (requestError) {
      setReconcileError(requestError?.message || 'Unable to reconcile basket absent')
    } finally {
      setReconciling(false)
    }
  }

  const canSubmitReconcile = physicalVerified && ackNoAutoExit && reason.trim().length >= 15 && !reconciling

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="IDENTITY"
        title="Global Identity Reviews"
        subtitle="Resolve uncertain camera-to-basket associations and safely reconcile verified absent Z1 baskets without deleting records."
      >
        <label htmlFor="identity-review-status" className="sr-only">Review status</label>
        <select
          id="identity-review-status"
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900"
          value={status}
          onChange={event => setStatus(event.target.value)}
        >
          <option value="PENDING">Pending</option>
          <option value="CONFIRMED">Confirmed</option>
          <option value="REJECTED">Rejected</option>
        </select>
        <button
          type="button"
          className="btn btn-ghost text-xs"
          onClick={() => loadAll()}
          disabled={loading}
        >
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
          Refresh
        </button>
      </PageHeader>

      {success && (
        <div role="status" className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
          <CheckCircle2 size={17} />
          <span>{success}</span>
        </div>
      )}

      {error && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          <span className="flex items-center gap-2"><AlertTriangle size={17} />{error}</span>
          <button type="button" className="underline" onClick={() => loadAll()}>
            Retry
          </button>
        </div>
      )}

      {/* Z1 Active Occupants — Visual Identity & LIFO Review (2/2 Capacity Protected) */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <ShieldAlert size={16} className="text-[#EA580C]" />
              Z1 Active Occupants ({z1Occupants.length}/2)
            </h2>
            <p className="text-xs text-slate-500">
              LIFO rule: Slot 1 entered first. Slot 2 entered second. Slot 2 must exit before Slot 1. No manual LIFO override or auto-confirmation.
            </p>
          </div>
        </div>
        {z1Occupants.length === 0 ? (
          <p className="text-xs text-slate-500">No active baskets currently occupying Z1.</p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {z1Occupants.map(occ => {
              const latestEv = Array.isArray(occ.evidence) ? occ.evidence[0] : null
              const hasImg = Boolean(latestEv?.image_url)
              return (
                <article key={occ.basket_id} className="rounded-xl border border-slate-200 bg-slate-50/50 p-3 space-y-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-sm font-bold text-slate-900">{occ.basket_id}</span>
                        {occ.slot != null && (
                          <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[11px] font-semibold text-slate-800">
                            Slot {occ.slot}
                          </span>
                        )}
                        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                          occ.tracking_status === 'LIFO_HOLD' ? 'bg-red-100 text-red-800'
                            : occ.tracking_status === 'IDENTITY_HOLD' ? 'bg-amber-100 text-amber-800'
                              : 'bg-slate-100 text-slate-700'
                        }`}>{occ.tracking_status}</span>
                        {occ.supervisor_required && (
                          <span className="rounded bg-red-50 border border-red-200 px-1.5 py-0.5 text-[10px] font-semibold text-red-700">
                            Supervisor Required
                          </span>
                        )}
                      </div>
                      <p className="mt-1 font-mono text-[11px] text-slate-600">
                        Batch: {occ.batch_id || '—'} · Cam: {occ.camera_id || '—'} · Track: {occ.local_track_id || '—'}
                      </p>
                    </div>
                    {canResolve && (
                      <button
                        type="button"
                        className="rounded-lg border border-[#FED7AA] bg-[#FFF7ED] px-2.5 py-1 text-xs font-semibold text-[#EA580C] hover:bg-[#FFEDD5]"
                        onClick={() => openReconcileModal(occ)}
                      >
                        Reconcile Absent
                      </button>
                    )}
                  </div>

                  {/* Side-by-side historical evidence image (real saved file ONLY — zero placeholders) */}
                  <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-950/5">
                    {hasImg ? (
                      <a href={latestEv.image_url} target="_blank" rel="noreferrer" className="block">
                        <img
                          src={latestEv.image_url}
                          alt={`${occ.basket_id} ${latestEv.event_type}`}
                          className="aspect-video w-full object-contain bg-slate-950"
                        />
                      </a>
                    ) : (
                      <div className="flex aspect-video w-full items-center justify-center bg-slate-100 px-4 text-center text-xs font-medium text-slate-500">
                        Historical image unavailable.
                      </div>
                    )}
                    <div className="flex flex-wrap justify-between gap-1 border-t border-slate-200 bg-white px-2.5 py-1.5 text-[11px] text-slate-600">
                      <span>{latestEv ? `${latestEv.event_type} · ${latestEv.capture_status}` : 'No evidence record'}</span>
                      <span className="tabular-nums">{latestEv?.captured_at ? formatIST(latestEv.captured_at) : '—'}</span>
                    </div>
                  </div>

                  <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] text-slate-600">
                    <div><dt className="font-semibold text-slate-700">Entry Time</dt><dd className="tabular-nums">{occ.entered_z1_at ? formatIST(occ.entered_z1_at) : '—'}</dd></div>
                    <div><dt className="font-semibold text-slate-700">Last Seen</dt><dd className="tabular-nums">{occ.last_seen_at ? formatIST(occ.last_seen_at) : '—'}</dd></div>
                    <div><dt className="font-semibold text-slate-700">Time in Z1</dt><dd className="tabular-nums">{occ.time_in_z1_s != null ? fmtDur(occ.time_in_z1_s) : '—'}</dd></div>
                    <div><dt className="font-semibold text-slate-700">Z1 Exit Event</dt><dd>{occ.z1_exit_confirmed ? 'Confirmed physical exit' : 'Not exited (exit_at = NULL)'}</dd></div>
                    <div className="col-span-2"><dt className="font-semibold text-slate-700">Pending Reviews</dt><dd className="font-mono">{occ.pending_review_ids?.length ? occ.pending_review_ids.map(id => `#${id}`).join(', ') : 'None'}</dd></div>
                  </dl>

                  {occ.lifo_violation && (
                    <div className="rounded-lg border border-red-200 bg-red-50 px-2.5 py-2 text-[11px] text-red-900">
                      <strong>LIFO Hold (Attempted exit blocked — no physical exit confirmed):</strong>{' '}
                      {occ.lifo_violation.reason || 'Slot 1 attempted exit before Slot 2 exited Z1.'}
                      {occ.lifo_violation.observed_at && (
                        <span className="block font-mono mt-0.5">Violation at: {formatIST(occ.lifo_violation.observed_at)}</span>
                      )}
                    </div>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </section>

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
                      {review.resolution?.action === 'RECONCILED_ABSENT' ? ' (Reconciled Absent)' : ''}
                    </span>
                  )}
                </div>
              </article>
            )
          })}
        </div>
      )}

      {/* Reconcile Absent Modal */}
      {reconcileTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" role="dialog" aria-modal="true" aria-labelledby="reconcile-title">
          <form onSubmit={submitReconcile} className="w-full max-w-lg rounded-xl border border-slate-200 bg-white p-5 shadow-xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 id="reconcile-title" className="text-base font-bold text-slate-900">
                  Reconcile Absent Basket
                </h3>
                <p className="mt-1 text-xs text-slate-500">
                  <span className="font-mono font-semibold text-slate-800">{reconcileTarget.basket_id}</span>
                  {' · '}Zone {reconcileTarget.zone_id || 'Z1'}
                  {' · '}{reconcileTarget.tracking_status}
                </p>
              </div>
              <button type="button" onClick={closeReconcileModal} className="rounded p-1 text-slate-500 hover:bg-slate-100" aria-label="Close">
                <X size={16} />
              </button>
            </div>

            {reconcileTarget.tracking_status === 'LIFO_HOLD' && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900">
                This basket has a LIFO hold. Reconciling it absent preserves the LIFO violation history and does not bypass LIFO rules.
              </div>
            )}

            <label className="flex items-start gap-2 text-xs text-slate-800">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={physicalVerified}
                onChange={event => setPhysicalVerified(event.target.checked)}
                disabled={reconciling}
              />
              <span>I have physically verified that this basket is NOT present in VIP Tank (Z1).</span>
            </label>

            <label className="flex items-start gap-2 text-xs text-slate-800">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={ackNoAutoExit}
                onChange={event => setAckNoAutoExit(event.target.checked)}
                disabled={reconciling}
              />
              <span>This action does not create a physical exit or complete the batch.</span>
            </label>

            <div>
              <label htmlFor="reconcile-reason" className="mb-1 block text-xs font-medium text-slate-700">
                Operator reason (minimum 15 characters)
              </label>
              <textarea
                id="reconcile-reason"
                rows={3}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
                placeholder="Explain why this basket is absent and how it was physically verified..."
                value={reason}
                onChange={event => setReason(event.target.value)}
                disabled={reconciling}
              />
              <p className="mt-1 text-[11px] text-slate-500">{reason.trim().length} / 15 minimum characters</p>
            </div>

            {reconcileError && (
              <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-2.5 text-xs text-red-800">
                {reconcileError}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button type="button" className="btn btn-ghost text-xs" onClick={closeReconcileModal} disabled={reconciling}>
                Cancel
              </button>
              <button
                type="submit"
                className="rounded-lg bg-[#EA580C] px-3 py-2 text-xs font-semibold text-white hover:bg-[#C2410C] disabled:opacity-50"
                disabled={!canSubmitReconcile}
              >
                {reconciling ? 'Reconciling…' : 'Confirm Reconcile Absent'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
