import { useEffect, useState } from 'react'
import { api, download } from '../api'
import { useAuth } from '../auth'
import { CreateForm, Page, Table } from '../components'

const fields = [
  { name: 'code', label: 'Supplier code', required: true },
  { name: 'name', label: 'Name', required: true },
  { name: 'contact_person', label: 'Contact person' },
  { name: 'email', label: 'Email' },
  { name: 'phone', label: 'Phone' },
  { name: 'license_no', label: 'License no.' },
  { name: 'address', label: 'Address' },
]
const DOC_TYPES = ['Licence', 'GMP Certificate', 'Quality Agreement', 'Audit Report', 'Invoice', 'Other']
const VALID = { valid: 'bg-green-200', 'no expiry': 'bg-slate-200', 'expiring soon': 'bg-amber-200', expired: 'bg-red-200' }
const toForm = (s) => ({ code: s.code, name: s.name, contact_person: s.contact_person ?? '', email: s.email ?? '', phone: s.phone ?? '',
  license_no: s.license_no ?? '', address: s.address ?? '', is_active: s.is_active })
const clean = (v) => Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x === '' ? null : x]))
const day = (v) => (v ? new Date(v).toLocaleDateString() : '—')
const pct = (v) => (v == null ? '—' : `${v}%`)

function Score({ v }) {
  if (v == null) return <span className="text-slate-400">no data</span>
  const tone = v >= 90 ? 'bg-green-200' : v >= 70 ? 'bg-amber-200' : 'bg-red-200'
  return <span className={`rounded px-2 py-0.5 text-xs font-semibold ${tone}`}>{v}</span>
}

function Documents({ supplier, canWrite, onClose, onChange }) {
  const [docs, setDocs] = useState([])
  const [f, setF] = useState({ doc_type: 'Licence', title: '', reference_no: '', issued_date: '', expiry_date: '' })
  const [file, setFile] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const load = () => api(`/suppliers/${supplier.id}/documents`).then(setDocs)
  useEffect(() => { load() }, [supplier.id])
  const upload = async (e) => {
    e.preventDefault(); setErr(''); setBusy(true)
    const fd = new FormData()
    Object.entries(f).forEach(([k, v]) => v !== '' && fd.append(k, v))
    fd.append('file', file)
    try { await api(`/suppliers/${supplier.id}/documents`, { method: 'POST', formData: fd }); setF({ ...f, title: '', reference_no: '', issued_date: '', expiry_date: '' }); setFile(null); e.target.reset(); load(); onChange() }
    catch (x) { setErr(x.message) } finally { setBusy(false) }
  }
  return (
    <div className="rounded-lg border bg-white p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">Documents – {supplier.name}</h2>
        <button className="text-sm underline" onClick={onClose}>Close</button>
      </div>
      <Table rows={docs} empty="No documents yet (licences, GMP certificates, quality agreements…)" columns={[
        { label: 'Type', key: 'doc_type' }, { label: 'Title', key: 'title' }, { label: 'Ref.', render: (r) => r.reference_no ?? '—' },
        { label: 'Expiry', render: (r) => (<span>{day(r.expiry_date)} <span className={`rounded px-2 py-0.5 text-xs ${VALID[r.validity] || ''}`}>{r.validity}</span></span>) },
        { label: 'Uploaded', render: (r) => `${day(r.uploaded_at)} by ${r.uploaded_by_name ?? '—'}` },
        { label: '', render: (r) => <button className="text-sm text-teal-700 underline" onClick={() => download(`/suppliers/documents/${r.id}/download`, r.file_name).catch((x) => setErr(x.message))}>Download</button> },
      ]} />
      {canWrite && (
        <form onSubmit={upload} className="grid gap-2 sm:grid-cols-3">
          <select className="input" value={f.doc_type} onChange={(e) => setF({ ...f, doc_type: e.target.value })}>{DOC_TYPES.map((t) => <option key={t}>{t}</option>)}</select>
          <input className="input" required placeholder="Title" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
          <input className="input" placeholder="Reference no." value={f.reference_no} onChange={(e) => setF({ ...f, reference_no: e.target.value })} />
          <label className="text-sm text-slate-600">Issued<input className="input mt-1" type="date" value={f.issued_date} onChange={(e) => setF({ ...f, issued_date: e.target.value })} /></label>
          <label className="text-sm text-slate-600">Expires<input className="input mt-1" type="date" value={f.expiry_date} onChange={(e) => setF({ ...f, expiry_date: e.target.value })} /></label>
          <input className="text-sm self-end" type="file" required accept=".pdf,.docx,.doc,.xlsx,.xls,.txt,.csv,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files[0])} />
          <div className="sm:col-span-3"><button className="btn" disabled={busy}>{busy ? 'Uploading…' : 'Upload document'}</button></div>
        </form>)}
      {err && <p className="text-sm text-red-600">{err}</p>}
    </div>
  )
}

export default function Suppliers() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [perf, setPerf] = useState({})
  const [q, setQ] = useState('')
  const [form, setForm] = useState(null) // null | 'new' | supplier
  const [docsFor, setDocsFor] = useState(null)
  const [err, setErr] = useState('')
  const load = () => {
    api(`/suppliers${q ? `?q=${encodeURIComponent(q)}` : ''}`).then(setRows)
    api('/suppliers/performance').then((p) => setPerf(Object.fromEntries(p.map((x) => [x.supplier_id, x]))))
  }
  useEffect(() => { load() }, [q])
  const write = can('supplier:write')
  const save = async (v) => {
    const body = clean({ is_active: true, ...v })
    if (form === 'new') await api('/suppliers', { method: 'POST', body })
    else await api(`/suppliers/${form.id}`, { method: 'PUT', body })
    setForm(null); load()
  }
  const toggle = async (s) => {
    setErr('')
    try { await api(`/suppliers/${s.id}`, { method: 'PUT', body: clean({ ...toForm(s), is_active: !s.is_active }) }); load() } catch (x) { setErr(x.message) }
  }
  return (
    <Page title="Suppliers" action={write && <button className="btn" onClick={() => setForm('new')}>Add supplier</button>}>
      <input className="input max-w-xs" placeholder="Search name or code…" value={q} onChange={(e) => setQ(e.target.value)} />
      {form && <CreateForm key={form === 'new' ? 'new' : form.id} fields={fields} initial={form === 'new' ? {} : toForm(form)} onCancel={() => setForm(null)} onSubmit={save} />}
      {docsFor && <Documents supplier={docsFor} canWrite={write} onClose={() => setDocsFor(null)} onChange={load} />}
      {err && <p className="text-sm text-red-600">{err}</p>}
      <Table rows={rows} columns={[
        { label: 'Code', key: 'code' }, { label: 'Name', key: 'name' }, { label: 'Contact', key: 'contact_person' },
        { label: 'Email', key: 'email' }, { label: 'License', key: 'license_no' },
        { label: 'Score', render: (r) => <Score v={perf[r.id]?.score} /> },
        { label: 'On-time', render: (r) => pct(perf[r.id]?.on_time_pct) },
        { label: 'Fill rate', render: (r) => pct(perf[r.id]?.fill_rate_pct) },
        { label: 'QC rejection', render: (r) => pct(perf[r.id]?.rejection_pct) },
        { label: 'Orders', render: (r) => perf[r.id]?.orders ?? 0 },
        { label: 'Status', render: (r) => <span className={r.is_active ? 'text-green-700' : 'text-red-600'}>{r.is_active ? 'Active' : 'Inactive'}</span> },
        { label: '', render: (r) => (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            <button onClick={() => setDocsFor(r)}>Documents{perf[r.id]?.documents_expiring ? ` (${perf[r.id].documents_expiring} expiring)` : ''}</button>
            {write && <><button onClick={() => setForm(r)}>Edit</button><button onClick={() => toggle(r)}>{r.is_active ? 'Deactivate' : 'Activate'}</button></>}
          </div>) },
      ]} />
      <p className="text-xs text-slate-500">Score = 40 % on-time delivery (needs an expected date on the PO) + 20 % fill rate + 40 % QC acceptance, from real receipts and QC decisions. “no data” until a supplier has delivered.</p>
    </Page>
  )
}
