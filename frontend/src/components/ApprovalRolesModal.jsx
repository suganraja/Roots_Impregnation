import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api.jsx'
import { Banner } from './ui.jsx'

const ALL_ROLES = [
  ['OPERATOR', 'Operator'],
  ['LINE_LEADER', 'Line Leader'],
  ['SECTION_INCHARGE', 'Section Incharge'],
  ['QA', 'QA'],
]

export default function ApprovalRolesModal({ open, onClose, onChanged }) {
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(false)
  const [savingId, setSavingId] = useState(null)
  const [msg, setMsg] = useState(null)

  const load = async () => {
    setLoading(true)
    setMsg(null)
    try {
      const d = await api('/api/digital-log/approval-roles')
      setItems(d?.items || [])
    } catch (e) {
      setMsg({ kind: 'error', text: e?.message || 'Unable to load approval roles.' })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (open) load()
  }, [open])

  if (!open) return null

  const toggleRole = async (userRow, roleKey) => {
    const current = new Set(userRow.approval_roles || [])
    if (current.has(roleKey)) current.delete(roleKey)
    else current.add(roleKey)
    const next = [...current]
    setSavingId(userRow.user_id)
    setMsg(null)
    try {
      await api(`/api/digital-log/approval-roles/${userRow.user_id}`, {
        method: 'PUT',
        json: { approval_roles: next },
      })
      setItems((prev) =>
        prev.map((u) => (u.user_id === userRow.user_id ? { ...u, approval_roles: next } : u)),
      )
      setMsg({ kind: 'ok', text: `Updated approval responsibilities for ${userRow.username}.` })
      onChanged?.()
    } catch (e) {
      setMsg({ kind: 'error', text: e?.message || 'Unable to update approval roles.' })
    } finally {
      setSavingId(null)
    }
  }

  return createPortal(
    <div className="fixed inset-0 z-[1100] flex items-center justify-center bg-slate-950/70 p-4 print:hidden" role="dialog" aria-modal="true" aria-label="Manage Approval Responsibilities">
      <div className="flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex shrink-0 items-center justify-between border-b bg-[#171717] px-5 py-3 text-white">
          <div>
            <h2 className="text-base font-bold">Approval Role Assignment</h2>
            <p className="text-xs text-neutral-300">Assign OPERATOR, LINE_LEADER, SECTION_INCHARGE, and QA signing responsibilities to active users.</p>
          </div>
          <button type="button" onClick={onClose} className="rounded-lg border border-white/25 px-3 py-1 text-xs font-semibold hover:bg-white/10">Close</button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-5">
          {msg && <Banner kind={msg.kind}>{msg.text}</Banner>}
          {loading ? (
            <div className="py-8 text-center text-sm text-slate-500">Loading users...</div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-100 text-[#171717]">
                  <tr>
                    <th className="px-3 py-2">User</th>
                    <th className="px-3 py-2">System Role</th>
                    {ALL_ROLES.map(([key, label]) => (
                      <th key={key} className="px-3 py-2 text-center">{label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {items.map((u) => (
                    <tr key={u.user_id} className="hover:bg-slate-50">
                      <td className="px-3 py-2">
                        <div className="font-semibold text-[#171717]">{u.full_name || u.username}</div>
                        <div className="font-mono text-[11px] text-slate-500">{u.username}</div>
                      </td>
                      <td className="px-3 py-2 font-mono text-[11px]">{u.role}</td>
                      {ALL_ROLES.map(([key]) => (
                        <td key={key} className="px-3 py-2 text-center">
                          <input
                            type="checkbox"
                            disabled={savingId === u.user_id}
                            checked={(u.approval_roles || []).includes(key)}
                            onChange={() => toggleRole(u, key)}
                          />
                        </td>
                      ))}
                    </tr>
                  ))}
                  {items.length === 0 && (
                    <tr><td colSpan="6" className="py-6 text-center text-slate-400">No active users found.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>,
    document.body,
  )
}
