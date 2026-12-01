import { useEffect, useState } from 'react'
import { api } from '../api'
import { Page, Table } from '../components'
import { qs } from '../filters'

const TYPES = { purchase_order: 'Purchase order', requisition: 'Requisition', production_plan: 'Production plan', formulation: 'Formulation',
  manufacturing_order: 'Manufacturing order', inspection: 'QC inspection', document_version: 'SOP / document version' }
const when = (v) => new Date(v).toLocaleString()

export default function Signatures() {
  const [rows, setRows] = useState([])
  const [type, setType] = useState('')
  const [recordId, setRecordId] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [res, setRes] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const load = () => api(`/signatures${qs({ entity_type: type, entity_id: recordId, date_from: from, date_to: to })}`).then(setRows).catch((x) => setErr(x.message))
  useEffect(() => { load() }, [type, recordId, from, to])
  const verify = async () => {
    setBusy(true); setErr('')
    try { setRes(await api('/signatures/verify')) } catch (x) { setErr(x.message) } finally { setBusy(false) }
  }
  const bad = new Set([...(res?.chain_problems ?? []).map((p) => p.id), ...(res?.record_changed_since_signing ?? []), ...(res?.record_missing ?? [])])
  return (
    <Page title="Electronic signatures" action={<button className="btn" onClick={verify} disabled={busy}>{busy ? 'Verifying…' : 'Verify integrity'}</button>}>
      <p className="text-sm text-slate-600">Every signature is applied with the signer’s password, records who signed, what it meant and when, is tied to the exact content of the record, and can never be edited or deleted.
        <b> Verify integrity</b> re-computes the whole chain and checks each signed record against what was signed.</p>
      {err && <p className="text-sm text-red-600" role="alert">{err}</p>}
      {res && (
        <div className={`max-w-3xl rounded-lg border p-3 text-sm ${res.ok ? 'border-green-300 bg-green-50 text-green-900' : 'border-red-300 bg-red-50 text-red-900'}`} role="status">
          {res.ok
            ? <>✓ <b>{res.total}</b> signature(s) verified: the chain is unbroken and every record still matches what was signed.</>
            : (<div className="space-y-1">
              <div>✗ <b>Problems found</b> among {res.total} signature(s):</div>
              {res.chain_problems.map((p) => <div key={p.id}>• Signature #{p.id}: {p.reason}</div>)}
              {res.record_changed_since_signing.length > 0 && <div>• Record changed after it was signed (signature #{res.record_changed_since_signing.join(', #')})</div>}
              {res.record_missing.length > 0 && <div>• Signed record no longer exists (signature #{res.record_missing.join(', #')})</div>}
            </div>)}
        </div>)}
      <div className="flex flex-wrap gap-2">
        <select className="input max-w-xs" aria-label="Record type" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All record types</option>{Object.entries(TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <input className="input w-36" type="number" min="1" placeholder="Record id" value={recordId} onChange={(e) => setRecordId(e.target.value)} />
        <label className="flex items-center gap-1 text-sm text-slate-600">From <input className="input" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label className="flex items-center gap-1 text-sm text-slate-600">To <input className="input" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
      </div>
      <Table rows={rows} empty="No signatures yet" columns={[
        { label: '#', render: (r) => <span className={bad.has(r.id) ? 'font-bold text-red-700' : ''}>{r.id}{bad.has(r.id) ? ' ✗' : ''}</span> },
        { label: 'Signed', render: (r) => when(r.signed_at) },
        { label: 'Signer', render: (r) => (<span>{r.signer_name}<div className="text-xs text-slate-500">{r.employee_code}{r.designation ? ` · ${r.designation}` : ''}{r.department ? ` · ${r.department}` : ''}</div></span>) },
        { label: 'Meaning', key: 'meaning' },
        { label: 'Record', render: (r) => (<span>{r.entity_label ?? `#${r.entity_id}`}<div className="text-xs text-slate-500">{TYPES[r.entity_type] ?? r.entity_type} #{r.entity_id}</div></span>) },
        { label: 'Comment', render: (r) => r.comment ?? '—' },
        { label: 'Hash', render: (r) => <code className="text-xs" title={`signature ${r.signature_hash}\ncontent ${r.content_hash}`}>{r.signature_hash.slice(0, 10)}…</code> },
      ]} />
    </Page>
  )
}
