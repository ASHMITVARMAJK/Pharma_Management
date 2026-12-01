import { useEffect, useMemo, useState } from 'react'
import { api, openFile } from '../api'
import { useAuth } from '../auth'
import { Page, Table } from '../components'
import { DepartmentFilter, qs } from '../filters'
import { StepLine, canApprove, useProgress } from '../approvals'
import { signed, useSign } from '../esign'

const COLORS = { draft: 'bg-slate-200', approved: 'bg-green-200', obsolete: 'bg-slate-300', planned: 'bg-slate-200',
  authorized: 'bg-blue-200', in_progress: 'bg-amber-200', completed: 'bg-teal-200', cancelled: 'bg-slate-300',
  pending: 'bg-slate-200', done: 'bg-green-200', ordered: 'bg-blue-200' }
const Badge = ({ s }) => <span className={`rounded px-2 py-0.5 text-xs ${COLORS[s] || ''}`}>{s.replace('_', ' ')}</span>
const useAct = () => {
  const [err, setErr] = useState('')
  const run = async (fn) => { setErr(''); try { await fn(); return true } catch (x) { setErr(x.message); return false } }
  return [err, run]
}

function Formulations() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [mats, setMats] = useState([])
  const [adding, setAdding] = useState(false)
  const [f, setF] = useState({ product_id: '', batch_size: '' })
  const [lines, setLines] = useState([{ material_id: '', quantity: '' }])
  const [err, run] = useAct()
  const load = () => api('/production/formulations').then(setRows)
  const prog = useProgress('formulation', rows)
  const [ask, dialog] = useSign()
  const approveFormulation = (r) => run(async () => {
    const call = (pw) => api(`/production/formulations/${r.id}/approve`, { method: 'POST', body: pw ? { password: pw } : undefined })
    if (prog[r.id]?.requires_signature) await signed(ask, { meaning: 'Approve – formulation', record: `${r.product.code} v${r.version}` }, call)
    else await call()
    load()
  })
  useEffect(() => { load(); api('/materials').then(setMats) }, [])
  const setL = (i, k, v) => setLines(lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)))
  const save = async (e) => {
    e.preventDefault()
    const ok = await run(() => api('/production/formulations', { method: 'POST', body: { product_id: Number(f.product_id), batch_size: Number(f.batch_size),
      items: lines.map((l) => ({ material_id: Number(l.material_id), quantity: Number(l.quantity) })) } }))
    if (ok) { setAdding(false); load() }
  }
  return (
    <div className="space-y-3">
      {dialog}
      {can('production:write') && <button className="btn" onClick={() => setAdding(true)}>New formulation (BOM)</button>}
      {adding && (
        <form onSubmit={save} className="rounded-lg border bg-white p-4 space-y-2">
          <div className="grid gap-2 sm:grid-cols-2">
            <select className="input" required value={f.product_id} onChange={(e) => setF({ ...f, product_id: e.target.value })}>
              <option value="">Finished product…</option>{mats.filter((m) => m.is_finished_product).map((m) => <option key={m.id} value={m.id}>{m.code} – {m.name}</option>)}</select>
            <input className="input" required type="number" step="any" min="0" placeholder="Batch size (units of product)" value={f.batch_size} onChange={(e) => setF({ ...f, batch_size: e.target.value })} />
          </div>
          <p className="text-xs text-slate-500">Quantities below are the amounts of each material needed to make one batch of that size.</p>
          {lines.map((l, i) => (
            <div key={i} className="grid gap-2 grid-cols-12">
              <select className="input col-span-8" required value={l.material_id} onChange={(e) => setL(i, 'material_id', e.target.value)}>
                <option value="">Material…</option>{mats.filter((m) => !m.is_finished_product).map((m) => <option key={m.id} value={m.id}>{m.code} – {m.name} ({m.unit})</option>)}</select>
              <input className="input col-span-3" required type="number" step="any" min="0" placeholder="Qty" value={l.quantity} onChange={(e) => setL(i, 'quantity', e.target.value)} />
              <button type="button" className="col-span-1 text-red-600" disabled={lines.length === 1} onClick={() => setLines(lines.filter((_, j) => j !== i))}>✕</button>
            </div>))}
          <button type="button" className="text-sm text-teal-700 underline" onClick={() => setLines([...lines, { material_id: '', quantity: '' }])}>+ material</button>
          {err && <p className="text-sm text-red-600">{err}</p>}
          <div className="flex gap-2"><button className="btn">Save draft</button><button type="button" className="btn-ghost" onClick={() => setAdding(false)}>Cancel</button></div>
        </form>)}
      {!adding && err && <p className="text-sm text-red-600">{err}</p>}
      <Table rows={rows} columns={[
        { label: 'Product', render: (r) => `${r.product.code} – ${r.product.name}` }, { label: 'Ver.', key: 'version' },
        { label: 'Batch size', key: 'batch_size' },
        { label: 'Materials', render: (r) => r.items.map((i) => `${i.material.code} ${i.quantity}${i.material.unit}`).join(', ') },
        { label: 'Status', render: (r) => (<div><Badge s={r.status} /><StepLine p={prog[r.id]} /></div>) },
        { label: '', render: (r) => r.status === 'draft' && canApprove(prog[r.id], can('production:approve')) && (
          <button className="text-sm text-teal-700 underline" onClick={() => approveFormulation(r)}>Approve</button>) },
      ]} />
    </div>
  )
}

function OrderDetail({ id, onChange }) {
  const { can } = useAuth()
  const [mo, setMo] = useState(null)
  const [av, setAv] = useState(null)
  const [whs, setWhs] = useState([])
  const [cf, setCf] = useState({ quantity_produced: '', quantity_rejected: '0', quantity_reworked: '0', mfg_date: new Date().toISOString().slice(0, 10), expiry_date: '', warehouse_id: '', location_id: '' })
  const [rw, setRw] = useState({ quantity: '', warehouse_id: '', location_id: '', notes: '' })
  const [err, run] = useAct()
  const moRows = useMemo(() => (mo ? [mo] : []), [mo])  // stable identity, or the hook would refetch on every render
  const prog = useProgress('manufacturing_order', moRows)
  const [ask, dialog] = useSign()
  const load = async () => {
    const m = await api(`/production/orders/${id}`); setMo(m)
    setAv(m.status === 'planned' ? await api(`/production/orders/${id}/availability`) : null)
  }
  useEffect(() => { load(); api('/warehouses').then(setWhs) }, [id])
  if (!mo) return null
  const post = (path, body) => run(async () => { await api(`/production/orders/${id}/${path}`, { method: 'POST', body }); await load(); onChange() })
  const authorize = () => run(async () => {
    const call = (pw) => api(`/production/orders/${id}/authorize`, { method: 'POST', body: pw ? { password: pw } : undefined })
    if (prog[mo.id]?.requires_signature) await signed(ask, { meaning: 'Authorize – manufacturing order', record: mo.mo_number }, call)
    else await call()
    await load(); onChange()
  })
  const locs = whs.find((w) => String(w.id) === cf.warehouse_id)?.locations ?? []
  const rwLocs = whs.find((w) => String(w.id) === rw.warehouse_id)?.locations ?? []
  const rwLeft = Math.round(((mo.quantity_reworked || 0) - (mo.rework_returned_qty || 0)) * 1000) / 1000
  const returnRework = async (e) => {
    e.preventDefault()
    const ok = await run(async () => { await api(`/production/orders/${id}/rework-return`, { method: 'POST', body: { quantity: Number(rw.quantity),
      warehouse_id: Number(rw.warehouse_id), location_id: rw.location_id ? Number(rw.location_id) : null, notes: rw.notes || null } }); await load(); onChange() })
    if (ok) setRw({ quantity: '', warehouse_id: '', location_id: '', notes: '' })
  }
  const complete = (e) => {
    e.preventDefault()
    post('complete', { quantity_produced: Number(cf.quantity_produced), quantity_rejected: Number(cf.quantity_rejected || 0),
      quantity_reworked: Number(cf.quantity_reworked || 0), mfg_date: cf.mfg_date, expiry_date: cf.expiry_date || null,
      warehouse_id: Number(cf.warehouse_id), location_id: cf.location_id ? Number(cf.location_id) : null })
  }
  return (
    <div className="rounded-lg border bg-white p-4 space-y-4">
      <div className="flex justify-between"><div><b>{mo.mo_number} – {mo.product.name} × {mo.planned_qty} <Badge s={mo.status} /></b><StepLine p={prog[mo.id]} /></div></div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div>
          <h3 className="font-medium text-sm mb-1">Materials required</h3>
          <table className="w-full text-sm"><tbody>{(av?.materials ?? mo.requirements).map((r) => (
            <tr key={r.material_id} className="border-t"><td className="td">{r.code} {r.name}</td><td className="td">{r.required} {r.unit}</td>
              {av && <td className={`td ${r.short > 0 ? 'text-red-600 font-medium' : 'text-green-700'}`}>{r.short > 0 ? `short ${r.short.toFixed(3)}` : `ok (${r.available} free)`}</td>}</tr>))}</tbody></table>
          {mo.allocations.length > 0 && (<>
            <h3 className="font-medium text-sm mt-3 mb-1">Allocated batches (FEFO)</h3>
            <table className="w-full text-sm"><tbody>{mo.allocations.map((a) => (
              <tr key={a.id} className="border-t"><td className="td">{a.batch.batch_number} · {a.batch.material.code}</td><td className="td">{a.quantity}</td>
                <td className="td text-slate-500">exp {a.batch.expiry_date}</td><td className="td">{a.consumed_qty != null && `consumed ${a.consumed_qty}`}</td></tr>))}</tbody></table></>)}
        </div>
        <div>
          <h3 className="font-medium text-sm mb-1">Stages</h3>
          {mo.stages.map((s) => (
            <div key={s.id} className="flex items-center justify-between border-t py-1.5 text-sm">
              <span>{s.sequence}. {s.name} <Badge s={s.status} /></span>
              {mo.status === 'in_progress' && can('production:write') && (<span className="text-teal-700 underline">
                {s.status === 'pending' && <button onClick={() => post(`stages/${s.sequence}/start`)}>Start</button>}
                {s.status === 'in_progress' && <button onClick={() => post(`stages/${s.sequence}/complete`, {})}>Complete</button>}</span>)}
            </div>))}
        </div>
      </div>
      {dialog}
      {err && <p className="text-sm text-red-600">{err}</p>}
      {mo.status === 'in_progress' && can('production:write') && mo.stages.every((s) => s.status === 'done') && (
        <form onSubmit={complete} className="grid gap-2 sm:grid-cols-3 border-t pt-3">
          <h3 className="sm:col-span-3 font-medium text-sm">Complete order</h3>
          <input className="input" required type="number" step="any" min="0" placeholder="Good quantity produced" value={cf.quantity_produced} onChange={(e) => setCf({ ...cf, quantity_produced: e.target.value })} />
          <input className="input" type="number" step="any" min="0" placeholder="Rejected" value={cf.quantity_rejected} onChange={(e) => setCf({ ...cf, quantity_rejected: e.target.value })} />
          <input className="input" type="number" step="any" min="0" placeholder="Reworked" value={cf.quantity_reworked} onChange={(e) => setCf({ ...cf, quantity_reworked: e.target.value })} />
          <label className="text-xs text-slate-500">Mfg date<input className="input" type="date" required value={cf.mfg_date} onChange={(e) => setCf({ ...cf, mfg_date: e.target.value })} /></label>
          <label className="text-xs text-slate-500">Expiry (blank = from shelf life)<input className="input" type="date" value={cf.expiry_date} onChange={(e) => setCf({ ...cf, expiry_date: e.target.value })} /></label>
          <div className="grid grid-cols-2 gap-2 items-end">
            <select className="input" required value={cf.warehouse_id} onChange={(e) => setCf({ ...cf, warehouse_id: e.target.value, location_id: '' })}><option value="">Warehouse…</option>{whs.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select>
            <select className="input" value={cf.location_id} onChange={(e) => setCf({ ...cf, location_id: e.target.value })}><option value="">Location…</option>{locs.map((l) => <option key={l.id} value={l.id}>{l.code}</option>)}</select>
          </div>
          <div className="sm:col-span-3"><button className="btn">Complete & create finished batch</button>
            <span className="ml-3 text-xs text-slate-500">Raw materials are consumed; the finished batch enters quarantine until QC releases it.</span></div>
        </form>)}
      {mo.status === 'completed' && <p className="text-sm">Produced {mo.quantity_produced}, rejected {mo.quantity_rejected}, reworked {mo.quantity_reworked}
        {mo.quantity_reworked > 0 && <> (of which {mo.rework_returned_qty} returned to stock)</>}. Finished batch id {mo.output_batch_id} – inspect it under Quality. <button className="text-teal-700 underline" onClick={() => openFile(`/labels/batches?ids=${mo.output_batch_id}`).catch((x) => alert(x.message))}>Print label</button></p>}
      {mo.status === 'completed' && rwLeft > 0 && can('production:write') && (
        <form onSubmit={returnRework} className="grid gap-2 sm:grid-cols-4 border-t pt-3">
          <h3 className="sm:col-span-4 font-medium text-sm">Return reworked product to stock ({rwLeft} still to return)</h3>
          <input className="input" required type="number" step="any" min="0" max={rwLeft} placeholder={`Quantity (max ${rwLeft})`} value={rw.quantity} onChange={(e) => setRw({ ...rw, quantity: e.target.value })} />
          <select className="input" required value={rw.warehouse_id} onChange={(e) => setRw({ ...rw, warehouse_id: e.target.value, location_id: '' })}><option value="">Warehouse…</option>{whs.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select>
          <select className="input" value={rw.location_id} onChange={(e) => setRw({ ...rw, location_id: e.target.value })}><option value="">Location…</option>{rwLocs.map((l) => <option key={l.id} value={l.id}>{l.code}</option>)}</select>
          <input className="input" placeholder="Note (e.g. re-blended)" value={rw.notes} onChange={(e) => setRw({ ...rw, notes: e.target.value })} />
          <div className="sm:col-span-4"><button className="btn">Return to stock (quarantine)</button>
            <span className="ml-3 text-xs text-slate-500">It becomes a new batch in quarantine, linked to this order’s batch, and must pass QC again before release.</span></div>
        </form>)}
      <div className="flex gap-3 text-sm">
        {mo.status === 'planned' && canApprove(prog[mo.id], can('production:approve')) && <button className="btn" onClick={authorize}>Authorize & reserve materials</button>}
        {mo.status === 'authorized' && can('production:write') && <button className="btn" onClick={() => post('start')}>Start production</button>}
        {['planned', 'authorized'].includes(mo.status) && can('production:write') && <button className="btn-ghost" onClick={() => post('cancel')}>Cancel order</button>}
      </div>
    </div>
  )
}

function Orders() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [forms, setForms] = useState([])
  const [open, setOpen] = useState(null)
  const [adding, setAdding] = useState(false)
  const [f, setF] = useState({ formulation_id: '', planned_qty: '', planned_start: '' })
  const [err, run] = useAct()
  const load = () => api('/production/orders').then(setRows)
  useEffect(() => { load(); api('/production/formulations?status=approved').then(setForms) }, [])
  const save = async (e) => {
    e.preventDefault()
    let id
    const ok = await run(async () => { const m = await api('/production/orders', { method: 'POST', body: { formulation_id: Number(f.formulation_id), planned_qty: Number(f.planned_qty), planned_start: f.planned_start || null } }); id = m.id })
    if (ok) { setAdding(false); load(); setOpen(id) }
  }
  return (
    <div className="space-y-3">
      {can('production:write') && <button className="btn" onClick={() => setAdding(true)}>New manufacturing order</button>}
      {adding && (
        <form onSubmit={save} className="rounded-lg border bg-white p-4 grid gap-2 sm:grid-cols-3">
          <select className="input" required value={f.formulation_id} onChange={(e) => setF({ ...f, formulation_id: e.target.value })}>
            <option value="">Approved formulation…</option>{forms.map((x) => <option key={x.id} value={x.id}>{x.product.code} v{x.version} (batch {x.batch_size})</option>)}</select>
          <input className="input" required type="number" step="any" min="0" placeholder="Planned quantity" value={f.planned_qty} onChange={(e) => setF({ ...f, planned_qty: e.target.value })} />
          <input className="input" type="date" value={f.planned_start} onChange={(e) => setF({ ...f, planned_start: e.target.value })} />
          <div className="sm:col-span-3 flex gap-2"><button className="btn">Create</button><button type="button" className="btn-ghost" onClick={() => setAdding(false)}>Cancel</button></div>
        </form>)}
      {err && <p className="text-sm text-red-600">{err}</p>}
      {open && <OrderDetail id={open} onChange={load} />}
      <Table rows={rows} columns={[
        { label: 'MO #', key: 'mo_number' }, { label: 'Product', render: (r) => r.product.name }, { label: 'Planned', key: 'planned_qty' },
        { label: 'Produced', render: (r) => r.quantity_produced ?? '—' },
        { label: 'Stages', render: (r) => `${r.stages.filter((s) => s.status === 'done').length}/${r.stages.length}` },
        { label: 'Status', render: (r) => <Badge s={r.status} /> },
        { label: '', render: (r) => <button className="text-sm text-teal-700 underline" onClick={() => setOpen(r.id)}>Open</button> },
      ]} />
    </div>
  )
}

function Plans() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [mats, setMats] = useState([])
  const [adding, setAdding] = useState(false)
  const blank = { product_id: '', planned_qty: '', planned_start: '', planned_end: '', notes: '' }
  const [f, setF] = useState(blank)
  const [dept, setDept] = useState('')
  const [err, run] = useAct()
  const load = () => api(`/production/plans${qs({ department_id: dept })}`).then(setRows)
  const prog = useProgress('production_plan', rows)
  const [ask, dialog] = useSign()
  useEffect(() => { load() }, [dept])
  useEffect(() => { api('/materials').then(setMats) }, [])
  const act = (p, a) => run(async () => {
    const call = (pw) => api(`/production/plans/${p.id}/${a}`, { method: 'POST', body: pw ? { password: pw } : undefined })
    if (a === 'approve' && prog[p.id]?.requires_signature) await signed(ask, { meaning: 'Approve – production plan', record: p.plan_number }, call)
    else await call()
    load()
  })
  const save = async (e) => {
    e.preventDefault()
    const ok = await run(() => api('/production/plans', { method: 'POST', body: { product_id: Number(f.product_id), planned_qty: Number(f.planned_qty),
      planned_start: f.planned_start, planned_end: f.planned_end, notes: f.notes || null } }))
    if (ok) { setAdding(false); setF(blank); load() }
  }
  const d = (v) => new Date(v).toLocaleDateString()
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        {can('production:write') && <button className="btn" onClick={() => setAdding(true)}>New production plan</button>}
        <DepartmentFilter value={dept} onChange={setDept} />
      </div>
      {dialog}
      <p className="text-xs text-slate-500">A plan schedules a run before any order exists. Once approved it becomes a manufacturing order in one click.
        You see your own department's plans (users with cross-department access see all).</p>
      {adding && (
        <form onSubmit={save} className="rounded-lg border bg-white p-4 grid gap-2 sm:grid-cols-2">
          <select className="input" required value={f.product_id} onChange={(e) => setF({ ...f, product_id: e.target.value })}>
            <option value="">Finished product…</option>{mats.filter((m) => m.is_finished_product).map((m) => <option key={m.id} value={m.id}>{m.code} – {m.name}</option>)}</select>
          <input className="input" required type="number" step="any" min="0" placeholder="Planned quantity" value={f.planned_qty} onChange={(e) => setF({ ...f, planned_qty: e.target.value })} />
          <label className="text-sm text-slate-600">Planned start<input className="input mt-1" required type="date" value={f.planned_start} onChange={(e) => setF({ ...f, planned_start: e.target.value })} /></label>
          <label className="text-sm text-slate-600">Planned end<input className="input mt-1" required type="date" value={f.planned_end} onChange={(e) => setF({ ...f, planned_end: e.target.value })} /></label>
          <input className="input sm:col-span-2" placeholder="Notes" value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />
          <div className="sm:col-span-2 flex gap-2"><button className="btn">Save plan</button><button type="button" className="btn-ghost" onClick={() => setAdding(false)}>Cancel</button></div>
        </form>)}
      {err && <p className="text-sm text-red-600">{err}</p>}
      <Table rows={rows} empty="No production plans" columns={[
        { label: 'Plan #', key: 'plan_number' }, { label: 'Product', render: (r) => `${r.product_code} – ${r.product_name}` },
        { label: 'Qty', render: (r) => `${r.planned_qty} ${r.unit}` }, { label: 'Window', render: (r) => `${d(r.planned_start)} → ${d(r.planned_end)}` },
        { label: 'Dept', render: (r) => r.department ?? '—' },
        { label: 'Status', render: (r) => (<div><span className="space-x-1"><Badge s={r.status} />{r.delayed && <span className="rounded bg-red-200 px-2 py-0.5 text-xs">delayed</span>}</span><StepLine p={prog[r.id]} /></div>) },
        { label: 'Order', render: (r) => (r.mo_number ? `${r.mo_number} (${r.mo_status})` : '—') },
        { label: 'Capacity', render: (r) => (r.overlaps_with.length ? <span className="text-amber-700 text-xs">overlaps {r.overlaps_with.join(', ')}</span> : '') },
        { label: '', render: (r) => (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            {r.status === 'draft' && canApprove(prog[r.id], can('production:approve')) && <button onClick={() => act(r, 'approve')}>Approve</button>}
            {r.status === 'approved' && can('production:write') && <button onClick={() => act(r, 'create-order')}>Create order</button>}
            {['draft', 'approved'].includes(r.status) && can('production:write') && <button onClick={() => act(r, 'cancel')}>Cancel</button>}
          </div>) },
      ]} />
    </div>
  )
}

export default function Production() {
  const [tab, setTab] = useState('Plans')
  const View = { Plans, Orders, Formulations }[tab]
  return (
    <Page title="Production & Manufacturing">
      <div className="flex gap-1 border-b">
        {['Plans', 'Orders', 'Formulations'].map((t) => (
          <button key={t} onClick={() => setTab(t)} className={`px-4 py-2 text-sm ${tab === t ? 'border-b-2 border-teal-700 font-semibold text-teal-800' : 'text-slate-500'}`}>{t}</button>))}
      </div>
      <View />
    </Page>
  )
}
