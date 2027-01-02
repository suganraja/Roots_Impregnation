import { useCallback, useEffect, useState } from 'react'
import { Download, FileSpreadsheet, History, RefreshCw, X } from 'lucide-react'
import { api } from '../api.jsx'
import { formatIST } from '../time.js'

const inputCls = 'w-full rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] px-2.5 py-1.5 text-xs text-[#171717] placeholder-[#737373] outline-none transition focus:border-[#F97316]'
const selectCls = 'rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] px-2.5 py-1.5 text-xs text-[#171717] outline-none transition focus:border-[#F97316]'
const primaryBtn = 'inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#F97316] px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-[#EA580C]'
const ghostBtn = 'inline-flex items-center justify-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-[#FFFFFF] px-3 py-1.5 text-xs font-semibold text-[#171717] transition hover:border-[#FED7AA] hover:bg-[#FFF7ED] hover:text-[#EA580C] disabled:opacity-50'

function fmt(val) {
  return val ? formatIST(val) : '—'
}

export default function RoleActivityPanel({ role = 'USER' }) {
  const [mode, setMode] = useState('events') // events | sessions
  const [items, setItems] = useState([])
  const [sessions, setSessions] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  const [q, setQ] = useState('')
  const [username, setUsername] = useState('')
  const [moduleFilter, setModuleFilter] = useState('')
  const [actionType, setActionType] = useState('')
  const [resultFilter, setResultFilter] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [sort, setSort] = useState('newest')
  const [page, setPage] = useState(1)

  const [timeline, setTimeline] = useState(null)
  const [timelineSort, setTimelineSort] = useState('oldest')
  const [timelineLoading, setTimelineLoading] = useState(false)

  const loadEvents = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const p = new URLSearchParams({ page: String(page), page_size: '25', sort })
      if (q.trim()) p.set('q', q.trim())
      if (username.trim()) p.set('username', username.trim())
      if (moduleFilter.trim()) p.set('module', moduleFilter.trim())
      if (actionType) p.set('action_type', actionType)
      if (resultFilter) p.set('result', resultFilter)
      if (dateFrom) p.set('date_from', dateFrom)
      if (dateTo) p.set('date_to', dateTo)
      const res = await api(`/api/activity/role/${role}?${p.toString()}`)
      setItems(res?.items || [])
      setTotal(res?.total || 0)
    } catch (err) {
      setError(err?.status === 404
        ? 'Route /api/activity/role/... is not loaded yet. Restart Uvicorn (reload=False) to activate role-wise activity tracking.'
        : (err.message || 'Failed to load activity records'))
    } finally {
      setLoading(false)
    }
  }, [role, page, sort, q, username, moduleFilter, actionType, resultFilter, dateFrom, dateTo])

  const loadSessions = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api(`/api/activity/sessions/${role}`)
      setSessions(res?.sessions || [])
    } catch (err) {
      setError(err.message || 'Failed to load session history')
    } finally {
      setLoading(false)
    }
  }, [role])

  useEffect(() => {
    if (mode === 'events') loadEvents()
    else loadSessions()
  }, [mode, loadEvents, loadSessions])

  async function openTimeline(accountId, order = timelineSort) {
    if (!accountId) return
    setTimelineLoading(true)
    try {
      const res = await api(`/api/activity/timeline/${accountId}?sort=${order}`)
      setTimeline(res)
    } catch {
      setTimeline(null)
    } finally {
      setTimelineLoading(false)
    }
  }

  const exportUrl = (fmtType) => {
    const p = new URLSearchParams({ role, sort })
    if (q.trim()) p.set('q', q.trim())
    if (actionType) p.set('action_type', actionType)
    if (dateFrom) p.set('date_from', dateFrom)
    if (dateTo) p.set('date_to', dateTo)
    return `/api/activity/export.${fmtType}?${p.toString()}`
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] p-3 shadow-sm">
        <div className="flex items-center gap-2">
          <button type="button" onClick={() => setMode('events')} className={mode === 'events' ? primaryBtn : ghostBtn}>Activity Events</button>
          <button type="button" onClick={() => setMode('sessions')} className={mode === 'sessions' ? primaryBtn : ghostBtn}>Login &amp; Session History</button>
        </div>
        <div className="flex flex-wrap gap-2">
          <a href={exportUrl('csv')} className={ghostBtn}><Download size={12} /> CSV</a>
          <a href={exportUrl('xlsx')} className={primaryBtn}><FileSpreadsheet size={12} /> XLSX</a>
          <button type="button" onClick={mode === 'events' ? loadEvents : loadSessions} className={ghostBtn}><RefreshCw size={12} className={loading ? 'animate-spin' : ''} /> Refresh</button>
        </div>
      </div>

      {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs font-medium text-red-700">{error}</div>}

      {mode === 'events' && (
        <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] shadow-sm">
          <div className="grid gap-2 border-b border-[#E5E7EB] p-3 sm:grid-cols-2 lg:grid-cols-4">
            <input value={username} onChange={e => { setUsername(e.target.value); setPage(1) }} placeholder="Username…" className={inputCls} />
            <input value={moduleFilter} onChange={e => { setModuleFilter(e.target.value); setPage(1) }} placeholder="Module…" className={inputCls} />
            <select value={actionType} onChange={e => { setActionType(e.target.value); setPage(1) }} className={selectCls}>
              <option value="">All Action Types</option>
              {['LOGIN', 'LOGOUT', 'LOGIN_FAILED', 'PAGE_VIEW', 'BUTTON_CLICK', 'TAB_SELECT', 'SEARCH', 'FILTER_APPLY', 'FORM_SUBMIT', 'REPORT_EXPORT', 'USER_CREATED', 'USER_UPDATED', 'USER_PASSWORD_RESET', 'ADMIN_CREATED', 'SUPER_ADMIN_CREATED', 'USER_FORCE_LOGOUT'].map(a => <option key={a} value={a}>{a}</option>)}
            </select>
            <select value={resultFilter} onChange={e => { setResultFilter(e.target.value); setPage(1) }} className={selectCls}>
              <option value="">All Results</option>
              <option value="SUCCESS">SUCCESS</option>
              <option value="FAILURE">FAILURE</option>
            </select>
            <input type="date" value={dateFrom} onChange={e => { setDateFrom(e.target.value); setPage(1) }} className={selectCls} />
            <input type="date" value={dateTo} onChange={e => { setDateTo(e.target.value); setPage(1) }} className={selectCls} />
            <select value={sort} onChange={e => setSort(e.target.value)} className={selectCls}>
              <option value="newest">Newest First</option>
              <option value="oldest">Oldest First</option>
            </select>
            <button type="button" onClick={() => { setQ(''); setUsername(''); setModuleFilter(''); setActionType(''); setResultFilter(''); setDateFrom(''); setDateTo(''); setPage(1) }} className={ghostBtn}>Clear Filters</button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[960px] text-left text-xs">
              <thead className="border-b border-[#E5E7EB] bg-[#F8FAFC] uppercase text-[#737373]">
                <tr>
                  <th className="px-3 py-2">Event ID</th><th className="px-2 py-2">Account</th><th className="px-2 py-2">Role</th>
                  <th className="px-2 py-2">Module</th><th className="px-2 py-2">Page</th><th className="px-2 py-2">Action</th>
                  <th className="px-2 py-2">Target</th><th className="px-2 py-2">Date &amp; Time</th><th className="px-2 py-2">IP</th>
                  <th className="px-2 py-2">Result</th><th className="px-3 py-2 text-right">Timeline</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5E7EB]">
                {!loading && !error && !items.length && <tr><td colSpan={11} className="px-4 py-8 text-center text-[#737373]">No activity recorded for {role}.</td></tr>}
                {items.map(ev => (
                  <tr key={ev.id} className="hover:bg-[#FFF7ED]/50">
                    <td className="px-3 py-2 font-mono text-[#737373]">#{ev.id}</td>
                    <td className="px-2 py-2 font-semibold">{ev.actor_username}</td>
                    <td className="px-2 py-2 font-mono text-[11px]">{ev.actor_role}</td>
                    <td className="px-2 py-2 text-[#737373]">{ev.module}</td>
                    <td className="px-2 py-2 text-[#737373]">{ev.page || ev.route || '—'}</td>
                    <td className="px-2 py-2 font-mono font-semibold text-[#EA580C]">{ev.action}</td>
                    <td className="px-2 py-2 font-mono text-[#737373]">{ev.target_type} #{ev.target_id}</td>
                    <td className="px-2 py-2 font-mono text-[11px] text-[#737373]">{fmt(ev.timestamp)}</td>
                    <td className="px-2 py-2 font-mono text-[11px] text-[#737373]">{ev.ip_address || '—'}</td>
                    <td className="px-2 py-2"><span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${ev.result === 'FAILURE' ? 'bg-red-50 text-red-700' : 'bg-[#FFF7ED] text-[#EA580C]'}`}>{ev.result}</span></td>
                    <td className="px-3 py-2 text-right">
                      {ev.actor_user_id && <button type="button" onClick={() => openTimeline(ev.actor_user_id)} className={ghostBtn}><History size={12} /> View</button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-between border-t border-[#E5E7EB] bg-[#F8FAFC] px-4 py-2 text-xs text-[#737373]">
            <span>Total: <strong className="text-[#171717]">{total}</strong></span>
            <div className="flex items-center gap-2"><button type="button" disabled={page <= 1} onClick={() => setPage(p => p - 1)} className={ghostBtn}>Prev</button><span className="font-mono font-semibold text-[#171717]">Page {page}</span><button type="button" disabled={items.length < 25} onClick={() => setPage(p => p + 1)} className={ghostBtn}>Next</button></div>
          </div>
        </section>
      )}

      {mode === 'sessions' && (
        <section className="rounded-xl border border-[#E5E7EB] bg-[#FFFFFF] shadow-sm overflow-x-auto">
          <table className="w-full min-w-[780px] text-left text-xs">
            <thead className="border-b border-[#E5E7EB] bg-[#F8FAFC] uppercase text-[#737373]">
              <tr>
                <th className="px-3 py-2">Account</th><th className="px-2 py-2">Role</th><th className="px-2 py-2">Login Time</th>
                <th className="px-2 py-2">Last Activity</th><th className="px-2 py-2">IP</th><th className="px-2 py-2">Browser / OS</th>
                <th className="px-2 py-2">Session Ref</th><th className="px-3 py-2">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5E7EB]">
              {!loading && !error && !sessions.length && <tr><td colSpan={8} className="px-4 py-8 text-center text-[#737373]">No session history recorded yet.</td></tr>}
              {sessions.map(s => (
                <tr key={s.event_id} className="hover:bg-[#FFF7ED]/50">
                  <td className="px-3 py-2 font-semibold">{s.username} (#{s.account_id})</td>
                  <td className="px-2 py-2 font-mono">{s.role}</td>
                  <td className="px-2 py-2 font-mono text-[#737373]">{fmt(s.login_at)}</td>
                  <td className="px-2 py-2 font-mono text-[#737373]">{fmt(s.last_activity)}</td>
                  <td className="px-2 py-2 font-mono text-[#737373]">{s.ip_address || '—'}</td>
                  <td className="px-2 py-2 text-[#737373]">{s.browser || 'Unknown'} / {s.os || 'Unknown'}</td>
                  <td className="px-2 py-2 font-mono text-[#737373]">{s.session_ref || '—'}</td>
                  <td className="px-3 py-2"><span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${s.session_status === 'ACTIVE' ? 'bg-[#FFF7ED] text-[#EA580C]' : 'bg-[#F8FAFC] text-[#737373]'}`}>{s.session_status}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {/* Chronological Individual Account Timeline Drawer */}
      {timeline && (
        <div className="pointer-events-none fixed inset-0 z-40 flex justify-end">
          <aside className="pointer-events-auto flex h-full w-full max-w-lg flex-col overflow-y-auto border-l border-[#E5E7EB] bg-[#FFFFFF] p-5 shadow-2xl space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-[#E5E7EB] pb-2">
              <div>
                <h3 className="text-sm font-bold text-[#171717]">Account Timeline: {timeline.account?.username}</h3>
                <p className="text-[11px] text-[#737373]">{timeline.account?.role} · Tracking available from: {fmt(timeline.tracking_available_from)}</p>
              </div>
              <button type="button" onClick={() => setTimeline(null)} className="rounded p-1 hover:bg-[#F8FAFC]"><X size={18} className="text-[#737373]" /></button>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-[#737373]">{timeline.total} recorded event(s)</span>
              <select value={timelineSort} onChange={e => { setTimelineSort(e.target.value); openTimeline(timeline.account.id, e.target.value) }} className={selectCls}>
                <option value="oldest">Oldest First</option>
                <option value="newest">Newest First</option>
              </select>
            </div>
            {timelineLoading ? <p className="text-[#737373]">Loading timeline…</p> : (
              <div className="space-y-2">
                {(timeline.timeline || []).map(ev => (
                  <div key={ev.id} className="rounded-lg border border-[#E5E7EB] bg-[#F8FAFC] p-2.5">
                    <div className="flex justify-between gap-2"><strong className="font-mono text-[#EA580C]">{ev.action}</strong><span className="font-mono text-[10px] text-[#737373]">{fmt(ev.timestamp)}</span></div>
                    <div className="mt-0.5 text-[11px] text-[#171717]">{ev.description || ev.page || ev.module}</div>
                    <div className="mt-0.5 text-[10px] text-[#737373]">{ev.ip_address ? `IP: ${ev.ip_address} · ` : ''}{ev.session_ref ? `Ref: ${ev.session_ref} · ` : ''}Result: {ev.result}</div>
                  </div>
                ))}
              </div>
            )}
          </aside>
        </div>
      )}
    </div>
  )
}
