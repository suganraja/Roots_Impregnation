/* Profile: own details, session information, recent activity, change password. Role is read-only. */
import { useEffect, useState } from 'react'
import { api } from '../api.jsx'
import { formatIST } from '../time.js'
import { Banner } from '../components/ui.jsx'
import { Loading, PageHeader, Pill, useToast } from '../components/common.jsx'

export default function Profile() {
  const [toast, show] = useToast()
  const [data, setData] = useState(null)
  const [name, setName] = useState('')
  const [pw, setPw] = useState({ current_password: '', new_password: '', confirm: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)

  const load = () => api('/api/profile').then((d) => { setData(d); setName(d.user.full_name) }).catch((e) => setErr(e.message))
  useEffect(() => { load() }, [])

  const saveName = async (e) => {
    e.preventDefault()
    try { await api('/api/profile', { method: 'PUT', json: { full_name: name } }); show('ok', 'Profile updated'); load() } catch (x) { show('error', x.message) }
  }
  const changePw = async (e) => {
    e.preventDefault()
    if (pw.new_password !== pw.confirm) return show('error', 'New password and confirmation do not match')
    setBusy(true)
    try {
      await api('/api/profile/change-password', { json: { current_password: pw.current_password, new_password: pw.new_password } })
      show('ok', 'Password changed'); setPw({ current_password: '', new_password: '', confirm: '' }); load()
    } catch (x) { show('error', x.message) } finally { setBusy(false) }
  }
  if (err) return <Banner kind="error">{err}</Banner>
  if (!data) return <Loading />
  const u = data.user
  const row = (k, v) => <div className="flex justify-between gap-4 border-b py-2 text-sm last:border-0"><span className="text-slate-500">{k}</span><span className="font-medium">{v || '—'}</span></div>

  return (
    <div className="space-y-5">
      {toast}
      <PageHeader eyebrow="RCPL INDUSTRIAL MONITOR / ACCOUNT" title="Profile" />
      <div className="grid gap-5 lg:grid-cols-2">
        <section className="card p-4"><h2 className="mb-2 font-semibold">User information</h2>
          {row('Username', u.username)}{row('Role', <Pill cls="bg-blue-100 text-blue-800">{u.role}</Pill>)}
          {row('Account created', formatIST(u.created_at))}{row('Last sign-in', formatIST(u.last_login_at))}{row('Created by', u.created_by)}
          <form onSubmit={saveName} className="mt-3 flex items-end gap-2">
            <div className="flex-1"><label className="label" htmlFor="p-name">Full name</label><input id="p-name" className="input w-full" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></div>
            <button className="btn btn-primary" disabled={name.trim() === u.full_name}>Save</button></form>
        </section>
        <section className="card p-4"><h2 className="mb-2 font-semibold">Current session</h2>
          {row('Signed in at', formatIST(data.session.issued_at))}{row('Expires at', formatIST(data.session.expires_at))}{row('Client address', data.session.client_ip)}
          <p className="mt-3 text-xs text-slate-400">Logout ends this session on the server immediately.</p>
        </section>
      </div>
      <form onSubmit={changePw} className="card grid gap-3 p-4 sm:grid-cols-4">
        <h2 className="font-semibold sm:col-span-4">Change password</h2>
        {[['current_password', 'Current password'], ['new_password', 'New password (min 8)'], ['confirm', 'Confirm new password']].map(([k, l]) => (
          <div key={k}><label className="label" htmlFor={`pw-${k}`}>{l}</label>
            <input id={`pw-${k}`} type="password" className="input w-full" required minLength={k === 'current_password' ? 1 : 8} maxLength={256}
              autoComplete={k === 'current_password' ? 'current-password' : 'new-password'} value={pw[k]} onChange={(e) => setPw({ ...pw, [k]: e.target.value })} /></div>))}
        <div className="flex items-end"><button className="btn btn-primary w-full" disabled={busy}>Update password</button></div>
      </form>
      <section className="card overflow-x-auto"><div className="border-b px-4 py-3"><h2 className="font-semibold">My recent activity</h2></div>
        <table className="w-full"><thead><tr><th>Time</th><th>Action</th><th>Target</th></tr></thead>
          <tbody>{data.recent_activity.map((a, i) => <tr key={i}><td>{formatIST(a.at)}</td><td className="font-mono text-xs">{a.action}</td><td>{a.resource_type} {a.resource_id}</td></tr>)}</tbody></table></section>
    </div>
  )
}
