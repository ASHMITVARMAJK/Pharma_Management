import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { useAuth } from './auth'

/** The policy switches (esign_inspections / esign_documents / esign_training) and other numeric settings. */
export function useSettings() {
  const [s, setS] = useState({})
  useEffect(() => { api('/settings').then(setS).catch(() => {}) }, [])
  return s
}

function SignDialog({ req, onDone }) {
  const { user } = useAuth()
  const [pw, setPw] = useState('')
  const input = useRef(null)
  useEffect(() => { input.current?.focus() }, [])
  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onDone(null)
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [])
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Electronic signature">
      <form onSubmit={(e) => { e.preventDefault(); if (pw) onDone(pw) }} className="w-full max-w-md space-y-3 rounded-lg bg-white p-5 shadow-xl">
        <h2 className="text-lg font-semibold">Electronic signature</h2>
        <div className="rounded border bg-slate-50 p-3 text-sm">
          <div><b>{req.meaning}</b></div>
          {req.record && <div className="text-slate-600">{req.record}</div>}
          <div className="mt-1 text-slate-600">Signing as <b>{user.full_name}</b> ({user.employee_code})</div>
        </div>
        <p className="text-sm text-slate-600">Enter your password to apply your signature. It is recorded with your name, the date and time and the meaning above, and is permanently linked to this record.</p>
        <input ref={input} className="input" type="password" autoComplete="current-password" placeholder="Your password" value={pw} onChange={(e) => setPw(e.target.value)} />
        {req.error && <p className="text-sm text-red-600" role="alert">{req.error}</p>}
        <div className="flex gap-2"><button className="btn" disabled={!pw}>Sign</button><button type="button" className="btn-ghost" onClick={() => onDone(null)}>Cancel</button></div>
      </form>
    </div>
  )
}

/** const [ask, dialog] = useSign(); render {dialog} somewhere in the page; `await ask({meaning, record, error})` -> password or null. */
export function useSign() {
  const [req, setReq] = useState(null)
  const ask = (opts) => new Promise((resolve) => setReq({ ...opts, resolve, n: Math.random() }))
  const dialog = req ? <SignDialog key={req.n} req={req} onDone={(pw) => { const r = req; setReq(null); r.resolve(pw) }} /> : null
  return [ask, dialog]
}

/** Ask for the password, run the action with it, and ask again (showing why) if the password was wrong. Resolves false if cancelled. */
export async function signed(ask, { meaning, record }, run) {
  let error = ''
  for (;;) {
    const pw = await ask({ meaning, record, error })
    if (pw === null) return false
    try { await run(pw); return true } catch (x) {
      if (/^Signature not applied/.test(x.message)) { error = x.message; continue } // wrong password: try again
      throw x
    }
  }
}

/** Signature block of a record, e.g. “✎ Approved for use – Name (EMP-1, QA Head) – 2026-11-15 10:22:03 UTC”. */
export function SignatureBlock({ type, id, only }) {
  const [rows, setRows] = useState([])
  useEffect(() => { api(`/signatures/record/${type}/${id}`).then(setRows).catch(() => {}) }, [type, id])
  const shown = only ? rows.filter((r) => only.test(r.meaning)) : rows
  if (!shown.length) return null
  return <ul className="mt-1 space-y-0.5 text-xs text-slate-600">{shown.map((r) => <li key={r.id} title={`Signature #${r.id}`}>✎ {r.manifest}</li>)}</ul>
}
