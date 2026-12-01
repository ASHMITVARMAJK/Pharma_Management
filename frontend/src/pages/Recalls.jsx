import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, openFile } from '../api'
import { useAuth } from '../auth'
import { Page, Table } from '../components'
import { StepLine, useProgress } from '../approvals'
import { signed, useSettings, useSign } from '../esign'

const STATUS = { draft: 'bg-slate-200', pending_approval: 'bg-amber-200', in_progress: 'bg-red-200', closed: 'bg-green-200', cancelled: 'bg-slate-300', rejected: 'bg-slate-300' }
const CLASSES = { I: 'Class I – serious health risk or death', II: 'Class II – temporary / reversible health risk', III: 'Class III – unlikely to cause harm' }
const Badge = ({ s }) => <span className={`rounded px-2 py-0.5 text-xs ${STATUS[s] || ''}`}>{s.replace('_', ' ')}</span>
const when = (v) => (v ? new Date(v).toLocaleString() : '—')
const useAct = () => {
  const [err, setErr] = useState('')
  const run = async (fn) => { setErr(''); try { await fn(); return true } catch (x) { setErr(x.message); return false } }
  return [err, run, setErr]
}

/** Choose a batch, preview what a recall would cover, then create the draft. */
function NewRecall({ batchId, onDone, onCancel }) {
  const [q, setQ] = useState('')
  const [hits, setHits] = useState([])
  const [batch, setBatch] = useState(batchId ? { id: Number(batchId) } : null)
  const [imp, setImp] = useState(null)
  const [f, setF] = useState({ title: '', reason: '', classification: 'II' })
  const [err, run] = useAct()
  useEffect(() => { if (q.trim().length >= 2) api(`/stock/batches?q=${encodeURIComponent(q)}&in_stock_only=false`).then(setHits).catch(() => setHits([])); else setHits([]) }, [q])
  useEffect(() => { if (batch) run(async () => setImp(await api(`/recalls/impact?batch_id=${batch.id}`))) }, [batch])
  const create = (e) => {
    e.preventDefault()
    run(async () => { const r = await api('/recalls', { method: 'POST', body: { origin_batch_id: batch.id, ...f } }); onDone(r.id) })
  }
  return (
    <div className="space-y-3 rounded-lg border bg-white p-4">
      <h2 className="font-semibold">New recall</h2>
      {!batch && (<>
        <input className="input max-w-md" autoFocus placeholder="Find the batch: type a batch number…" value={q} onChange={(e) => setQ(e.target.value)} />
        <Table rows={hits} empty={q.length >= 2 ? 'No matching batch' : 'Type at least 2 characters'} columns={[
          { label: 'Batch', render: (b) => <button className="text-teal-700 underline" onClick={() => setBatch(b)}>{b.batch_number}</button> },
          { label: 'Material', render: (b) => `${b.material.code} – ${b.material.name}` }, { label: 'Status', key: 'status' }, { label: 'On hand', render: (b) => `${b.quantity} ${b.material.unit}` }]} />
      </>)}
      {err && <p className="text-sm text-red-600" role="alert">{err}</p>}
      {imp && (<>
        <p className="text-sm">Starting from <b>{imp.origin.batch_number}</b> ({imp.origin.material}). A recall would cover <b>{imp.totals.batches}</b> batch(es) and
          <b> {imp.totals.customers}</b> customer(s) who received <b>{imp.totals.shipped}</b> units; <b>{imp.totals.in_stock}</b> are in our stock.</p>
        <Table rows={imp.batches.map((b) => ({ ...b, id: b.batch_id }))} columns={[
          { label: 'Batch', key: 'batch_number' }, { label: 'Material', key: 'material' }, { label: 'Role', render: (b) => (b.role === 'source' ? 'source lot' : 'affected product') },
          { label: 'Status now', key: 'status' }, { label: 'In stock', render: (b) => `${b.quantity} ${b.unit}` }]} />
        <Table rows={imp.customers.map((c) => ({ ...c, id: c.customer_id }))} empty="Nothing was shipped to customers" columns={[
          { label: 'Customer', render: (c) => `${c.code} – ${c.name}` },
          { label: 'Received', render: (c) => c.shipments.map((s) => <div key={s.batch_id}>{s.batch_number}: <b>{s.shipped_qty}</b> <span className="text-xs text-slate-500">({s.dispatches.join(', ')})</span></div>) }]} />
        {imp.allocated_dispatches.length > 0 && <p className="rounded bg-amber-50 px-3 py-2 text-sm text-amber-900">On approval these unshipped dispatch orders will be cancelled: {imp.allocated_dispatches.join(', ')}.</p>}
        {imp.open_orders.length > 0 && <p className="rounded bg-amber-50 px-3 py-2 text-sm text-amber-900">These manufacturing orders have materials from the affected lot reserved or in use: {imp.open_orders.join(', ')} – review them.</p>}
        <form onSubmit={create} className="grid gap-3 sm:grid-cols-2">
          <input className="input" required minLength={3} maxLength={150} placeholder="Title (e.g. Impurity in lot X)" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
          <select className="input" value={f.classification} onChange={(e) => setF({ ...f, classification: e.target.value })}>{Object.entries(CLASSES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <textarea className="input sm:col-span-2" required minLength={10} maxLength={1000} rows={3} placeholder="Reason for the recall (what is wrong, how it was found)" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
          <div className="sm:col-span-2 flex gap-2"><button className="btn">Create draft recall</button><button type="button" className="btn-ghost" onClick={onCancel}>Cancel</button></div>
        </form>
      </>)}
      {!imp && <button className="btn-ghost" onClick={onCancel}>Cancel</button>}
    </div>
  )
}

function Customer({ r, c, active, canWrite, reload, run }) {
  const [method, setMethod] = useState('letter')
  const [note, setNote] = useState('')
  const [vals, setVals] = useState({})
  const set = (sid, k, v) => setVals((p) => ({ ...p, [sid]: { ...p[sid], [k]: v } }))
  const val = (s, k) => vals[s.id]?.[k] ?? s[k]
  const post = (path, body) => run(async () => { await api(`/recalls/${r.id}/${path}`, { method: 'POST', body }); await reload() })
  return (
    <div className="space-y-2 rounded border p-3">
      <div className="flex flex-wrap items-center gap-3">
        <b>{c.code} – {c.name}</b> <Badge s={c.status === 'accounted' ? 'closed' : c.status === 'pending' ? 'draft' : 'in_progress'} />
        <span className="text-xs text-slate-500">{c.status}{c.notified_at && ` · notified by ${c.notify_method} ${when(c.notified_at)}${c.notified_by ? ` (${c.notified_by})` : ''}`}{c.acknowledged_at && ` · acknowledged ${when(c.acknowledged_at)}`}</span>
        <button className="text-sm text-teal-700 underline" onClick={() => run(() => openFile(`/recalls/${r.id}/customers/${c.id}/notice.pdf`))}>Recall notice (PDF)</button>
      </div>
      {active && canWrite && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <select className="input w-auto" value={method} onChange={(e) => setMethod(e.target.value)} aria-label="How the customer was told">
            <option value="letter">Letter</option><option value="phone">Phone</option><option value="visit">Visit</option><option value="email">E-mail (sent by the system)</option></select>
          <input className="input w-56" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
          <button className="btn-ghost" onClick={() => post(`customers/${c.id}/notify`, { method, note: note || null })}>{c.status === 'pending' ? 'Record notification' : 'Notify again'}</button>
          {c.status !== 'pending' && c.status !== 'accounted' && <button className="btn-ghost" onClick={() => post(`customers/${c.id}/acknowledge`, {})}>Mark acknowledged</button>}
        </div>)}
      <Table rows={c.shipments} columns={[
        { label: 'Batch', key: 'batch_number' }, { label: 'Shipped', render: (s) => <span>{s.shipped_qty} <span className="text-xs text-slate-500">{s.dispatch_numbers}</span></span> },
        { label: 'Returned', render: (s) => (active && canWrite && c.status !== 'pending' ? <input className="input w-20" type="number" min="0" step="any" value={val(s, 'returned_qty')} onChange={(e) => set(s.id, 'returned_qty', e.target.value)} /> : s.returned_qty) },
        { label: 'Destroyed', render: (s) => (active && canWrite && c.status !== 'pending' ? <input className="input w-20" type="number" min="0" step="any" value={val(s, 'destroyed_qty')} onChange={(e) => set(s.id, 'destroyed_qty', e.target.value)} /> : s.destroyed_qty) },
        { label: 'Unrecoverable', render: (s) => (active && canWrite && c.status !== 'pending' ? <input className="input w-20" type="number" min="0" step="any" value={val(s, 'unrecoverable_qty')} onChange={(e) => set(s.id, 'unrecoverable_qty', e.target.value)} /> : s.unrecoverable_qty) },
        { label: 'Note', render: (s) => (active && canWrite && c.status !== 'pending' ? <input className="input w-44" placeholder="why unrecoverable…" value={val(s, 'note') ?? ''} onChange={(e) => set(s.id, 'note', e.target.value)} /> : s.note ?? '') },
        { label: 'Outstanding', render: (s) => <b className={s.outstanding > 0 ? 'text-red-700' : 'text-green-700'}>{s.outstanding}</b> },
        { label: '', render: (s) => active && canWrite && c.status !== 'pending' && (
          <button className="text-sm text-teal-700 underline" onClick={() => post(`shipments/${s.id}/response`, { returned_qty: Number(val(s, 'returned_qty') || 0), destroyed_qty: Number(val(s, 'destroyed_qty') || 0),
            unrecoverable_qty: Number(val(s, 'unrecoverable_qty') || 0), note: val(s, 'note') || null })}>Save</button>) },
      ]} />
    </div>
  )
}

function Detail({ id, onChange }) {
  const { can } = useAuth()
  const policy = useSettings()
  const [ask, dialog] = useSign()
  const [r, setR] = useState(null)
  const [err, run, setErr] = useAct()
  const [auth, setAuth] = useState({ notified_on: new Date().toISOString().slice(0, 10), reference: '', notes: '' })
  const [eff, setEff] = useState('')
  const rows = useMemo(() => (r ? [r] : []), [r])
  const prog = useProgress('recall', rows)
  const load = async () => { setR(await api(`/recalls/${id}`)) }
  const reload = async () => { await load(); onChange() }
  useEffect(() => { load() }, [id])
  if (!r) return null
  const write = can('recall:write')
  const active = r.status === 'in_progress'
  const p = prog[r.id]
  const post = (path, body) => run(async () => { await api(`/recalls/${id}/${path}`, { method: 'POST', body }); await reload() })
  const decide = (action) => run(async () => {
    let comment = null
    if (action === 'reject') { comment = window.prompt('Reason for rejection (required):'); if (!comment || !comment.trim()) return }
    const call = (pw) => api(`/recalls/${id}/${action}`, { method: 'POST', body: { password: pw || undefined, comment } })
    if (p?.requires_signature) await signed(ask, { meaning: `${action === 'approve' ? 'Approve' : 'Reject'} – recall`, record: r.recall_number }, call)
    else await call()
    await reload()
  })
  const close = () => run(async () => {
    const call = (pw) => api(`/recalls/${id}/close`, { method: 'POST', body: { effectiveness_notes: eff, password: pw || undefined } })
    if (policy.esign_recalls) await signed(ask, { meaning: 'Recall closed – effectiveness verified', record: r.recall_number }, call)
    else await call()
    await reload()
  })
  const disposition = (b, action) => {
    const reason = action === 'hold' ? '' : window.prompt(action === 'destroy' ? 'Reason / witness for destruction (required):' : 'Why may this go back for QC re-testing? (required):')
    if (action !== 'hold' && !(reason && reason.trim())) return
    post(`batches/${b.id}/disposition`, { action, reason: reason || null })
  }
  const t = r.totals
  return (
    <div className="space-y-4 rounded-lg border bg-white p-4">
      {dialog}
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold">{r.recall_number} – {r.title}</h2><Badge s={r.status} />
        <span className="rounded bg-slate-100 px-2 py-0.5 text-xs">Class {r.classification}</span>
        <button className="text-sm text-teal-700 underline" onClick={() => run(() => openFile(`/recalls/${id}/report.pdf`))}>Report (PDF)</button>
      </div>
      <p className="text-sm text-slate-700">{r.reason}</p>
      <p className="text-xs text-slate-500">Started from batch {r.origin.batch_number} ({r.origin.material}) · raised by {r.created_by_name} {when(r.created_at)}{r.started_at && ` · initiated ${when(r.started_at)}`}{r.closed_at && ` · closed ${when(r.closed_at)} by ${r.closed_by_name}`}</p>
      {err && <p className="text-sm text-red-600" role="alert">{err}</p>}

      <div className="flex flex-wrap items-center gap-3">
        {r.status === 'draft' && write && (<>
          <button className="btn-ghost" onClick={() => post('refresh')}>Refresh scope</button>
          <button className="btn" onClick={() => post('submit')}>Submit for approval</button></>)}
        {r.status === 'pending_approval' && (<>
          <div><span className="text-sm">Waiting for approval</span><StepLine p={p} /></div>
          {p?.can_act && (<><button className="btn" onClick={() => decide('approve')}>Approve{p.requires_signature ? ' (sign)' : ''}</button><button className="btn-ghost" onClick={() => decide('reject')}>Reject</button></>)}</>)}
        {['draft', 'pending_approval'].includes(r.status) && write && <button className="btn-ghost" onClick={() => window.confirm('Cancel this recall?') && post('cancel')}>Cancel recall</button>}
      </div>
      {r.status === 'pending_approval' && <p className="text-xs text-slate-500">When approved, every batch below is put on <b>recall hold</b> (nothing can be dispatched or released) and unshipped dispatch orders that include them are cancelled.</p>}

      <div className="grid gap-3 text-sm sm:grid-cols-3 lg:grid-cols-6">
        {[['Shipped', t.shipped], ['Returned', t.returned], ['Destroyed', t.destroyed], ['Unrecoverable', t.unrecoverable], ['Outstanding', t.outstanding], ['Accounted for', t.accounted_pct == null ? '—' : `${t.accounted_pct}%`]].map(([k, v]) => (
          <div key={k} className="rounded border bg-slate-50 p-2"><div className="text-xs text-slate-500">{k}</div><div className={`text-lg font-semibold ${k === 'Outstanding' && v > 0 ? 'text-red-700' : ''}`}>{v}</div></div>))}
      </div>

      <section className="space-y-2"><h3 className="font-semibold">Batches and stock we hold</h3>
        <Table rows={r.batches} columns={[
          { label: 'Batch', key: 'batch_number' }, { label: 'Material', key: 'material' }, { label: 'Role', render: (b) => (b.role === 'source' ? 'source lot' : 'affected') },
          { label: 'Before', key: 'status_before' }, { label: 'Now', render: (b) => `${b.current_status} · ${b.current_qty} ${b.unit}` },
          { label: 'Disposition', render: (b) => (<span>{b.disposition}{b.disposition_note && <div className="text-xs text-slate-500">{b.disposition_note}</div>}</span>) },
          { label: '', render: (b) => active && write && (
            <div className="flex flex-wrap gap-3 text-sm text-teal-700 underline">
              <button onClick={() => disposition(b, 'destroy')}>Destroy</button><button onClick={() => disposition(b, 'hold')}>Keep on hold</button>
              {can('recall:approve') && <button onClick={() => disposition(b, 'requalify')}>Back to QC re-test</button>}</div>) },
        ]} /></section>

      <section className="space-y-2"><h3 className="font-semibold">Customers ({t.customers_notified}/{t.customers} notified, {t.customers_accounted} fully accounted)</h3>
        {r.customers.length === 0 && <p className="text-sm text-slate-500">Nothing was shipped to customers.</p>}
        {r.customers.map((c) => <Customer key={c.id} r={r} c={c} active={active} canWrite={write} reload={reload} run={run} />)}</section>

      <section className="space-y-2"><h3 className="font-semibold">Regulatory authority</h3>
        {r.authority.notified_on ? <p className="text-sm">Notified on {r.authority.notified_on}{r.authority.reference && `, reference ${r.authority.reference}`}. {r.authority.notes}</p>
          : <p className="text-sm text-slate-500">{['I', 'II'].includes(r.classification) ? `Required before closing a Class ${r.classification} recall.` : 'Not recorded.'}</p>}
        {['pending_approval', 'in_progress'].includes(r.status) && write && (
          <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); post('authority', { notified_on: auth.notified_on, reference: auth.reference || null, notes: auth.notes || null }) }}>
            <input className="input w-40" type="date" required value={auth.notified_on} onChange={(e) => setAuth({ ...auth, notified_on: e.target.value })} />
            <input className="input w-44" placeholder="Authority reference" value={auth.reference} onChange={(e) => setAuth({ ...auth, reference: e.target.value })} />
            <input className="input w-64" placeholder="Notes" value={auth.notes} onChange={(e) => setAuth({ ...auth, notes: e.target.value })} />
            <button className="btn-ghost">Record</button></form>)}</section>

      {active && can('recall:approve') && (
        <section className="space-y-2 border-t pt-3"><h3 className="font-semibold">Close the recall</h3>
          {r.close_blockers.length > 0 && <ul className="list-disc space-y-0.5 pl-5 text-sm text-amber-900">{r.close_blockers.map((b) => <li key={b}>{b}</li>)}</ul>}
          <textarea className="input" rows={2} minLength={10} placeholder="Effectiveness check: how do you know the recall worked? (required)" value={eff} onChange={(e) => setEff(e.target.value)} />
          <button className="btn" disabled={!r.can_close || eff.trim().length < 10} onClick={close}>Close recall{policy.esign_recalls ? ' (sign)' : ''}</button>
          <span className="ml-2 text-xs text-slate-500">Closing needs someone other than the person who raised the recall.</span></section>)}
      {r.effectiveness_notes && <p className="text-sm"><b>Effectiveness check:</b> {r.effectiveness_notes}</p>}

      <section className="space-y-1"><h3 className="font-semibold">Timeline</h3>
        <ul className="divide-y rounded border text-sm">{[...r.events].reverse().map((e, i) => (
          <li key={i} className="flex flex-wrap gap-x-3 px-3 py-1"><span className="text-slate-500">{when(e.at)}</span><b>{e.event.replace(/_/g, ' ')}</b><span>{e.detail}</span><span className="text-slate-500">{e.user}</span></li>))}</ul></section>
    </div>
  )
}

export default function Recalls() {
  const { can } = useAuth()
  const [params, setParams] = useSearchParams()
  const [rows, setRows] = useState([])
  const [status, setStatus] = useState('')
  const [open, setOpen] = useState(null)
  const [adding, setAdding] = useState(params.get('new') ? params.get('new') : false)
  const load = () => api(`/recalls${status ? `?status=${status}` : ''}`).then(setRows)
  useEffect(() => { load() }, [status])
  const startNew = () => { setOpen(null); setAdding(true) }
  return (
    <Page title="Product recalls" action={can('recall:write') && <button className="btn" onClick={startNew}>New recall</button>}>
      <p className="text-sm text-slate-600">A recall puts every affected batch on hold, tracks each customer through notification, acknowledgement and return, and ends with an effectiveness check and a report.
        To start one, search for the batch here, or use <i>Start recall</i> from the Traceability or Scan page.</p>
      <select className="input max-w-xs" value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">All statuses</option>{Object.keys(STATUS).map((s) => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}</select>
      {adding && <NewRecall batchId={typeof adding === 'string' ? adding : null} onCancel={() => { setAdding(false); setParams({}) }} onDone={(id) => { setAdding(false); setParams({}); setOpen(id); load() }} />}
      {open && <Detail key={open} id={open} onChange={load} />}
      <Table rows={rows} empty="No recalls" columns={[
        { label: 'No.', render: (r) => <button className="text-teal-700 underline" onClick={() => { setAdding(false); setOpen(r.id); window.scrollTo({ top: 0 }) }}>{r.recall_number}</button> },
        { label: 'Title', key: 'title' }, { label: 'Class', key: 'classification' }, { label: 'Status', render: (r) => <Badge s={r.status} /> },
        { label: 'From batch', key: 'origin_batch' }, { label: 'Batches', key: 'batches' }, { label: 'Customers', key: 'customers' },
        { label: 'Shipped', key: 'shipped' }, { label: 'Outstanding', render: (r) => (r.status === 'in_progress' && r.outstanding > 0 ? <b className="text-red-700">{r.outstanding}</b> : r.outstanding) },
        { label: 'Raised', render: (r) => when(r.created_at) },
      ]} />
    </Page>
  )
}
