import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { Page, Table } from '../components'
import { signed, useSettings, useSign } from '../esign'

const COLORS = { pending: 'bg-amber-200', tested: 'bg-blue-200', approved: 'bg-green-200', rejected: 'bg-red-200',
  open: 'bg-amber-200', investigating: 'bg-blue-200', closed: 'bg-slate-300', done: 'bg-blue-200', verified: 'bg-green-200' }
const Badge = ({ s }) => <span className={`rounded px-2 py-0.5 text-xs ${COLORS[s] || 'bg-slate-200'}`}>{s}</span>
const useAct = () => {
  const [err, setErr] = useState('')
  const run = async (fn) => { setErr(''); try { await fn(); return true } catch (x) { setErr(x.message); return false } }
  return [err, run]
}

function InspectionDetail({ id, onChange }) {
  const { can } = useAuth()
  const policy = useSettings()
  const [ask, dialog] = useSign()
  const [ins, setIns] = useState(null)
  const [vals, setVals] = useState({})
  const [remarks, setRemarks] = useState('')
  const [err, run] = useAct()
  const load = () => api('/quality/inspections').then((all) => {
    const i = all.find((x) => x.id === id); setIns(i)
    setVals(Object.fromEntries(i.results.map((r) => [r.parameter.id, r.parameter.kind === 'numeric' ? String(r.value) : String(r.passed)])))
  })
  useEffect(() => { load() }, [id])
  if (!ins) return null
  const locked = !['pending', 'tested'].includes(ins.status)
  const save = () => run(async () => {
    const body = ins.template.parameters.filter((p) => vals[p.id] !== undefined && vals[p.id] !== '').map((p) =>
      p.kind === 'numeric' ? { parameter_id: p.id, value: Number(vals[p.id]) } : { parameter_id: p.id, passed: vals[p.id] === 'true' })
    await api(`/quality/inspections/${id}/results`, { method: 'PUT', body }); await load(); onChange()
  })
  const decide = (decision) => run(async () => {
    const call = (pw) => api(`/quality/inspections/${id}/decision`, { method: 'POST', body: { decision, remarks: remarks || null, password: pw || undefined } })
    if (policy.esign_inspections) await signed(ask, { meaning: decision === 'approved' ? 'Approved for release' : 'Rejected', record: ins.inspection_number }, call)
    else await call()
    await load(); onChange()
  })
  const res = Object.fromEntries(ins.results.map((r) => [r.parameter.id, r]))
  return (
    <div className="rounded-lg border bg-white p-4 space-y-3">
      <div className="flex justify-between"><b>{ins.inspection_number} <Badge s={ins.status} /></b>
        <span className="text-sm text-slate-500">{ins.batch ? `${ins.batch.batch_number} – ${ins.batch.material.name}` : `In-process (MO #${ins.mo_id})`} · {ins.template.name}</span></div>
      <table className="w-full text-sm">
        <thead><tr><th className="th">Parameter</th><th className="th">Limits</th><th className="th">Result</th><th className="th" /></tr></thead>
        <tbody>{ins.template.parameters.map((p) => (
          <tr key={p.id} className="border-t">
            <td className="td">{p.name}</td>
            <td className="td text-slate-500">{p.kind === 'numeric' ? `${p.min_value ?? '−∞'} to ${p.max_value ?? '∞'} ${p.unit ?? ''}` : 'pass / fail'}</td>
            <td className="td">{p.kind === 'numeric'
              ? <input className="input w-28" type="number" step="any" disabled={locked} value={vals[p.id] ?? ''} onChange={(e) => setVals({ ...vals, [p.id]: e.target.value })} />
              : <select className="input w-28" disabled={locked} value={vals[p.id] ?? ''} onChange={(e) => setVals({ ...vals, [p.id]: e.target.value })}>
                  <option value="">—</option><option value="true">Pass</option><option value="false">Fail</option></select>}</td>
            <td className="td">{res[p.id] && (res[p.id].passed ? <span className="text-green-700">✓ pass</span> : <span className="text-red-600">✗ fail</span>)}</td>
          </tr>))}</tbody>
      </table>
      {dialog}
      {err && <p className="text-sm text-red-600">{err}</p>}
      {!locked && can('quality:write') && <button className="btn" onClick={save}>Save results</button>}
      {ins.status === 'tested' && can('quality:approve') && (
        <div className="flex gap-2 items-center">
          <input className="input max-w-xs" placeholder="Remarks (required to reject)" value={remarks} onChange={(e) => setRemarks(e.target.value)} />
          <button className="btn" onClick={() => decide('approved')}>Approve{ins.batch ? ' & release' : ''}</button>
          <button className="btn-ghost" onClick={() => decide('rejected')}>Reject</button>
        </div>)}
      {ins.remarks && <p className="text-sm text-slate-600">Remarks: {ins.remarks}</p>}
    </div>
  )
}

function Inspections() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [pending, setPending] = useState([])
  const [templates, setTemplates] = useState([])
  const [open, setOpen] = useState(null)
  const [pick, setPick] = useState({})
  const [running, setRunning] = useState([])
  const [err, run] = useAct()
  const load = () => {
    api('/quality/inspections').then(setRows); api('/quality/inspections/pending-batches').then(setPending)
    api('/quality/inspections/running-orders').then(setRunning)
  }
  useEffect(() => { load(); api('/quality/templates').then(setTemplates) }, [])
  const start = (b) => run(async () => {
    const i = await api('/quality/inspections', { method: 'POST', body: { template_id: Number(pick[b.id]), batch_id: b.id } })
    load(); setOpen(i.id)
  })
  const startMo = (m) => run(async () => {
    const i = await api('/quality/inspections', { method: 'POST', body: { template_id: Number(pick[`mo${m.id}`]), mo_id: m.id } })
    load(); setOpen(i.id)
  })
  return (
    <div className="space-y-4">
      {err && <p className="text-sm text-red-600">{err}</p>}
      {running.length > 0 && (
        <section>
          <h2 className="font-semibold mb-2">In-process checks – running manufacturing orders ({running.length})</h2>
          <Table rows={running} columns={[
            { label: 'Order', key: 'mo_number' }, { label: 'Product', key: 'product' }, { label: 'Current stage', render: (r) => r.current_stage ?? '—' },
            { label: '', render: (r) => can('quality:write') && (
              <div className="flex gap-2">
                <select className="input w-56" value={pick[`mo${r.id}`] ?? ''} onChange={(e) => setPick({ ...pick, [`mo${r.id}`]: e.target.value })}>
                  <option value="">In-process template…</option>
                  {templates.filter((t) => t.stage === 'in_process').map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
                <button className="btn" disabled={!pick[`mo${r.id}`]} onClick={() => startMo(r)}>Inspect</button>
              </div>) },
          ]} />
        </section>)}
      <section>
        <h2 className="font-semibold mb-2">Batches awaiting inspection ({pending.length})</h2>
        <Table rows={pending} empty="Nothing in quarantine without an inspection" columns={[
          { label: 'Batch', key: 'batch_number' }, { label: 'Material', render: (r) => `${r.code} – ${r.material}` },
          { label: 'Qty', key: 'quantity' }, { label: 'Stage', key: 'stage' },
          { label: '', render: (r) => can('quality:write') && (
            <div className="flex gap-2">
              <select className="input w-56" value={pick[r.id] ?? ''} onChange={(e) => setPick({ ...pick, [r.id]: e.target.value })}>
                <option value="">Test template…</option>
                {templates.filter((t) => t.stage === r.stage && (!t.material_id)).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
              <button className="btn" disabled={!pick[r.id]} onClick={() => start(r)}>Inspect</button>
            </div>) },
        ]} />
      </section>
      {open && <InspectionDetail id={open} onChange={load} />}
      <section>
        <h2 className="font-semibold mb-2">Inspections</h2>
        <Table rows={rows} columns={[
          { label: 'No.', key: 'inspection_number' }, { label: 'Stage', key: 'stage' },
          { label: 'Subject', render: (r) => r.batch ? `${r.batch.batch_number} (${r.batch.material.code})` : `MO #${r.mo_id}` },
          { label: 'Template', render: (r) => r.template.name }, { label: 'Status', render: (r) => <Badge s={r.status} /> },
          { label: '', render: (r) => <button className="text-sm text-teal-700 underline" onClick={() => setOpen(r.id)}>Open</button> },
        ]} />
      </section>
    </div>
  )
}

function Templates() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [adding, setAdding] = useState(false)
  const [f, setF] = useState({ name: '', stage: 'incoming' })
  const [params, setParams] = useState([{ name: '', kind: 'numeric', unit: '', min_value: '', max_value: '' }])
  const [err, run] = useAct()
  const load = () => api('/quality/templates').then(setRows)
  useEffect(() => { load() }, [])
  const setP = (i, k, v) => setParams(params.map((p, j) => (j === i ? { ...p, [k]: v } : p)))
  const save = async (e) => {
    e.preventDefault()
    const ok = await run(() => api('/quality/templates', { method: 'POST', body: { ...f, parameters: params.map((p) => ({
      name: p.name, kind: p.kind, unit: p.unit || null,
      min_value: p.min_value === '' ? null : Number(p.min_value), max_value: p.max_value === '' ? null : Number(p.max_value) })) } }))
    if (ok) { setAdding(false); load() }
  }
  return (
    <div className="space-y-3">
      {can('quality:write') && <button className="btn" onClick={() => setAdding(true)}>New test template</button>}
      {adding && (
        <form onSubmit={save} className="rounded-lg border bg-white p-4 space-y-2">
          <div className="grid gap-2 sm:grid-cols-2">
            <input className="input" required placeholder="Template name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
            <select className="input" value={f.stage} onChange={(e) => setF({ ...f, stage: e.target.value })}>
              <option value="incoming">Incoming material</option><option value="in_process">In-process</option><option value="finished">Finished product</option></select>
          </div>
          {params.map((p, i) => (
            <div key={i} className="grid gap-2 grid-cols-12">
              <input className="input col-span-4" required placeholder="Parameter" value={p.name} onChange={(e) => setP(i, 'name', e.target.value)} />
              <select className="input col-span-2" value={p.kind} onChange={(e) => setP(i, 'kind', e.target.value)}><option value="numeric">numeric</option><option value="passfail">pass/fail</option></select>
              <input className="input col-span-2" placeholder="Unit" value={p.unit} onChange={(e) => setP(i, 'unit', e.target.value)} />
              <input className="input col-span-2" type="number" step="any" placeholder="Min" disabled={p.kind !== 'numeric'} value={p.min_value} onChange={(e) => setP(i, 'min_value', e.target.value)} />
              <input className="input col-span-2" type="number" step="any" placeholder="Max" disabled={p.kind !== 'numeric'} value={p.max_value} onChange={(e) => setP(i, 'max_value', e.target.value)} />
            </div>))}
          <button type="button" className="text-sm text-teal-700 underline" onClick={() => setParams([...params, { name: '', kind: 'numeric', unit: '', min_value: '', max_value: '' }])}>+ parameter</button>
          {err && <p className="text-sm text-red-600">{err}</p>}
          <div className="flex gap-2"><button className="btn">Save</button><button type="button" className="btn-ghost" onClick={() => setAdding(false)}>Cancel</button></div>
        </form>)}
      <Table rows={rows} columns={[{ label: 'Template', key: 'name' }, { label: 'Stage', key: 'stage' },
        { label: 'Parameters', render: (r) => r.parameters.map((p) => p.kind === 'numeric' ? `${p.name} [${p.min_value ?? ''}–${p.max_value ?? ''}${p.unit ?? ''}]` : `${p.name} (P/F)`).join('; ') }]} />
    </div>
  )
}

function Deviations() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [f, setF] = useState(null)
  const [err, run] = useAct()
  const load = () => api('/quality/deviations').then(setRows)
  useEffect(() => { load() }, [])
  const patch = (d, status) => {
    const root_cause = status === 'closed' || !d.root_cause ? window.prompt('Root cause:', d.root_cause ?? '') : d.root_cause
    if (root_cause === null) return
    run(async () => { await api(`/quality/deviations/${d.id}`, { method: 'PATCH', body: { status, root_cause: root_cause || null } }); load() })
  }
  const addCapa = (d) => {
    const action = window.prompt('CAPA action:')
    if (action) run(async () => { await api(`/quality/deviations/${d.id}/capas`, { method: 'POST', body: { action, kind: 'corrective' } }); load() })
  }
  const capaAct = (c, what) => {
    const body = what === 'complete' ? { completion_notes: window.prompt('Completion notes:') || '' } : undefined
    if (what === 'complete' && !body.completion_notes) return
    run(async () => { await api(`/quality/capas/${c.id}/${what}`, { method: 'POST', body }); load() })
  }
  return (
    <div className="space-y-3">
      {can('quality:write') && <button className="btn" onClick={() => setF({ title: '', severity: 'minor', description: '' })}>Raise deviation</button>}
      {f && (
        <form className="rounded-lg border bg-white p-4 space-y-2" onSubmit={async (e) => { e.preventDefault(); if (await run(() => api('/quality/deviations', { method: 'POST', body: f }))) { setF(null); load() } }}>
          <input className="input" required placeholder="Title" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
          <textarea className="input" placeholder="Description" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
          <select className="input max-w-xs" value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value })}><option>minor</option><option>major</option><option>critical</option></select>
          <div className="flex gap-2"><button className="btn">Raise</button><button type="button" className="btn-ghost" onClick={() => setF(null)}>Cancel</button></div>
        </form>)}
      {err && <p className="text-sm text-red-600">{err}</p>}
      <Table rows={rows} columns={[
        { label: 'No.', key: 'number' }, { label: 'Title', key: 'title' }, { label: 'Severity', key: 'severity' },
        { label: 'Status', render: (r) => <Badge s={r.status} /> },
        { label: 'CAPAs', render: (r) => r.capas.map((c) => (
          <div key={c.id} className="text-xs">{c.number}: {c.action} <Badge s={c.status} />
            {c.status === 'open' && can('quality:write') && <button className="ml-1 underline text-teal-700" onClick={() => capaAct(c, 'complete')}>complete</button>}
            {c.status === 'done' && can('quality:approve') && <button className="ml-1 underline text-teal-700" onClick={() => capaAct(c, 'verify')}>verify</button>}
          </div>)) },
        { label: '', render: (r) => r.status !== 'closed' && can('quality:write') && (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            {r.status === 'open' && <button onClick={() => patch(r, 'investigating')}>Investigate</button>}
            <button onClick={() => addCapa(r)}>Add CAPA</button>
            <button onClick={() => patch(r, 'closed')}>Close</button>
          </div>) },
      ]} />
    </div>
  )
}

export default function Quality() {
  const [tab, setTab] = useState('Inspections')
  const View = { Inspections, Templates, 'Deviations & CAPA': Deviations }[tab]
  return (
    <Page title="Quality Control & Assurance">
      <div className="flex gap-1 border-b">
        {['Inspections', 'Templates', 'Deviations & CAPA'].map((t) => (
          <button key={t} onClick={() => setTab(t)} className={`px-4 py-2 text-sm ${tab === t ? 'border-b-2 border-teal-700 font-semibold text-teal-800' : 'text-slate-500'}`}>{t}</button>))}
      </div>
      <View />
    </Page>
  )
}
