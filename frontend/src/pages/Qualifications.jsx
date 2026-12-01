import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { Page, Table } from '../components'

const KINDS = ['Education', 'Certification', 'Authorisation', 'Skill']
const VALID = { valid: 'bg-green-200', 'no expiry': 'bg-slate-200', 'expiring soon': 'bg-amber-200', expired: 'bg-red-200' }
const day = (v) => (v ? new Date(v).toLocaleDateString() : '—')
const blank = { user_id: '', kind: 'Certification', title: '', issuing_body: '', reference_no: '', obtained_date: '', expiry_date: '', notes: '' }

function QualForm({ editing, employees, canManage, onDone }) {
  const [f, setF] = useState(editing ? { ...blank, ...Object.fromEntries(Object.entries(editing).filter(([k, v]) => k in blank && v != null)) } : blank)
  const [err, setErr] = useState('')
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }))
  const submit = async (e) => {
    e.preventDefault(); setErr('')
    const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v === '' ? null : v]))
    body.user_id = body.user_id ? Number(body.user_id) : null
    try {
      if (editing) await api(`/qualifications/${editing.id}`, { method: 'PUT', body })
      else await api('/qualifications', { method: 'POST', body })
      onDone()
    } catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={submit} className="rounded-lg border bg-white p-4 grid gap-3 sm:grid-cols-2">
      <h2 className="sm:col-span-2 font-semibold">{editing ? 'Edit qualification (it will need re-verification)' : 'New qualification record'}</h2>
      {canManage && !editing && (
        <select className="input sm:col-span-2" value={f.user_id} onChange={(e) => set('user_id', e.target.value)}>
          <option value="">For myself</option>{employees.map((u) => <option key={u.id} value={u.id}>{u.full_name} ({u.employee_code})</option>)}</select>)}
      <select className="input" value={f.kind} onChange={(e) => set('kind', e.target.value)}>{KINDS.map((k) => <option key={k}>{k}</option>)}</select>
      <input className="input" required minLength={2} placeholder="Title (e.g. B.Pharm, GMP basics, Autoclave operator)" value={f.title} onChange={(e) => set('title', e.target.value)} />
      <input className="input" placeholder="Issuing body" value={f.issuing_body} onChange={(e) => set('issuing_body', e.target.value)} />
      <input className="input" placeholder="Certificate / reference no." value={f.reference_no} onChange={(e) => set('reference_no', e.target.value)} />
      <label className="text-sm text-slate-600">Date obtained<input className="input mt-1" type="date" value={f.obtained_date} onChange={(e) => set('obtained_date', e.target.value)} /></label>
      <label className="text-sm text-slate-600">Expiry date (if any)<input className="input mt-1" type="date" value={f.expiry_date} onChange={(e) => set('expiry_date', e.target.value)} /></label>
      <input className="input sm:col-span-2" placeholder="Notes" value={f.notes} onChange={(e) => set('notes', e.target.value)} />
      {err && <p className="sm:col-span-2 text-sm text-red-600">{err}</p>}
      <div className="sm:col-span-2 flex gap-2"><button className="btn">Save</button><button type="button" className="btn-ghost" onClick={() => onDone(false)}>Cancel</button></div>
    </form>
  )
}

export default function Qualifications() {
  const { user, can } = useAuth()
  const [rows, setRows] = useState([])
  const [employees, setEmployees] = useState([])
  const [filter, setFilter] = useState('')
  const [mode, setMode] = useState(null) // 'new' | record
  const [err, setErr] = useState('')
  const manage = can('qual:write')
  const seeAll = manage || can('qual:read')
  const load = () => api(`/qualifications${filter ? `?user_id=${filter}` : ''}`).then(setRows)
  useEffect(() => { load() }, [filter])
  useEffect(() => { if (seeAll) api('/users').then(setEmployees).catch(() => {}) }, [])
  const verify = async (r) => { setErr(''); try { await api(`/qualifications/${r.id}/verify`, { method: 'POST' }); load() } catch (x) { setErr(x.message) } }
  const done = (reload = true) => { setMode(null); if (reload) load() }
  return (
    <Page title="Qualifications & Training" action={<button className="btn" onClick={() => setMode('new')}>Add qualification</button>}>
      <p className="text-xs text-slate-500">
        {seeAll ? 'You can see every employee’s qualifications.' : 'You see your own qualifications.'} Records are never deleted; a change is audited and needs re-verification.
        SOP training records are on the Documents page.
      </p>
      {seeAll && (
        <select className="input max-w-xs" value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="">All employees</option>{employees.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}</select>)}
      {err && <p className="text-sm text-red-600">{err}</p>}
      {mode && <QualForm key={mode === 'new' ? 'new' : mode.id} editing={mode === 'new' ? null : mode} employees={employees} canManage={manage} onDone={done} />}
      <Table rows={rows} empty="No qualification records" columns={[
        { label: 'Employee', render: (r) => r.employee }, { label: 'Type', key: 'kind' }, { label: 'Title', key: 'title' },
        { label: 'Issued by', render: (r) => [r.issuing_body, r.reference_no].filter(Boolean).join(' · ') || '—' },
        { label: 'Obtained', render: (r) => day(r.obtained_date) },
        { label: 'Expiry', render: (r) => (<span>{day(r.expiry_date)} <span className={`rounded px-2 py-0.5 text-xs ${VALID[r.validity] || ''}`}>{r.validity}</span></span>) },
        { label: 'Verified', render: (r) => (r.verified ? <span className="text-green-700">✓ {r.verified_by_name}</span> : <span className="text-slate-500">not verified</span>) },
        { label: '', render: (r) => (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            {(manage || (r.user_id === user.id && !r.verified)) && <button onClick={() => setMode(r)}>Edit</button>}
            {manage && !r.verified && r.user_id !== user.id && <button onClick={() => verify(r)}>Verify</button>}
          </div>) },
      ]} />
    </Page>
  )
}
