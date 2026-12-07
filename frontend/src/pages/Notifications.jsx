/* Notification Center: All / Unread / Read, severity + category filters, mark read, preferences. Real events only. */
import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, usePoll } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { Empty, Loading, PageHeader, Pill, SEVERITY_CLASS, qs, useToast } from '../components/common.jsx'

export default function Notifications() {
  const [toast, show] = useToast()
  const [tab, setTab] = useState('all')
  const [severity, setSeverity] = useState('')
  const [category, setCategory] = useState('')
  const [data, setData] = useState(null)
  const [pref, setPref] = useState(null)
  const [error, setError] = useState(null)

  const load = useCallback(() => api(`/api/notifications?${qs({ status: tab, severity, category, limit: 100 })}`)
    .then((d) => { setData(d); setError(null) }).catch((e) => setError(e.message)), [tab, severity, category])
  useEffect(() => { load() }, [load])
  usePoll(() => api('/api/notifications/unread-count').then((d) => d), 30000)   // keeps the sync running while the page is open
  useEffect(() => { api('/api/notifications/preferences').then(setPref).catch(() => {}) }, [])

  const markRead = async (id) => { try { await api(`/api/notifications/${id}/read`, { method: 'POST' }); load() } catch (e) { show('error', e.message) } }
  const markAll = async () => { try { const r = await api('/api/notifications/read-all', { method: 'POST' }); show('ok', `${r.marked} marked as read`); load() } catch (e) { show('error', e.message) } }
  const savePref = async (next) => {
    setPref(next)
    try { await api('/api/notifications/preferences', { method: 'PUT', json: { muted_categories: next.muted_categories, min_severity: next.min_severity } }); load() }
    catch (e) { show('error', e.message) }
  }
  const toggleCat = (c) => savePref({ ...pref, muted_categories: pref.muted_categories.includes(c) ? pref.muted_categories.filter((x) => x !== c) : [...pref.muted_categories, c] })

  return (
    <div className="space-y-5">
      {toast}
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / NOTIFICATIONS" title="Notification Center"
        subtitle="Created from real anomalies, review items and system events. Read status is kept per user.">
        <button type="button" className="btn btn-ghost" onClick={markAll} disabled={!data?.unread_count}>Mark all as read</button>
      </PageHeader>
      {error && <Banner kind="error">{error}</Banner>}

      <section className="card flex flex-wrap items-end gap-3 p-4">
        <div className="flex gap-1" role="tablist">{['all', 'unread', 'read'].map((t) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} className={`btn ${tab === t ? 'btn-primary' : 'btn-ghost'} capitalize`} onClick={() => setTab(t)}>
            {t}{t === 'unread' && data ? ` (${data.unread_count})` : ''}</button>))}</div>
        <div><label className="label" htmlFor="n-sev">Severity</label>
          <select id="n-sev" className="input" value={severity} onChange={(e) => setSeverity(e.target.value)}><option value="">All</option><option>INFO</option><option>WARNING</option><option>CRITICAL</option></select></div>
        <div><label className="label" htmlFor="n-cat">Category</label>
          <select id="n-cat" className="input" value={category} onChange={(e) => setCategory(e.target.value)}><option value="">All</option>{(pref?.categories || []).map((c) => <option key={c}>{c}</option>)}</select></div>
      </section>

      <section className="card overflow-hidden">
        {!data ? <Loading /> : data.items.length === 0 ? <Empty text="No notifications." /> : (
          <ul className="divide-y">{data.items.map((n) => (
            <li key={n.id} className={`flex items-start gap-3 p-4 ${n.read ? 'opacity-60' : 'bg-blue-50/40'}`}>
              <Pill cls={SEVERITY_CLASS[n.severity]}>{n.severity}</Pill>
              <div className="min-w-0 flex-1"><div className="font-medium">{n.title}</div>
                {n.message && <div className="text-sm text-slate-600">{n.message}</div>}
                <div className="mt-1 text-xs text-slate-400">{n.category} - {n.created_at}{n.link && <> - <Link className="text-blue-600 underline" to={n.link}>Open</Link></>}</div></div>
              {!n.read && <button type="button" className="btn btn-ghost !py-1" onClick={() => markRead(n.id)}>Mark read</button>}
            </li>))}</ul>)}
      </section>

      {pref && (
        <section className="card space-y-3 p-4">
          <h2 className="font-semibold">My preferences</h2>
          <div className="flex flex-wrap items-center gap-4 text-sm">
            {pref.categories.map((c) => <label key={c} className="flex items-center gap-2"><input type="checkbox" checked={!pref.muted_categories.includes(c)} onChange={() => toggleCat(c)} />Show {c}</label>)}
            <label className="flex items-center gap-2">Minimum severity
              <select className="input" value={pref.min_severity} onChange={(e) => savePref({ ...pref, min_severity: e.target.value })}>{pref.severities.map((s) => <option key={s}>{s}</option>)}</select></label>
          </div>
        </section>)}
    </div>
  )
}
