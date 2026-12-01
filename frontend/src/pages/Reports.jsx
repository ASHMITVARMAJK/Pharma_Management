import { useEffect, useState } from 'react'
import { api, download } from '../api'
import { Page } from '../components'

export default function Reports() {
  const [list, setList] = useState([])
  const [name, setName] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [batchQ, setBatchQ] = useState('')
  const [batches, setBatches] = useState([])
  const [batchId, setBatchId] = useState('')
  const [users, setUsers] = useState([])
  const [userId, setUserId] = useState('')
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { api('/reports').then((l) => { setList(l); setName(l[0]?.name ?? '') }); api('/users').then(setUsers).catch(() => {}) }, [])
  const rep = list.find((r) => r.name === name)
  useEffect(() => { setData(null); setErr('') }, [name])

  const qs = (extra = {}) => new URLSearchParams({ ...(from && { date_from: from }), ...(to && { date_to: to }),
    ...(batchId && { batch_id: batchId }), ...(userId && { user_id: userId }), ...extra }).toString()
  const need = rep?.needs_batch && !batchId
  const preview = async () => {
    setErr(''); setBusy(true)
    try { setData(await api(`/reports/${name}?${qs()}`)) } catch (x) { setErr(x.message); setData(null) } finally { setBusy(false) }
  }
  const dl = async (fmt) => { setErr(''); try { await download(`/reports/${name}?${qs({ format: fmt })}`, `${name}.${fmt}`) } catch (x) { setErr(x.message) } }
  const findBatches = async () => { try { setBatches(await api(`/trace/search?q=${encodeURIComponent(batchQ)}`)) } catch (x) { setErr(x.message) } }

  return (
    <Page title="Reports">
      <div className="rounded-lg border bg-white p-4 space-y-3">
        <div className="grid gap-3 sm:grid-cols-4">
          <select className="input sm:col-span-2" value={name} onChange={(e) => setName(e.target.value)}>{list.map((r) => <option key={r.name} value={r.name}>{r.title}</option>)}</select>
          <label className="text-xs text-slate-500">From<input className="input" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
          <label className="text-xs text-slate-500">To<input className="input" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        </div>
        {rep?.needs_batch && (
          <div className="flex flex-wrap gap-2 items-center">
            <input className="input max-w-xs" placeholder="Find batch (number / material)…" value={batchQ} onChange={(e) => setBatchQ(e.target.value)} />
            <button type="button" className="btn-ghost" onClick={findBatches}>Search</button>
            <select className="input max-w-sm" value={batchId} onChange={(e) => setBatchId(e.target.value)}>
              <option value="">Select batch…</option>{batches.map((b) => <option key={b.id} value={b.id}>{b.batch_number} – {b.material_name}</option>)}</select>
          </div>)}
        {rep?.needs_user && users.length > 0 && (
          <select className="input max-w-sm" value={userId} onChange={(e) => setUserId(e.target.value)}>
            <option value="">All employees</option>{users.map((u) => <option key={u.id} value={u.id}>{u.full_name} ({u.employee_code})</option>)}</select>)}
        <div className="flex gap-2">
          <button className="btn" disabled={busy || !name || need} onClick={preview}>{busy ? 'Loading…' : 'Preview'}</button>
          <button className="btn-ghost" disabled={!name || need} onClick={() => dl('xlsx')}>Download Excel</button>
          <button className="btn-ghost" disabled={!name || need} onClick={() => dl('pdf')}>Download PDF</button>
        </div>
        {need && <p className="text-xs text-slate-500">Choose a batch first.</p>}
        {err && <p className="text-sm text-red-600">{err}</p>}
      </div>
      {data && (
        <div className="space-y-2">
          <p className="text-sm text-slate-600">{data.title} – {data.rows.length} row(s). {data.subtitle}</p>
          <div className="overflow-x-auto rounded-lg border bg-white">
            <table className="min-w-full divide-y text-sm">
              <thead className="bg-slate-50"><tr>{data.columns.map((c) => <th key={c} className="th">{c}</th>)}</tr></thead>
              <tbody className="divide-y">{data.rows.length === 0 && <tr><td className="td text-slate-500" colSpan={data.columns.length}>No data</td></tr>}
                {data.rows.slice(0, 500).map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className="td">{String(v)}</td>)}</tr>)}</tbody>
            </table>
          </div>
          {data.rows.length > 500 && <p className="text-xs text-slate-500">Showing the first 500 rows – the Excel / PDF download contains everything.</p>}
        </div>)}
    </Page>
  )
}
