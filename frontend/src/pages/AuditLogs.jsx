/* Audit Logs (SUPER_ADMIN): read-only, searchable, filterable, exportable. Records can't be edited or deleted. */
import { Fragment, useEffect, useState } from 'react'
import { api } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { Empty, Loading, PageHeader, Pager, Pill, qs } from '../components/common.jsx'
import { formatIST } from '../time.js'

const PAGE = 50
export default function AuditLogs() {
  const [f, setF] = useState({ q: '', actor: '', action: '', resource_type: '', result: '', date_from: '', date_to: '' })
  const [page, setPage] = useState(1)
  const [data, setData] = useState(null)
  const [facets, setFacets] = useState({ actions: [], resource_types: [], actors: [] })
  const [error, setError] = useState(null)
  const [facetsError, setFacetsError] = useState(null)
  const [open, setOpen] = useState(null)
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let alive = true
    api('/api/audit/facets')
      .then((data) => alive && (setFacets(data), setFacetsError(null)))
      .catch((e) => alive && setFacetsError(e.message))
    return () => { alive = false }
  }, [reload])
  useEffect(() => {
    let alive = true
    const controller = new AbortController()
    setData(null)
    setError(null)
    api(`/api/audit?${qs({ ...f, page, page_size: PAGE })}`, { signal: controller.signal })
      .then((d) => alive && setData(d))
      .catch((e) => alive && e?.name !== 'AbortError' && setError(e.message))
    return () => { alive = false; controller.abort() }
  }, [f, page, reload])

  const set = (k) => (e) => { setPage(1); setF({ ...f, [k]: e.target.value }) }
  const sel = (k, label, opts) => (
    <div><label className="label" htmlFor={`a-${k}`}>{label}</label>
      <select id={`a-${k}`} className="input w-full" value={f[k]} onChange={set(k)}><option value="">All</option>{opts.map((o) => <option key={o}>{o}</option>)}</select></div>)

  return (
    <div className="space-y-5">
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / SUPER ADMIN" title="Audit Logs"
        subtitle="Protected, append-only record of who did what, to which target, with what result.">
        <a className="btn btn-primary" href={`/api/audit/export.csv?${qs({ ...f })}`}>Export CSV</a>
      </PageHeader>
      {facetsError && <Banner kind="error">Could not load filter options: {facetsError} <button type="button" className="btn btn-ghost !py-1" onClick={() => setReload(value => value + 1)}>Retry</button></Banner>}

      <section className="card grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="lg:col-span-2"><label className="label" htmlFor="a-q">Search</label>
          <input id="a-q" className="input w-full" maxLength={100} placeholder="actor, action, target..." value={f.q} onChange={set('q')} /></div>
        {sel('actor', 'Actor', facets.actors)}{sel('action', 'Action', facets.actions)}
        {sel('resource_type', 'Target type', facets.resource_types)}{sel('result', 'Result', ['SUCCESS', 'FAILURE'])}
        <div><label className="label" htmlFor="a-from">From</label><input id="a-from" type="date" className="input w-full" value={f.date_from} onChange={set('date_from')} /></div>
        <div><label className="label" htmlFor="a-to">To</label><input id="a-to" type="date" className="input w-full" value={f.date_to} onChange={set('date_to')} /></div>
      </section>

      {error && <Banner kind="error">{error}</Banner>}
      <section className="card overflow-x-auto">
        {!data ? error ? <div className="p-4"><button type="button" className="btn btn-ghost" onClick={() => setReload(value => value + 1)}>Retry</button></div> : <Loading /> : data.items.length === 0 ? <Empty /> : (
          <table className="w-full"><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Result</th><th /></tr></thead>
            <tbody>{data.items.map((r) => (
              <Fragment key={r.id}>
                <tr><td>{formatIST(r.created_at)}</td><td>{r.actor || '—'}</td><td className="font-mono text-xs">{r.action}</td>
                  <td>{r.target_type}{r.target_id && ` #${r.target_id}`}</td>
                  <td><Pill cls={r.result === 'SUCCESS' ? 'bg-green-100 text-green-800' : 'bg-red-100 text-red-800'}>{r.result}</Pill></td>
                  <td><button type="button" className="btn btn-ghost !py-0.5 text-xs" onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? 'Hide' : 'Details'}</button></td></tr>
                {open === r.id && <tr><td colSpan={6} className="!whitespace-pre-wrap bg-slate-50 font-mono text-xs">{JSON.stringify(r.details, null, 2)}</td></tr>}
              </Fragment>))}</tbody></table>)}
        {data && <Pager page={page} pageSize={PAGE} total={data.total} onPage={setPage} />}
      </section>
    </div>
  )
}
