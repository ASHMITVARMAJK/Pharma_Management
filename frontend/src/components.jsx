import { useState } from 'react'

export function Table({ columns, rows, empty = 'No records' }) {
  return (
    <div className="overflow-x-auto rounded-lg border bg-white">
      <table className="min-w-full divide-y">
        <thead className="bg-slate-50"><tr>{columns.map((c) => <th key={c.label} className="th">{c.label}</th>)}</tr></thead>
        <tbody className="divide-y">
          {rows.length === 0 && <tr><td className="td text-slate-500" colSpan={columns.length}>{empty}</td></tr>}
          {rows.map((r) => (
            <tr key={r.id} className="hover:bg-slate-50">
              {columns.map((c) => <td key={c.label} className="td">{c.render ? c.render(r) : r[c.key]}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** Generic create form. fields: [{name,label,type,options,required}] */
export function CreateForm({ fields, initial = {}, onSubmit, onCancel }) {
  const [v, setV] = useState(initial)
  const [err, setErr] = useState('')
  const set = (k, val) => setV((p) => ({ ...p, [k]: val }))
  const submit = async (e) => {
    e.preventDefault(); setErr('')
    try { await onSubmit(v) } catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={submit} className="rounded-lg border bg-white p-4 grid gap-3 sm:grid-cols-2">
      {fields.map((f) => (
        <label key={f.name} className="text-sm space-y-1">
          <span className="text-slate-600">{f.label}</span>
          {f.options ? (
            <select className="input" required={f.required} value={v[f.name] ?? ''} onChange={(e) => set(f.name, e.target.value === '' ? null : Number(e.target.value))}>
              <option value="">—</option>
              {f.options.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </select>
          ) : (
            <input className="input" type={f.type || 'text'} required={f.required} value={v[f.name] ?? ''}
              onChange={(e) => set(f.name, f.type === 'number' ? (e.target.value === '' ? null : Number(e.target.value)) : e.target.value)} />
          )}
        </label>
      ))}
      {err && <p className="sm:col-span-2 text-sm text-red-600">{err}</p>}
      <div className="sm:col-span-2 flex gap-2">
        <button className="btn">Save</button>
        <button type="button" className="btn-ghost" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  )
}

export function Page({ title, action, children }) {
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">{title}</h1>
        {action}
      </div>
      {children}
    </div>
  )
}
