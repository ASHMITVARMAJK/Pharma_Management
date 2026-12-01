import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { CreateForm, Page, Table } from '../components'
import { WarehouseFilter, qs } from '../filters'

const COLORS = { allocated: 'bg-amber-200', dispatched: 'bg-blue-200', delivered: 'bg-green-200', cancelled: 'bg-slate-300' }
const Badge = ({ s }) => <span className={`rounded px-2 py-0.5 text-xs ${COLORS[s] || ''}`}>{s}</span>
const useAct = () => {
  const [err, setErr] = useState('')
  const run = async (fn) => { setErr(''); try { await fn(); return true } catch (x) { setErr(x.message); return false } }
  return [err, run]
}
const Tabs = ({ tabs, tab, setTab }) => (
  <div className="flex gap-1 border-b">{tabs.map((t) => (
    <button key={t} onClick={() => setTab(t)} className={`px-4 py-2 text-sm ${tab === t ? 'border-b-2 border-teal-700 font-semibold text-teal-800' : 'text-slate-500'}`}>{t}</button>))}</div>)

function PickScan({ order, onChange, onClose }) {
  const [o, setO] = useState(order)
  const [code, setCode] = useState('')
  const [msg, setMsg] = useState(null)
  const ref = useRef(null)
  useEffect(() => { ref.current?.focus() }, [])
  const submit = async (e) => {
    e.preventDefault()
    const c = code.trim()
    if (!c) return
    try {
      setO(await api(`/distribution/dispatches/${o.id}/verify-scan`, { method: 'POST', body: { code: c } }))
      setMsg({ ok: true, text: `✓ ${c.toUpperCase()} is the right batch` }); onChange()
    } catch (x) { setMsg({ ok: false, text: x.message }) }
    setCode(''); ref.current?.focus()
  }
  const done = o.items.filter((i) => i.verified_at).length
  return (
    <div className="space-y-3 rounded-lg border bg-white p-4">
      <div className="flex items-center justify-between"><h2 className="font-semibold">Pick check – {o.dispatch_number}</h2><button className="text-sm underline" onClick={onClose}>Close</button></div>
      <p className="text-sm text-slate-600">Scan the label of each batch you picked. Only the batches allocated to this order (earliest expiry first) are accepted.</p>
      <form onSubmit={submit} className="flex max-w-lg gap-2">
        <input ref={ref} className="input" placeholder="Scan or type a batch number…" autoComplete="off" value={code} onChange={(e) => setCode(e.target.value)} />
        <button className="btn">Check</button>
      </form>
      {msg && <p className={`max-w-lg rounded px-3 py-2 text-sm ${msg.ok ? 'bg-green-50 text-green-800' : 'border border-red-200 bg-red-50 text-red-700'}`} role={msg.ok ? 'status' : 'alert'}>{msg.text}</p>}
      <ul className="max-w-lg divide-y rounded border text-sm">
        {o.items.map((i) => (
          <li key={i.id} className="flex items-center justify-between px-3 py-1.5">
            <span className="font-mono">{i.batch.batch_number}</span><span>{i.quantity} {i.batch.material.unit}</span>
            <span className={i.verified_at ? 'text-green-700' : 'text-slate-500'}>{i.verified_at ? '✓ scanned' : 'not scanned'}</span>
          </li>))}
      </ul>
      <p className="text-sm font-medium">{done} of {o.items.length} batches verified</p>
    </div>
  )
}

function Dispatches() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [customers, setCustomers] = useState([])
  const [products, setProducts] = useState([])
  const [status, setStatus] = useState('')
  const [wh, setWh] = useState('')
  const [scanFor, setScanFor] = useState(null)
  const [adding, setAdding] = useState(false)
  const [f, setF] = useState({ customer_id: '', min_days: '0' })
  const [lines, setLines] = useState([{ material_id: '', quantity: '' }])
  const [err, run] = useAct()
  const load = () => api(`/distribution/dispatches${qs({ status, warehouse_id: wh })}`).then(setRows)
  useEffect(() => { load() }, [status, wh])
  useEffect(() => { api('/distribution/customers').then(setCustomers); api('/materials').then((m) => setProducts(m.filter((x) => x.is_finished_product))) }, [])
  const setL = (i, k, v) => setLines(lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)))
  const act = (r, what) => run(async () => { await api(`/distribution/dispatches/${r.id}/${what}`, { method: 'POST' }); load() })
  const save = async (e) => {
    e.preventDefault()
    const ok = await run(() => api('/distribution/dispatches', { method: 'POST', body: { customer_id: Number(f.customer_id), min_days_to_expiry: Number(f.min_days || 0),
      items: lines.map((l) => ({ material_id: Number(l.material_id), quantity: Number(l.quantity) })) } }))
    if (ok) { setAdding(false); load() }
  }
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        {can('dispatch:write') && <button className="btn" onClick={() => setAdding(true)}>New dispatch order</button>}
        <select className="input max-w-xs" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>{Object.keys(COLORS).map((s) => <option key={s}>{s}</option>)}</select>
        <WarehouseFilter value={wh} onChange={setWh} />
      </div>
      {adding && (
        <form onSubmit={save} className="rounded-lg border bg-white p-4 space-y-2">
          <div className="grid gap-2 sm:grid-cols-2">
            <select className="input" required value={f.customer_id} onChange={(e) => setF({ ...f, customer_id: e.target.value })}>
              <option value="">Customer / distributor…</option>{customers.filter((c) => c.is_active).map((c) => <option key={c.id} value={c.id}>{c.code} – {c.name}</option>)}</select>
            <label className="text-sm flex items-center gap-2">Min. shelf life left (days)<input className="input w-28" type="number" min="0" value={f.min_days} onChange={(e) => setF({ ...f, min_days: e.target.value })} /></label>
          </div>
          {lines.map((l, i) => (
            <div key={i} className="grid gap-2 grid-cols-12">
              <select className="input col-span-8" required value={l.material_id} onChange={(e) => setL(i, 'material_id', e.target.value)}>
                <option value="">Finished product…</option>{products.map((p) => <option key={p.id} value={p.id}>{p.code} – {p.name}</option>)}</select>
              <input className="input col-span-3" required type="number" step="any" min="0" placeholder="Qty" value={l.quantity} onChange={(e) => setL(i, 'quantity', e.target.value)} />
              <button type="button" className="col-span-1 text-red-600" disabled={lines.length === 1} onClick={() => setLines(lines.filter((_, j) => j !== i))}>✕</button>
            </div>))}
          <button type="button" className="text-sm text-teal-700 underline" onClick={() => setLines([...lines, { material_id: '', quantity: '' }])}>+ product</button>
          <p className="text-xs text-slate-500">Stock is allocated automatically from released batches, earliest expiry first (FEFO), and reserved until shipped or cancelled.</p>
          {err && <p className="text-sm text-red-600">{err}</p>}
          <div className="flex gap-2"><button className="btn">Allocate & create</button><button type="button" className="btn-ghost" onClick={() => setAdding(false)}>Cancel</button></div>
        </form>)}
      {!adding && err && <p className="text-sm text-red-600">{err}</p>}
      {scanFor && rows.find((r) => r.id === scanFor) && <PickScan key={scanFor} order={rows.find((r) => r.id === scanFor)} onChange={load} onClose={() => setScanFor(null)} />}
      <Table rows={rows} columns={[
        { label: 'Dispatch #', key: 'dispatch_number' }, { label: 'Customer', render: (r) => r.customer.name },
        { label: 'Allocated batches (FEFO)', render: (r) => r.items.map((i) => <div key={i.id} className="text-xs">{i.verified_at ? <span className="text-green-700" title="Scanned">✓ </span> : null}{i.batch.batch_number}: {i.quantity} {i.batch.material.unit} · exp {i.batch.expiry_date}</div>) },
        { label: 'Status', render: (r) => <Badge s={r.status} /> },
        { label: 'Dispatched', render: (r) => (r.dispatched_at ? new Date(r.dispatched_at).toLocaleString() : '—') },
        { label: '', render: (r) => (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            {r.status === 'allocated' && can('dispatch:ship') && <button onClick={() => setScanFor(r.id)}>Scan to verify</button>}
            {r.status === 'allocated' && can('dispatch:ship') && <button onClick={() => act(r, 'dispatch')}>Ship</button>}
            {r.status === 'dispatched' && can('dispatch:ship') && <button onClick={() => act(r, 'deliver')}>Mark delivered</button>}
            {r.status === 'allocated' && can('dispatch:write') && <button onClick={() => act(r, 'cancel')}>Cancel</button>}
          </div>) },
      ]} />
    </div>
  )
}

function FinishedStock() {
  const [rows, setRows] = useState([])
  const [wh, setWh] = useState('')
  useEffect(() => { api(`/distribution/finished-stock${qs({ warehouse_id: wh })}`).then(setRows) }, [wh])
  return (
    <div className="space-y-2">
      <WarehouseFilter value={wh} onChange={setWh} />
      <p className="text-xs text-slate-500">Finished-product batches with stock, earliest expiry first. Only <b>released</b> batches can be dispatched.</p>
      <Table rows={rows} empty="No finished-product stock" columns={[
        { label: 'Batch', key: 'batch_number' }, { label: 'Product', key: 'product' }, { label: 'Status', key: 'status' },
        { label: 'On hand', key: 'quantity' }, { label: 'Reserved', key: 'reserved' }, { label: 'Free', render: (r) => <b>{r.free}</b> },
        { label: 'Expiry', render: (r) => <span className={r.days_to_expiry <= 90 ? 'text-red-600 font-medium' : ''}>{r.expiry_date} ({r.days_to_expiry}d)</span> }]} />
    </div>
  )
}

function Customers() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [form, setForm] = useState(null) // null | 'new' | customer
  const [err, run] = useAct()
  const load = () => api('/distribution/customers').then(setRows)
  useEffect(() => { load() }, [])
  const fields = [
    { name: 'code', label: 'Code', required: true }, { name: 'name', label: 'Name', required: true },
    { name: 'contact_person', label: 'Contact person' }, { name: 'email', label: 'Email' }, { name: 'phone', label: 'Phone' },
    { name: 'license_no', label: 'Drug licence no.' }, { name: 'address', label: 'Address' }]
  const toBody = (c) => ({ code: c.code, name: c.name, kind: c.kind, contact_person: c.contact_person || null, email: c.email || null,
    phone: c.phone || null, address: c.address || null, license_no: c.license_no || null, is_active: c.is_active })
  const initial = form && form !== 'new' ? { code: form.code, name: form.name, contact_person: form.contact_person ?? '', email: form.email ?? '',
    phone: form.phone ?? '', license_no: form.license_no ?? '', address: form.address ?? '' } : {}
  const save = async (v) => {
    const body = form === 'new' ? { kind: 'distributor', is_active: true, ...v } : { ...toBody(form), ...v }
    const clean = Object.fromEntries(Object.entries(body).map(([k, x]) => [k, x === '' ? null : x]))
    if (form === 'new') await api('/distribution/customers', { method: 'POST', body: clean })
    else await api(`/distribution/customers/${form.id}`, { method: 'PUT', body: clean })
    setForm(null); load()
  }
  const write = can('dispatch:write')
  return (
    <div className="space-y-3">
      {write && <button className="btn" onClick={() => setForm('new')}>Add customer / distributor</button>}
      {form && <CreateForm key={form === 'new' ? 'new' : form.id} fields={fields} initial={initial} onCancel={() => setForm(null)} onSubmit={save} />}
      {err && <p className="text-sm text-red-600">{err}</p>}
      <Table rows={rows} columns={[{ label: 'Code', key: 'code' }, { label: 'Name', key: 'name' }, { label: 'Type', key: 'kind' },
        { label: 'Contact', key: 'contact_person' }, { label: 'Phone', key: 'phone' }, { label: 'Licence', key: 'license_no' },
        { label: 'Status', render: (r) => <span className={r.is_active ? 'text-green-700' : 'text-red-600'}>{r.is_active ? 'Active' : 'Inactive'}</span> },
        ...(write ? [{ label: '', render: (r) => (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            <button onClick={() => setForm(r)}>Edit</button>
            <button onClick={() => run(async () => { await api(`/distribution/customers/${r.id}`, { method: 'PUT', body: { ...toBody(r), is_active: !r.is_active } }); load() })}>
              {r.is_active ? 'Deactivate' : 'Activate'}</button>
          </div>) }] : [])]} />
    </div>
  )
}

function Transfers() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [batches, setBatches] = useState([])
  const [whs, setWhs] = useState([])
  const [f, setF] = useState({ batch_id: '', wh: '', loc: '', reason: '', qty: '' })
  const [wf, setWf] = useState('')
  const [err, run] = useAct()
  const load = () => { api(`/distribution/transfers${qs({ warehouse_id: wf })}`).then(setRows); api('/stock/batches').then(setBatches) }
  useEffect(() => { load() }, [wf])
  useEffect(() => { api('/warehouses').then(setWhs) }, [])
  const picked = batches.find((b) => String(b.id) === f.batch_id)
  const name = (id) => whs.find((w) => w.id === id)?.code ?? id
  const locs = whs.find((w) => String(w.id) === f.wh)?.locations ?? []
  const save = async (e) => {
    e.preventDefault()
    const ok = await run(() => api('/distribution/transfers', { method: 'POST', body: { batch_id: Number(f.batch_id), to_warehouse_id: Number(f.wh),
      to_location_id: f.loc ? Number(f.loc) : null, reason: f.reason || null, quantity: f.qty ? Number(f.qty) : null } }))
    if (ok) { setF({ batch_id: '', wh: '', loc: '', reason: '', qty: '' }); load() }
  }
  return (
    <div className="space-y-3">
      {can('inventory:write') && (
        <form onSubmit={save} className="rounded-lg border bg-white p-4 grid gap-2 sm:grid-cols-4">
          <select className="input sm:col-span-2" required value={f.batch_id} onChange={(e) => setF({ ...f, batch_id: e.target.value })}>
            <option value="">Batch to move…</option>{batches.map((b) => <option key={b.id} value={b.id}>{b.batch_number} · {b.material.code} · {b.quantity} · {name(b.warehouse_id)}</option>)}</select>
          <input className="input" type="number" step="any" min="0" placeholder={picked ? `Qty (blank = all ${picked.quantity})` : 'Qty (blank = whole batch)'} value={f.qty} onChange={(e) => setF({ ...f, qty: e.target.value })} />
          <select className="input" required value={f.wh} onChange={(e) => setF({ ...f, wh: e.target.value, loc: '' })}><option value="">To warehouse…</option>{whs.map((w) => <option key={w.id} value={w.id}>{w.code} – {w.name}</option>)}</select>
          <select className="input" value={f.loc} onChange={(e) => setF({ ...f, loc: e.target.value })}><option value="">Location…</option>{locs.map((l) => <option key={l.id} value={l.id}>{l.code}</option>)}</select>
          <input className="input sm:col-span-2" placeholder="Reason" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
          <button className="btn sm:col-span-2">{f.qty && picked && Number(f.qty) < picked.quantity ? 'Split & transfer' : 'Transfer whole batch'}</button>
          <p className="sm:col-span-4 text-xs text-slate-500">Leave the quantity empty to move the whole batch. A smaller quantity splits the batch: the moved part becomes a new batch
            (original number + -S1, -S2…) that stays linked to the original for traceability. Reserved stock cannot be moved.</p>
          {err && <p className="sm:col-span-4 text-sm text-red-600">{err}</p>}
        </form>)}
      <WarehouseFilter value={wf} onChange={setWf} />
      <Table rows={rows} empty="No transfers yet" columns={[
        { label: 'When', render: (r) => new Date(r.created_at).toLocaleString() }, { label: 'Batch id', key: 'batch_id' },
        { label: 'Qty', render: (r) => r.quantity ?? '—' },
        { label: 'Result', render: (r) => (r.new_batch_id ? `split → batch #${r.new_batch_id}` : 'whole batch') },
        { label: 'From', render: (r) => name(r.from_warehouse_id) }, { label: 'To', render: (r) => name(r.to_warehouse_id) },
        { label: 'Reason', render: (r) => r.reason ?? '' }]} />
    </div>
  )
}

export default function Distribution() {
  const [tab, setTab] = useState('Dispatches')
  const View = { Dispatches, 'Finished stock': FinishedStock, Customers, Transfers }[tab]
  return (
    <Page title="Warehouse & Distribution">
      <Tabs tabs={['Dispatches', 'Finished stock', 'Customers', 'Transfers']} tab={tab} setTab={setTab} />
      <View />
    </Page>
  )
}
