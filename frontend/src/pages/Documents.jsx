import { useEffect, useState } from 'react'
import { api, download } from '../api'
import { useAuth } from '../auth'
import { Page, Table } from '../components'
import { SignatureBlock, signed, useSettings, useSign } from '../esign'

const CATEGORIES = ['SOP', 'Manufacturing', 'Quality', 'Regulatory', 'Inspection', 'Training', 'Other']
const REGULATORY = ['Regulatory', 'Inspection']
const COLORS = { draft: 'bg-slate-200', in_review: 'bg-amber-200', approved: 'bg-green-200', rejected: 'bg-red-200', superseded: 'bg-slate-300' }
const Badge = ({ s }) => <span className={`rounded px-2 py-0.5 text-xs ${COLORS[s] || ''}`}>{s.replace('_', ' ')}</span>
const day = (v) => (v ? new Date(v).toLocaleDateString() : '—')
const size = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`)

function NewDoc({ departments, onDone, onCancel }) {
  const [f, setF] = useState({ title: '', category: 'SOP', confidentiality: 'general', department_id: '', description: '', change_summary: '', authority: '', reference_no: '', valid_until: '' })
  const [file, setFile] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e) => {
    e.preventDefault(); setErr(''); setBusy(true)
    const fd = new FormData()
    Object.entries(f).forEach(([k, v]) => v !== '' && fd.append(k, v))
    fd.append('file', file)
    try { await api('/documents', { method: 'POST', formData: fd }); onDone() } catch (x) { setErr(x.message) } finally { setBusy(false) }
  }
  return (
    <form onSubmit={submit} className="rounded-lg border bg-white p-4 grid gap-3 sm:grid-cols-2">
      <input className="input sm:col-span-2" required placeholder="Title" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
      <select className="input" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select>
      <select className="input" value={f.confidentiality} onChange={(e) => setF({ ...f, confidentiality: e.target.value })}>
        <option value="general">General access</option><option value="restricted">Restricted (limited roles)</option></select>
      <select className="input" value={f.department_id} onChange={(e) => setF({ ...f, department_id: e.target.value })}>
        <option value="">Owning department…</option>{departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
      <input className="input" placeholder="Description" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
      {REGULATORY.includes(f.category) && (
        <>
          <input className="input" placeholder="Authority / inspecting body (e.g. State FDA)" value={f.authority} onChange={(e) => setF({ ...f, authority: e.target.value })} />
          <input className="input" placeholder="Licence / inspection reference no." value={f.reference_no} onChange={(e) => setF({ ...f, reference_no: e.target.value })} />
          <label className="text-sm text-slate-600 sm:col-span-2">Valid until / response due / next review
            <input className="input mt-1" type="date" value={f.valid_until} onChange={(e) => setF({ ...f, valid_until: e.target.value })} /></label>
        </>)}
      <input className="input sm:col-span-2" placeholder="Change summary (optional for v1)" value={f.change_summary} onChange={(e) => setF({ ...f, change_summary: e.target.value })} />
      <input className="sm:col-span-2 text-sm" type="file" required accept=".pdf,.docx,.doc,.xlsx,.xls,.txt,.csv,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files[0])} />
      <p className="sm:col-span-2 text-xs text-slate-500">Allowed: PDF, Word, Excel, text/CSV, PNG/JPG – up to 10 MB. The new document starts as a draft and must be submitted and approved before others can use it.</p>
      {err && <p className="sm:col-span-2 text-sm text-red-600">{err}</p>}
      <div className="sm:col-span-2 flex gap-2"><button className="btn" disabled={busy}>{busy ? 'Uploading…' : 'Upload as draft'}</button><button type="button" className="btn-ghost" onClick={onCancel}>Cancel</button></div>
    </form>
  )
}

function Detail({ doc, trained, reload }) {
  const { user, can } = useAuth()
  const [err, setErr] = useState('')
  const [status, setStatus] = useState(null)
  const [summary, setSummary] = useState('')
  const [file, setFile] = useState(null)
  const policy = useSettings()
  const [ask, dialog] = useSign()
  const run = async (fn) => { setErr(''); try { await fn(); await reload() } catch (x) { setErr(x.message) } }
  const review = (v, decision) => {
    const comment = window.prompt(decision === 'rejected' ? 'Reason for rejection (required):' : 'Comment (optional):') ?? null
    if (comment === null || (decision === 'rejected' && !comment.trim())) return
    const call = (pw) => api(`/documents/versions/${v.id}/review`, { method: 'POST', body: { decision, comment: comment || null, password: pw || undefined } })
    run(() => (policy.esign_documents
      ? signed(ask, { meaning: decision === 'approved' ? 'Approved for use' : 'Rejected', record: `${doc.doc_number} v${v.version_no}` }, call)
      : call()))
  }
  const acknowledge = () => run(() => {
    const call = (pw) => api(`/documents/${doc.id}/acknowledge`, { method: 'POST', body: pw ? { password: pw } : undefined })
    return policy.esign_training ? signed(ask, { meaning: 'Read and understood', record: `${doc.doc_number} v${cur.version_no}` }, call) : call()
  })
  const upload = (e) => {
    e.preventDefault()
    const fd = new FormData(); fd.append('change_summary', summary); fd.append('file', file)
    run(async () => { await api(`/documents/${doc.id}/versions`, { method: 'POST', formData: fd }); setSummary(''); setFile(null); e.target.reset() })
  }
  const cur = doc.current_version
  const needsAck = cur && !trained.has(`${doc.doc_number}:${cur.version_no}`)
  return (
    <div className="rounded-lg border bg-slate-50 p-4 space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <b>{doc.doc_number} – {doc.title}</b>
        {doc.confidentiality === 'restricted' && <span className="rounded bg-purple-200 px-2 py-0.5 text-xs">restricted</span>}
        {cur && needsAck && <button className="btn" onClick={acknowledge}>I have read v{cur.version_no}{policy.esign_training ? ' (sign)' : ''}</button>}
        {cur && !needsAck && <span className="text-xs text-green-700">✓ You acknowledged v{cur.version_no}</span>}
        {cur && can('docs:write') && <button className="btn-ghost" onClick={() => run(async () => setStatus(await api(`/documents/${doc.id}/training-status`)))}>Training status</button>}
      </div>
      {doc.description && <p className="text-sm text-slate-600">{doc.description}</p>}
      {dialog}
      {err && <p className="text-sm text-red-600">{err}</p>}
      <Table rows={[...doc.versions].reverse()} columns={[
        { label: 'Ver.', key: 'version_no' }, { label: 'Status', render: (v) => <Badge s={v.status} /> },
        { label: 'File', render: (v) => `${v.file_name} (${size(v.size)})` }, { label: 'Change', render: (v) => v.change_summary ?? '—' },
        { label: 'Uploaded', render: (v) => `${v.uploaded_by_name ?? '?'}, ${day(v.uploaded_at)}` },
        { label: 'Reviewed', render: (v) => (<div>{v.reviewed_by ? `${v.reviewed_by_name}, ${day(v.reviewed_at)}${v.review_comment ? ` – “${v.review_comment}”` : ''}` : '—'}
          {v.reviewed_by && <SignatureBlock type="document_version" id={v.id} only={/^(Approved|Rejected)/} />}</div>) },
        { label: 'Effective', render: (v) => day(v.effective_date) },
        { label: '', render: (v) => (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            <button onClick={() => run(() => download(`/documents/versions/${v.id}/download`, v.file_name))}>Download</button>
            {v.status === 'draft' && v.uploaded_by === user.id && can('docs:write') && <button onClick={() => run(() => api(`/documents/versions/${v.id}/submit`, { method: 'POST' }))}>Submit for review</button>}
            {v.status === 'in_review' && can('docs:approve') && <><button onClick={() => review(v, 'approved')}>Approve</button><button onClick={() => review(v, 'rejected')}>Reject</button></>}
          </div>) },
      ]} />
      {!doc.open_version && can('docs:write') && (
        <form onSubmit={upload} className="flex flex-wrap items-center gap-2">
          <input className="input max-w-sm" required placeholder="What changed in the new version?" value={summary} onChange={(e) => setSummary(e.target.value)} />
          <input type="file" required className="text-sm" accept=".pdf,.docx,.doc,.xlsx,.xls,.txt,.csv,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files[0])} />
          <button className="btn">Upload new version</button>
        </form>)}
      {doc.open_version && <p className="text-xs text-slate-500">Version {doc.open_version.version_no} is {doc.open_version.status.replace('_', ' ')}; finish or reject it before uploading another.</p>}
      {status && (
        <div className="text-sm"><b>Training on {status.document} v{status.version_no}</b>: {status.employees.filter((e) => e.trained).length} of {status.employees.length} employees
          <ul className="mt-1 columns-2 sm:columns-3">{status.employees.map((e) => (
            <li key={e.user_id} className={e.trained ? 'text-green-700' : 'text-red-600'}>{e.trained ? '✓' : '✗'} {e.name}
              {!e.trained && <button className="ml-2 underline text-teal-700" onClick={() => run(async () => { await api(`/documents/${doc.id}/training`, { method: 'POST', body: { user_id: e.user_id } }); setStatus(await api(`/documents/${doc.id}/training-status`)) })}>record</button>}</li>))}</ul>
        </div>)}
    </div>
  )
}

export default function Documents() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [q, setQ] = useState('')
  const [cat, setCat] = useState('')
  const [dept, setDept] = useState('')
  const [open, setOpen] = useState(null)
  const [adding, setAdding] = useState(false)
  const [departments, setDepartments] = useState([])
  const [trained, setTrained] = useState(new Set())
  const load = async () => {
    const p = new URLSearchParams({ ...(q && { q }), ...(cat && { category: cat }), ...(dept && { department_id: dept }) })
    setRows(await api(`/documents?${p}`))
    setTrained(new Set((await api('/documents/training/me')).map((t) => `${t.document}:${t.version_no}`)))
  }
  useEffect(() => { load() }, [q, cat, dept])
  useEffect(() => { api('/departments').then(setDepartments) }, [])
  const doc = rows.find((r) => r.id === open)
  return (
    <Page title="Documents & SOPs" action={can('docs:write') && <button className="btn" onClick={() => setAdding(true)}>Upload document</button>}>
      <div className="flex gap-2">
        <input className="input max-w-xs" placeholder="Search title or number…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="input max-w-xs" value={cat} onChange={(e) => setCat(e.target.value)}><option value="">All categories</option>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select>
        <select className="input max-w-xs" aria-label="Filter by department" value={dept} onChange={(e) => setDept(e.target.value)}>
          <option value="">All departments</option>{departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
      </div>
      {adding && <NewDoc departments={departments} onCancel={() => setAdding(false)} onDone={() => { setAdding(false); load() }} />}
      {doc && <Detail key={doc.id + ':' + doc.versions.length + doc.versions.map((v) => v.status).join()} doc={doc} trained={trained} reload={load} />}
      <Table rows={rows} empty="No documents" columns={[
        { label: 'No.', key: 'doc_number' }, { label: 'Title', key: 'title' }, { label: 'Category', key: 'category' },
        { label: 'Current version', render: (r) => (r.current_version ? `v${r.current_version.version_no} (effective ${day(r.current_version.effective_date)})` : <span className="text-slate-400">none approved</span>) },
        { label: 'Authority / due', render: (r) => (r.authority || r.valid_until ? (
          <span>{r.authority}{r.reference_no ? ` · ${r.reference_no}` : ''}{r.valid_until && <span className={new Date(r.valid_until) < new Date() ? ' text-red-600' : ''}> · due {day(r.valid_until)}</span>}</span>) : '') },
        { label: 'Pending', render: (r) => (r.open_version ? <Badge s={r.open_version.status} /> : '') },
        { label: '', render: (r) => <button className="text-sm text-teal-700 underline" onClick={() => setOpen(r.id)}>Open</button> },
      ]} />
    </Page>
  )
}
