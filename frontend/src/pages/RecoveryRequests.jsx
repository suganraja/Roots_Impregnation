import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.jsx'
import { PageHeader } from '../components/common.jsx'

const inputClass = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-100"
const buttonClass = "rounded-lg px-4 py-2 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-50"

function formatDate(value) {
  if (!value) return '?'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '?' : date.toLocaleString()
}

export default function RecoveryRequests() {
  const [requests, setRequests] = useState([])
  const [loading, setLoading] = useState(true)
  const [savingId, setSavingId] = useState(null)
  const [notes, setNotes] = useState({})
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const loadRequests = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const result = await api('/api/auth/recovery/requests')
      setRequests(result.requests || [])
    } catch (err) {
      setError(err?.message || 'Unable to load recovery requests.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadRequests()
  }, [loadRequests])

  async function reviewRequest(request, status) {
    const resolutionNote = (notes[request.id] || '').trim()
    if (status === 'REJECTED' && !resolutionNote) {
      setError('Please enter a reason before rejecting a request.')
      return
    }

    setSavingId(request.id)
    setError('')
    setMessage('')

    try {
      const result = await api(`/api/auth/recovery/requests/${request.id}`, {
        method: 'PATCH',
        json: { status, resolution_note: resolutionNote },
      })
      setMessage(result.message || `Request marked ${status}.`)
      await loadRequests()
    } catch (err) {
      setError(err?.message || 'Unable to review this request.')
    } finally {
      setSavingId(null)
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="ACCOUNT SECURITY"
        title="Password Recovery Requests"
        subtitle="Review password recovery requests visible to your account. Verify the person's identity through the company's approved process before taking action."
      >
        <button type="button" className={`${buttonClass} border border-white/20 bg-white/10 text-white hover:bg-white/15`} onClick={loadRequests} disabled={loading}>
          {loading ? 'Refreshing...' : 'Refresh'}
        </button>
      </PageHeader>

      {message && <div role="status" className="rounded-lg border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-800">{message}</div>}
      {error && <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        {loading ? (
          <div className="p-8 text-center text-sm text-slate-500">Loading recovery requests...</div>
        ) : requests.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">No recovery requests found.</div>
        ) : (
          <div className="divide-y divide-slate-200">
            {requests.map((request) => (
              <section key={request.id} className="space-y-4 p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="font-semibold text-slate-900">{request.username}</div>
                    <div className="mt-1 text-xs text-slate-500">Request #{request.id} ? Submitted {formatDate(request.created_at)}</div>
                  </div>
                  <span className={`rounded-full px-3 py-1 text-xs font-bold ${request.status === 'PENDING' ? 'bg-amber-100 text-amber-800' : request.status === 'RESOLVED' ? 'bg-green-100 text-green-800' : 'bg-slate-100 text-slate-700'}`}>
                    {request.status}
                  </span>
                </div>

                {request.status === 'PENDING' ? (
                  <div className="space-y-3">
                    <div>
                      <label className="mb-1 block text-xs font-semibold text-slate-600" htmlFor={`recovery-note-${request.id}`}>
                        Review note {`(required for rejection)`}
                      </label>
                      <textarea
                        id={`recovery-note-${request.id}`}
                        className={inputClass}
                        rows={2}
                        maxLength={500}
                        value={notes[request.id] || ''}
                        onChange={(event) => setNotes((current) => ({ ...current, [request.id]: event.target.value }))}
                        placeholder="Record verification outcome or rejection reason"
                        disabled={savingId === request.id}
                      />
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button type="button" className={`${buttonClass} bg-green-700 text-white hover:bg-green-800`} onClick={() => reviewRequest(request, 'RESOLVED')} disabled={savingId === request.id}>
                        {savingId === request.id ? 'Saving...' : 'Mark Resolved'}
                      </button>
                      <button type="button" className={`${buttonClass} border border-slate-300 bg-white text-slate-700 hover:bg-slate-50`} onClick={() => reviewRequest(request, 'REJECTED')} disabled={savingId === request.id}>
                        Reject Request
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-1 text-sm text-slate-600">
                    <div>Reviewed by: {request.reviewer_username || '?'}</div>
                    <div>Reviewed at: {formatDate(request.reviewed_at)}</div>
                    <div>Review note: {request.resolution_note || '?'}</div>
                  </div>
                )}
              </section>
            ))}
          </div>
        )}
      </div>

      <p className="text-xs leading-5 text-slate-500">
        Marking a request resolved does not change the password. After identity verification, use {`User Management`} (Admin) or {`Admin Management`} (Super Admin) to perform a password reset.
      </p>
    </div>
  )
}
