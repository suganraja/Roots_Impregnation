/* Notification Center: All / Unread / Read, severity + category filters, mark read, preferences. Non-anomaly real events only. */
import { useEffect, useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { api, useLive, usePoll } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { Empty, Loading, PageHeader, Pill, SEVERITY_CLASS, qs, useToast } from '../components/common.jsx'
import { formatIST } from '../time.js'

export default function Notifications() {
  const [toast, show] = useToast()
  const [searchParams] = useSearchParams()
  const location = useLocation()
  const liveCtx = useLive()
  const initialSeverity = searchParams.get('severity') || location.state?.severity || ''
  const selectedAlertId = searchParams.get('alertId') || location.state?.selectedAlertKey || ''
  const [tab, setTab] = useState('all')
  const [severity, setSeverity] = useState(initialSeverity)
  const [category, setCategory] = useState('')
  const [search, setSearch] = useState('')

  useEffect(() => {
    const nextSev = searchParams.get('severity') || location.state?.severity || ''
    setSeverity(nextSev)
  }, [searchParams, location.state])
  const [pref, setPref] = useState(null)
  const [prefError, setPrefError] = useState(null)
  const [prefReload, setPrefReload] = useState(0)
  const notificationQuery = qs({ status: tab, severity, category, limit: 100 })
  const [data, error, refreshNotifications] = usePoll(
    signal => api(`/api/notifications?${notificationQuery}`, { signal }),
    15000,
    [notificationQuery],
    `notifications:list:${notificationQuery}`,
  )
  useEffect(() => {
    if (!liveCtx?.subscribe) return undefined
    const unsubs = [
      liveCtx.subscribe('global_live_event', () => refreshNotifications()),
    ]
    return () => unsubs.forEach((fn) => typeof fn === 'function' && fn())
  }, [liveCtx, refreshNotifications])

  useEffect(() => {
    let alive = true
    api('/api/notifications/preferences')
      .then((data) => alive && (setPref(data), setPrefError(null)))
      .catch((e) => alive && setPrefError(e.message))
    return () => { alive = false }
  }, [prefReload])

  const markRead = async (id) => { try { await api(`/api/notifications/${id}/read`, { method: 'POST' }); refreshNotifications() } catch (e) { show('error', e.message) } }
  const markAll = async () => { try { const r = await api('/api/notifications/read-all', { method: 'POST' }); show('ok', `${r.marked} marked as read`); refreshNotifications() } catch (e) { show('error', e.message) } }
  const savePref = async (next) => {
    setPref(next)
    try { await api('/api/notifications/preferences', { method: 'PUT', json: { muted_categories: next.muted_categories, min_severity: next.min_severity } }); refreshNotifications() }
    catch (e) { show('error', e.message) }
  }
  const toggleCat = (c) => savePref({ ...pref, muted_categories: pref.muted_categories.includes(c) ? pref.muted_categories.filter((x) => x !== c) : [...pref.muted_categories, c] })

  return (
    <div className="space-y-5">
      {toast}
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / NOTIFICATIONS" title="Notification Center"
        subtitle="Created from real review items, process alerts and system events. Read and acknowledgment status is kept per user; this does not resolve a factory incident.">
        <button type="button" className="btn btn-ghost" onClick={markAll} disabled={!data?.unread_count}>Acknowledge all for this user</button>
      </PageHeader>
      {error && <Banner kind="error">{error}{!data && <> <button type="button" className="btn btn-ghost !py-1" onClick={refreshNotifications}>Retry</button></>}</Banner>}
      {prefError && <Banner kind="error">Could not load notification preferences: {prefError} <button type="button" className="btn btn-ghost !py-1" onClick={() => setPrefReload(value => value + 1)}>Retry</button></Banner>}

      <section className="card flex flex-wrap items-end gap-3 p-4">
        <div className="flex gap-1" role="tablist">{['all', 'unread', 'read'].map((t) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} className={`btn ${tab === t ? 'btn-primary' : 'btn-ghost'} capitalize`} onClick={() => setTab(t)}>
            {t}{t === 'unread' && data ? ` (${data.unread_count})` : ''}</button>))}</div>
        <div><label className="label" htmlFor="n-sev">Severity</label>
          <select id="n-sev" className="input" value={severity} onChange={(e) => setSeverity(e.target.value)}><option value="">All</option><option>INFO</option><option>WARNING</option><option>CRITICAL</option></select></div>
        <div><label className="label" htmlFor="n-cat">Category</label>
          <select id="n-cat" className="input" value={category} onChange={(e) => setCategory(e.target.value)}><option value="">All</option>{(pref?.categories || []).filter((c) => c !== 'ANOMALY').map((c) => <option key={c}>{c}</option>)}</select></div>
        <div className="min-w-[200px] flex-1"><label className="label" htmlFor="n-search">Search</label>
          <input id="n-search" type="search" className="input w-full" placeholder="Search title, message, category..." value={search} onChange={(e) => setSearch(e.target.value)} /></div>
      </section>

      <section className="card overflow-hidden">
        {!data ? error ? <Empty text="Notifications could not be loaded." /> : <Loading /> : (() => {
          const term = search.trim().toLowerCase()
          const items = term
            ? data.items.filter((n) => [n.title, n.message, n.category, n.severity].some((v) => String(v || '').toLowerCase().includes(term)))
            : data.items
          return items.length === 0 ? <Empty text="No notifications." /> : (
          <ul className="divide-y">{items.map((n) => {
            const isSelected = Boolean(selectedAlertId) && (String(n.id) === String(selectedAlertId) || String(n.title || '').includes(selectedAlertId) || String(n.message || '').includes(selectedAlertId))
            return (
            <li key={n.id} className={`flex items-start gap-3 p-4 ${isSelected ? 'bg-[#FFF1E5] ring-2 ring-inset ring-[#F47700]' : n.read ? 'opacity-60' : 'bg-blue-50/40'}`}>
              <Pill cls={SEVERITY_CLASS[n.severity]}>{n.severity}</Pill>
              <div className="min-w-0 flex-1"><div className="font-medium">{n.title}</div>
                {n.message && <div className="text-sm text-slate-600">{n.message}</div>}
                <div className="mt-1 text-xs text-slate-400">{n.category} - {formatIST(n.created_at)}{n.link && <> - <Link className="text-blue-600 underline" to={n.link}>Open</Link></>}</div></div>
              {!n.read && <button type="button" className="btn btn-ghost !py-1" onClick={() => markRead(n.id)}>Acknowledge</button>}
            </li>)})}</ul>)
        })()}
      </section>

      {pref && (
        <section className="card space-y-3 p-4">
          <h2 className="font-semibold">My preferences</h2>
          <div className="flex flex-wrap items-center gap-4 text-sm">
            {pref.categories.filter((c) => c !== 'ANOMALY').map((c) => <label key={c} className="flex items-center gap-2"><input type="checkbox" checked={!pref.muted_categories.includes(c)} onChange={() => toggleCat(c)} />Show {c}</label>)}
            <label className="flex items-center gap-2">Minimum severity
              <select className="input" value={pref.min_severity} onChange={(e) => savePref({ ...pref, min_severity: e.target.value })}>{pref.severities.map((s) => <option key={s}>{s}</option>)}</select></label>
          </div>
        </section>)}
    </div>
  )
}
