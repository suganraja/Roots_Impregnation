/* Shared building blocks for the enterprise pages: header, empty/loading states, confirm dialog, pager, toast. */
import { useEffect, useState } from 'react'
import { Banner } from './ui.jsx'
import { useHeaderMeta } from './headerContext.jsx'

/* ---- Page header (eyebrow + title + subtitle + right-side actions) ---- */
export function PageHeader({ eyebrow, title, subtitle, children }) {
  const headerMeta = useHeaderMeta()

  useEffect(() => {
    if (!headerMeta.active) return undefined
    headerMeta.setMeta({
      eyebrow: eyebrow || '',
      title: title || '',
      subtitle: subtitle || '',
      actions: children || null,
    })
  }, [headerMeta, eyebrow, title, subtitle, children])

  useEffect(() => {
    if (!headerMeta.active) return undefined
    return () => headerMeta.setMeta(null)
  }, [headerMeta])

  if (headerMeta.active) return null

  return (
    <header className="relative overflow-hidden rounded-xl bg-[#171717] px-4 py-3 text-white shadow-md sm:px-5 sm:py-3.5">
      <div className="relative flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          {eyebrow && (
            <div className="mb-1 flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.16em] text-[#FC5C02]">
              {eyebrow}
            </div>
          )}
          <h1 className="text-[22px] font-bold leading-tight tracking-tight text-white">{title}</h1>
          {subtitle && <p className="mt-1 max-w-3xl text-sm leading-relaxed text-neutral-300">{subtitle}</p>}
        </div>
        {children && <div className="relative flex flex-wrap items-center gap-2 print:hidden">{children}</div>}
      </div>
    </header>
  )
}

/* ---- Loading / empty states ---- */
export const Loading = ({ text = 'Loading...' }) => (
  <div className="flex items-center gap-3 p-6 text-[15px] leading-relaxed text-slate-600" role="status">
    <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-200 border-t-blue-600" />{text}
  </div>
)
export const Empty = ({ text = 'No records found.' }) => (
  <div className="p-8 text-center text-[15px] leading-relaxed text-slate-500">{text}</div>
)

/* ---- Confirmation dialog (accessible modal). `typed` = text the user must type to enable the action ---- */
export function ConfirmDialog({ open, title, children, confirmLabel = 'Confirm', danger, typed, busy, onConfirm, onCancel }) {
  const [text, setText] = useState('')
  useEffect(() => { if (open) setText('') }, [open])
  if (!open) return null
  const blocked = busy || (typed && text.trim() !== typed)
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/60 p-4" role="dialog" aria-modal="true" aria-label={title}>
      <div className="card w-full max-w-md space-y-3 p-5">
        <h2 className="text-xl font-bold">{title}</h2>
        <div className="text-[15px] leading-relaxed text-slate-700">{children}</div>
        {typed && (
          <div>
            <label className="label" htmlFor="confirm-typed">Type exactly: <span className="font-mono normal-case text-slate-800">{typed}</span></label>
            <input id="confirm-typed" className="input w-full font-mono" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" />
          </div>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn btn-ghost" onClick={onCancel} disabled={busy}>Cancel</button>
          <button type="button" className={`btn ${danger ? 'btn-danger' : 'btn-primary'}`} disabled={blocked} onClick={onConfirm}>
            {busy ? 'Working...' : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}

/* ---- Pager ---- */
export function Pager({ page, pageSize, total, onPage }) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  return (
    <div className="flex items-center justify-between border-t px-4 py-3 text-sm text-slate-600 print:hidden">
      <span>{total} record(s) - page {page} of {pages}</span>
      <div className="flex gap-2">
        <button type="button" className="btn btn-ghost !py-1" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
        <button type="button" className="btn btn-ghost !py-1" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
      </div>
    </div>
  )
}

/* ---- Toast: useToast() -> [node, show(kind, text)] ; auto hides ---- */
export function useToast() {
  const [t, setT] = useState(null)
  useEffect(() => {
    if (!t) return undefined
    const id = setTimeout(() => setT(null), 5000)
    return () => clearTimeout(id)
  }, [t])
  const node = t ? (
    <div className="fixed bottom-4 right-4 z-[70] max-w-sm" role="alert"><Banner kind={t.kind}>{t.text}</Banner></div>
  ) : null
  return [node, (kind, text) => setT({ kind, text })]
}

/* ---- Small helpers ---- */
export const fmtSec = (s) => {
  if (s === null || s === undefined) return '—'
  const n = Math.round(s)
  return `${String(Math.floor(n / 3600)).padStart(2, '0')}:${String(Math.floor((n % 3600) / 60)).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}`
}
export const qs = (obj) => {
  const p = new URLSearchParams()
  Object.entries(obj).forEach(([k, v]) => { if (v !== '' && v !== null && v !== undefined) p.set(k, v) })
  return p.toString()
}
export const SEVERITY_CLASS = {
  INFO: 'bg-blue-100 text-blue-800', WARNING: 'bg-amber-100 text-amber-900', CRITICAL: 'bg-red-100 text-red-800',
}
export const Pill = ({ children, cls = 'bg-slate-100 text-slate-700' }) => (
  <span className={`rounded-full px-2.5 py-1 text-[13px] font-semibold ${cls}`}>{children}</span>
)

