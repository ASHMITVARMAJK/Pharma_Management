import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { Page, Table } from '../components'
import { StepLine, canApprove, useProgress } from '../approvals'
import { signed, useSign } from '../esign'

const BADGE = {
  draft: 'bg-slate-200', pending_approval: 'bg-amber-200', approved: 'bg-green-200', rejected: 'bg-red-200',
  partially_received: 'bg-blue-200', received: 'bg-teal-200', cancelled: 'bg-slate-300',
}
const Badge = ({ s }) => <span className={`rounded px-2 py-0.5 text-xs ${BADGE[s] || ''}`}>{s.replace('_', ' ')}</span>

function NewPO({ onDone }) {
  const [suppliers, setSuppliers] = useState([])
  const [materials, setMaterials] = useState([])
  const [supplier, setSupplier] = useState('')
  const [notes, setNotes] = useState('')
  const [expected, setExpected] = useState('')
  const [lines, setLines] = useState([{ material_id: '', quantity: '', unit_price: '' }])
  const [err, setErr] = useState('')
  useEffect(() => { api('/suppliers').then(setSuppliers); api('/materials').then(setMaterials) }, [])
  const setLine = (i, k, v) => setLines((l) => l.map((x, j) => (j === i ? { ...x, [k]: v } : x)))

  const submit = async (e) => {
    e.preventDefault(); setErr('')
    try {
      await api('/purchase-orders', { method: 'POST', body: {
        supplier_id: Number(supplier), notes: notes || null, expected_date: expected || null,
        items: lines.map((l) => ({ material_id: Number(l.material_id), quantity: Number(l.quantity), unit_price: Number(l.unit_price || 0) })),
      } })
      onDone()
    } catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={submit} className="rounded-lg border bg-white p-4 space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <select className="input" required value={supplier} onChange={(e) => setSupplier(e.target.value)}>
          <option value="">Select supplier…</option>
          {suppliers.filter((s) => s.is_active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <input className="input" placeholder="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
        <label className="text-sm text-slate-600">Expected delivery date (drives the supplier on-time score)
          <input className="input mt-1" type="date" value={expected} onChange={(e) => setExpected(e.target.value)} /></label>
      </div>
      {lines.map((l, i) => (
        <div key={i} className="grid gap-2 grid-cols-12">
          <select className="input col-span-6" required value={l.material_id} onChange={(e) => setLine(i, 'material_id', e.target.value)}>
            <option value="">Material…</option>
            {materials.map((m) => <option key={m.id} value={m.id}>{m.code} – {m.name} ({m.unit})</option>)}
          </select>
          <input className="input col-span-3" type="number" step="any" min="0" required placeholder="Qty" value={l.quantity} onChange={(e) => setLine(i, 'quantity', e.target.value)} />
          <input className="input col-span-2" type="number" step="any" min="0" placeholder="Unit price" value={l.unit_price} onChange={(e) => setLine(i, 'unit_price', e.target.value)} />
          <button type="button" className="col-span-1 text-red-600" disabled={lines.length === 1} onClick={() => setLines(lines.filter((_, j) => j !== i))}>✕</button>
        </div>
      ))}
      <button type="button" className="text-sm text-teal-700 underline" onClick={() => setLines([...lines, { material_id: '', quantity: '', unit_price: '' }])}>+ Add line</button>
      {err && <p className="text-sm text-red-600">{err}</p>}
      <div className="flex gap-2"><button className="btn">Create draft PO</button><button type="button" className="btn-ghost" onClick={onDone}>Cancel</button></div>
    </form>
  )
}

function Receive({ po, onDone }) {
  const [warehouses, setWarehouses] = useState([])
  const [wh, setWh] = useState('')
  const [invoice, setInvoice] = useState('')
  const [rows, setRows] = useState(() => po.items.filter((i) => i.quantity - i.received_qty > 0)
    .map((i) => ({ po_item_id: i.id, label: `${i.material.code} – ${i.material.name}`, outstanding: i.quantity - i.received_qty,
      quantity: '', supplier_batch_no: '', mfg_date: '', expiry_date: '', location_id: '' })))
  const [err, setErr] = useState('')
  useEffect(() => { api('/warehouses').then(setWarehouses) }, [])
  const set = (i, k, v) => setRows((r) => r.map((x, j) => (j === i ? { ...x, [k]: v } : x)))
  const locations = warehouses.find((w) => String(w.id) === wh)?.locations ?? []

  const submit = async (e) => {
    e.preventDefault(); setErr('')
    const items = rows.filter((r) => r.quantity).map((r) => ({
      po_item_id: r.po_item_id, quantity: Number(r.quantity), supplier_batch_no: r.supplier_batch_no || null,
      mfg_date: r.mfg_date || null, expiry_date: r.expiry_date, location_id: r.location_id ? Number(r.location_id) : null }))
    if (!items.length) return setErr('Enter a received quantity for at least one line')
    try {
      await api('/goods-receipts', { method: 'POST', body: { po_id: po.id, warehouse_id: Number(wh), invoice_no: invoice || null, items } })
      onDone()
    } catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={submit} className="rounded-lg border bg-white p-4 space-y-3">
      <h2 className="font-semibold">Receive goods – {po.po_number}</h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <select className="input" required value={wh} onChange={(e) => setWh(e.target.value)}>
          <option value="">Warehouse…</option>
          {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
        </select>
        <input className="input" placeholder="Supplier invoice no." value={invoice} onChange={(e) => setInvoice(e.target.value)} />
      </div>
      {rows.map((r, i) => (
        <div key={r.po_item_id} className="rounded border p-3 grid gap-2 sm:grid-cols-6">
          <div className="sm:col-span-6 text-sm font-medium">{r.label} <span className="text-slate-500">(outstanding {r.outstanding})</span></div>
          <input className="input" type="number" step="any" min="0" max={r.outstanding} placeholder="Qty received" value={r.quantity} onChange={(e) => set(i, 'quantity', e.target.value)} />
          <input className="input" placeholder="Supplier batch" value={r.supplier_batch_no} onChange={(e) => set(i, 'supplier_batch_no', e.target.value)} />
          <label className="text-xs text-slate-500">Mfg<input className="input" type="date" value={r.mfg_date} onChange={(e) => set(i, 'mfg_date', e.target.value)} /></label>
          <label className="text-xs text-slate-500">Expiry<input className="input" type="date" required={!!r.quantity} value={r.expiry_date} onChange={(e) => set(i, 'expiry_date', e.target.value)} /></label>
          <select className="input sm:col-span-2" value={r.location_id} onChange={(e) => set(i, 'location_id', e.target.value)}>
            <option value="">Location…</option>
            {locations.map((l) => <option key={l.id} value={l.id}>{l.code}</option>)}
          </select>
        </div>
      ))}
      <p className="text-xs text-slate-500">Received batches enter <b>quarantine</b> and are not available until released.</p>
      {err && <p className="text-sm text-red-600">{err}</p>}
      <div className="flex gap-2"><button className="btn">Record receipt</button><button type="button" className="btn-ghost" onClick={onDone}>Cancel</button></div>
    </form>
  )
}

export default function PurchaseOrders() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [status, setStatus] = useState('')
  const [mode, setMode] = useState(null) // 'new' | {receive: po}
  const [error, setError] = useState('')
  const load = () => api(`/purchase-orders${status ? `?status=${status}` : ''}`).then(setRows)
  useEffect(() => { load() }, [status])
  const prog = useProgress('purchase_order', rows)
  const [ask, dialog] = useSign()
  const act = async (po, action) => {
    setError('')
    const call = (pw) => api(`/purchase-orders/${po.id}/${action}`, { method: 'POST', body: pw ? { password: pw } : undefined })
    try {
      if ((action === 'approve' || action === 'reject') && prog[po.id]?.requires_signature)
        await signed(ask, { meaning: `${action === 'approve' ? 'Approve' : 'Reject'} – purchase order`, record: po.po_number }, call)
      else await call()
      load()
    } catch (x) { setError(x.message) }
  }
  const done = () => { setMode(null); load() }

  return (
    <Page title="Purchase Orders" action={can('po:write') && <button className="btn" onClick={() => setMode('new')}>New purchase order</button>}>
      <select className="input max-w-xs" value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">All statuses</option>
        {Object.keys(BADGE).map((s) => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}
      </select>
      {dialog}
      {error && <p className="text-sm text-red-600">{error}</p>}
      {mode === 'new' && <NewPO onDone={done} />}
      {mode?.receive && <Receive po={mode.receive} onDone={done} />}
      <Table rows={rows} columns={[
        { label: 'PO #', key: 'po_number' },
        { label: 'Supplier', render: (r) => r.supplier.name },
        { label: 'Items', render: (r) => r.items.map((i) => `${i.material.code} ${i.received_qty}/${i.quantity}`).join(', ') },
        { label: 'Value', render: (r) => r.items.reduce((a, i) => a + i.quantity * i.unit_price, 0).toFixed(2) },
        { label: 'Expected', render: (r) => (r.expected_date ? new Date(r.expected_date).toLocaleDateString() : '—') },
        { label: 'Status', render: (r) => (<div><Badge s={r.status} /><StepLine p={prog[r.id]} /></div>) },
        { label: 'Actions', render: (r) => (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            {r.status === 'draft' && can('po:write') && <button onClick={() => act(r, 'submit')}>Submit</button>}
            {r.status === 'pending_approval' && canApprove(prog[r.id], can('po:approve')) && <><button onClick={() => act(r, 'approve')}>Approve</button><button onClick={() => act(r, 'reject')}>Reject</button></>}
            {['approved', 'partially_received'].includes(r.status) && can('inventory:write') && <button onClick={() => setMode({ receive: r })}>Receive</button>}
            {['draft', 'pending_approval', 'approved'].includes(r.status) && can('po:write') && <button onClick={() => act(r, 'cancel')}>Cancel</button>}
          </div>) },
      ]} />
    </Page>
  )
}
