/* Help & Support: articles + FAQ, raise an issue, support history (answering for Admin / Super Admin). */
import { useCallback, useEffect, useState } from 'react'
import { api, useAuth } from '../api.jsx'
import { formatDateTime } from '../time.js'
import { Banner } from '../components/ui.jsx'
import { Empty, Loading, PageHeader, Pill, useToast } from '../components/common.jsx'
import UserManual from './UserManual.jsx'

const STATUS_CLS = { OPEN: 'bg-blue-100 text-blue-800', IN_PROGRESS: 'bg-amber-100 text-amber-900', RESOLVED: 'bg-green-100 text-green-800', CLOSED: 'bg-slate-200 text-slate-600' }

export default function Help() {
  const { user } = useAuth()
  const [toast, show] = useToast()
  const [content, setContent] = useState(null)
  const [contentError, setContentError] = useState(null)
  const [contentReload, setContentReload] = useState(0)
  const [tickets, setTickets] = useState(null)
  const [ticketsError, setTicketsError] = useState(null)
  const [ticketsReload, setTicketsReload] = useState(0)
  const [form, setForm] = useState({ category: 'GENERAL', subject: '', message: '' })
  const [reply, setReply] = useState({})          // ticket id -> { status, response }
  const [busy, setBusy] = useState(false)
  const [activeTab, setActiveTab] = useState('support')
  const canAnswer = user?.role !== 'USER'

  const loadTickets = useCallback(() => api('/api/help/tickets').then((data) => {
    setTickets(data)
    setTicketsError(null)
  }).catch((e) => setTicketsError(e.message)), [])
  useEffect(() => {
    let alive = true
    setContentError(null)
    api('/api/help/articles')
      .then((data) => alive && setContent(data))
      .catch((e) => alive && setContentError(e.message))
    return () => { alive = false }
  }, [contentReload])
  useEffect(() => { loadTickets() }, [loadTickets, ticketsReload])

  const submit = async (e) => {
    e.preventDefault(); setBusy(true)
    try { await api('/api/help/tickets', { json: form }); show('ok', 'Issue submitted'); setForm({ category: 'GENERAL', subject: '', message: '' }); loadTickets() }
    catch (err) { show('error', err.message) } finally { setBusy(false) }
  }
  const answer = async (t) => {
    const r = reply[t.id] || { status: t.status, response: t.response }
    try { await api(`/api/help/tickets/${t.id}`, { method: 'PATCH', json: r }); show('ok', 'Ticket updated'); loadTickets() }
    catch (err) { show('error', err.message) }
  }

  return (
    <div className="space-y-5">
      {toast}
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / SUPPORT" title="Help & Support" subtitle="Operating guidance, user manual, frequently asked questions and issue tracking.">
        <span className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700">
          Application Version: v1.1.0
        </span>
      </PageHeader>
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3" role="tablist" aria-label="Help sections">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'support'}
          onClick={() => setActiveTab('support')}
          className={`rounded-lg px-4 py-2 text-sm font-semibold transition-colors ${
            activeTab === 'support'
              ? 'bg-[#FC5C02] text-white'
              : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
          }`}
        >
          Help & Support Tickets
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'manual'}
          onClick={() => setActiveTab('manual')}
          className={`rounded-lg px-4 py-2 text-sm font-semibold transition-colors ${
            activeTab === 'manual'
              ? 'bg-[#FC5C02] text-white'
              : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
          }`}
        >
          User Manual
        </button>
      </div>
      {activeTab === 'manual' ? (
        <UserManual embedded />
      ) : (
        <>
      {contentError && <Banner kind="error">Could not load help articles: {contentError} <button type="button" className="btn btn-ghost !py-1" onClick={() => setContentReload(value => value + 1)}>Retry</button></Banner>}
      {ticketsError && <Banner kind="error">Could not load support history: {ticketsError} <button type="button" className="btn btn-ghost !py-1" onClick={() => setTicketsReload(value => value + 1)}>Retry</button></Banner>}
      <div className="grid gap-5 lg:grid-cols-2">
        <section className="card p-4"><h2 className="mb-2 font-semibold">Help articles</h2>
          {!content ? contentError ? <Empty text="Help articles are unavailable." /> : <Loading /> : content.articles.map((a) => (
            <details key={a.id} className="border-b py-2 last:border-0"><summary className="cursor-pointer text-sm font-medium">{a.title}</summary><p className="mt-2 text-sm text-slate-600">{a.body}</p></details>))}</section>
        <section className="card p-4"><h2 className="mb-2 font-semibold">FAQ</h2>
          {!content ? contentError ? <Empty text="FAQ is unavailable." /> : <Loading /> : content.faqs.map((q) => (
            <details key={q.q} className="border-b py-2 last:border-0"><summary className="cursor-pointer text-sm font-medium">{q.q}</summary><p className="mt-2 text-sm text-slate-600">{q.a}</p></details>))}</section>
      </div>

      <form onSubmit={submit} className="card space-y-3 p-4">
        <h2 className="font-semibold">Submit an issue</h2>
        <div className="grid gap-3 sm:grid-cols-3">
          <div><label className="label" htmlFor="t-cat">Category</label>
            <select id="t-cat" className="input w-full" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
              {['GENERAL', 'BUG', 'ACCESS', 'CAMERA', 'MACHINE', 'REPORT'].map((c) => <option key={c}>{c}</option>)}</select></div>
          <div className="sm:col-span-2"><label className="label" htmlFor="t-sub">Subject</label>
            <input id="t-sub" className="input w-full" required minLength={3} maxLength={160} value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} /></div>
        </div>
        <div><label className="label" htmlFor="t-msg">Describe the problem</label>
          <textarea id="t-msg" className="input min-h-[110px] w-full" required minLength={5} maxLength={4000} value={form.message} onChange={(e) => setForm({ ...form, message: e.target.value })} /></div>
        <button className="btn btn-primary" disabled={busy}>Submit issue</button>
      </form>

      <section className="card overflow-hidden"><div className="border-b px-4 py-3"><h2 className="font-semibold">Support history</h2></div>
        {!tickets ? ticketsError ? <Empty text="Support history is unavailable." /> : <Loading /> : tickets.length === 0 ? <Empty text="No issues submitted yet." /> : (
          <ul className="divide-y">{tickets.map((t) => (
            <li key={t.id} className="space-y-2 p-4 text-sm">
              <div className="flex flex-wrap items-center gap-2"><Pill cls={STATUS_CLS[t.status]}>{t.status}</Pill><span className="font-medium">{t.subject}</span>
                <span className="text-xs text-slate-400">#{t.id} - {t.category} - {t.username} - {formatDateTime(t.created_at)}</span></div>
              <p className="whitespace-pre-wrap text-slate-600">{t.message}</p>
              {t.response && <div className="rounded-md bg-slate-50 p-2"><span className="text-xs text-slate-400">Response by {t.responded_by}:</span><div>{t.response}</div></div>}
              {canAnswer && t.username !== user.username && (
                <div className="flex flex-wrap items-end gap-2">
                  <select className="input" value={(reply[t.id] || t).status} onChange={(e) => setReply({ ...reply, [t.id]: { ...(reply[t.id] || { response: t.response }), status: e.target.value } })}>
                    {Object.keys(STATUS_CLS).map((s) => <option key={s}>{s}</option>)}</select>
                  <input className="input min-w-[220px] flex-1" maxLength={2000} placeholder="Response" value={(reply[t.id] || t).response}
                    onChange={(e) => setReply({ ...reply, [t.id]: { ...(reply[t.id] || { status: t.status }), response: e.target.value } })} />
                  <button type="button" className="btn btn-primary" onClick={() => answer(t)}>Update</button>
                </div>)}
            </li>))}</ul>)}
      </section>
        </>
      )}
    </div>
  )
}
