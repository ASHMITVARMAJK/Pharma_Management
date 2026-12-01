import { useEffect, useState } from 'react'
import { api, openFile } from '../api'
import { useAuth } from '../auth'
import { Page, Table } from '../components'
import { WarehouseFilter, qs } from '../filters'

const TABS = ['Stock', 'Batches', 'Alerts', 'Warehouses']

function Stock() {
  const [rows, setRows] = useState([])
  const [wh, setWh] = useState('')
  useEffect(() => { api(`/stock/summary${qs({ warehouse_id: wh })}`).then((r) => setRows(r.map((x) => ({ ...x, id: x.material_id })))) }, [wh])
  return (<div className="space-y-3">
    <WarehouseFilter value={wh} onChange={setWh} />
    {wh && <p className="text-xs text-slate-500">Showing stock held in the selected warehouse only. “LOW” compares that warehouse’s stock with the reorder level.</p>}
    <Table rows={rows} columns={[
    { label: 'Code', key: 'code' }, { label: 'Material', key: 'name' }, { label: 'Unit', key: 'unit' },
    { label: 'Available', render: (r) => <b>{r.available}</b> }, { label: 'Quarantine', key: 'quarantine' },
    { label: 'Rejected', key: 'rejected' }, { label: 'Recalled', render: (r) => (r.recalled > 0 ? <b className="text-red-700">{r.recalled}</b> : 0) },
    { label: 'Expired', key: 'expired' }, { label: 'Reorder lvl', key: 'reorder_level' },
    { label: '', render: (r) => r.low_stock && <span className="rounded bg-red-200 px-2 py-0.5 text-xs">LOW</span> },
  ]} /></div>)
}

function Batches() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('')
  const [wh, setWh] = useState('')
  const [err, setErr] = useState('')
  const [sel, setSel] = useState({})
  const [layout, setLayout] = useState('label')
  const [copies, setCopies] = useState('1')
  const load = () => api(`/stock/batches${qs({ q, status, warehouse_id: wh })}`).then(setRows)
  useEffect(() => { load() }, [q, status, wh])
  const run = async (fn) => { setErr(''); try { await fn(); load() } catch (x) { setErr(x.message) } }
  const chosen = rows.filter((r) => sel[r.id])
  const printLabels = async () => {
    setErr('')
    try { await openFile(`/labels/batches${qs({ ids: chosen.map((b) => b.id).join(','), layout, copies })}`) } catch (x) { setErr(x.message) }
  }
  const setSt = (b, st) => run(() => api(`/stock/batches/${b.id}/status`, { method: 'POST', body: { status: st } }))
  const adjust = (b) => {
    const change = Number(window.prompt(`Quantity change for ${b.batch_number} (negative to remove):`))
    if (!change) return
    const reason = window.prompt('Reason (required):')
    if (reason) run(() => api(`/stock/batches/${b.id}/adjust`, { method: 'POST', body: { quantity_change: change, reason } }))
  }
  const expired = (b) => b.expiry_date && new Date(b.expiry_date) <= new Date()
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <input className="input max-w-xs" placeholder="Search batch no…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="input max-w-xs" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option><option value="quarantine">Quarantine</option>
          <option value="released">Released</option><option value="rejected">Rejected</option><option value="recalled">Recalled</option>
        </select>
        <WarehouseFilter value={wh} onChange={setWh} />
      </div>
      {err && <p className="text-sm text-red-600">{err}</p>}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <button className="btn" disabled={!chosen.length} onClick={printLabels}>Print labels ({chosen.length})</button>
        <select className="input w-auto" aria-label="Label layout" value={layout} onChange={(e) => setLayout(e.target.value)}>
          <option value="label">Label printer – 100×60 mm, one per page</option><option value="sheet">A4 sheet – 8 labels per page</option></select>
        <label className="flex items-center gap-1">Copies each <input className="input w-16" type="number" min="1" max="20" value={copies} onChange={(e) => setCopies(e.target.value || '1')} /></label>
        <button className="text-teal-700 underline" onClick={() => setSel(Object.fromEntries(rows.map((r) => [r.id, true])))}>Select all shown</button>
        {chosen.length > 0 && <button className="text-teal-700 underline" onClick={() => setSel({})}>Clear</button>}
      </div>
      <p className="text-xs text-slate-500">Ordered by expiry (FEFO). Labels carry a QR code and a barcode of the batch number; scan them under <b>Scan labels</b>.</p>
      <Table rows={rows} columns={[
        { label: 'Label', render: (r) => <input type="checkbox" aria-label={`Select ${r.batch_number}`} checked={!!sel[r.id]} onChange={(e) => setSel({ ...sel, [r.id]: e.target.checked })} /> },
        { label: 'Batch', render: (r) => (<span>{r.batch_number}{r.parent_batch_id && <span className="ml-1 rounded bg-slate-200 px-1 text-xs" title="Split off another batch, or returned from rework">split / rework</span>}</span>) },
        { label: 'Material', render: (r) => `${r.material.code} – ${r.material.name}` },
        { label: 'Supplier batch', render: (r) => r.supplier_batch_no ?? '—' },
        { label: 'Qty', render: (r) => `${r.quantity} ${r.material.unit}` },
        { label: 'Expiry', render: (r) => <span className={expired(r) ? 'text-red-600 font-medium' : ''}>{r.expiry_date}</span> },
        { label: 'Status', key: 'status' },
        { label: 'Actions', render: (r) => (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            {r.status === 'quarantine' && can('batch:release') && <><button onClick={() => setSt(r, 'released')}>Release</button><button onClick={() => setSt(r, 'rejected')}>Reject</button></>}
            {can('inventory:adjust') && <button onClick={() => adjust(r)}>Adjust</button>}
          </div>) },
      ]} />
    </div>
  )
}

function Alerts() {
  const [days, setDays] = useState(90)
  const [a, setA] = useState(null)
  useEffect(() => { api(`/stock/alerts?days=${days}`).then(setA) }, [days])
  if (!a) return null
  const b = (r) => r.map((x) => ({ ...x, id: x.batch_id }))
  const cols = [{ label: 'Batch', key: 'batch_number' }, { label: 'Material', key: 'material' },
    { label: 'Qty', key: 'quantity' }, { label: 'Expiry', key: 'expiry_date' }, { label: 'Status', key: 'status' }]
  return (
    <div className="space-y-5">
      <label className="text-sm">Near-expiry window (days) <input className="input inline-block w-24 ml-2" type="number" min="1" value={days} onChange={(e) => setDays(Number(e.target.value) || 90)} /></label>
      <section><h2 className="font-semibold mb-2 text-red-700">Expired ({a.expired.length})</h2><Table rows={b(a.expired)} columns={cols} empty="None" /></section>
      <section><h2 className="font-semibold mb-2 text-amber-700">Near expiry ({a.near_expiry.length})</h2><Table rows={b(a.near_expiry)} columns={cols} empty="None" /></section>
      <section><h2 className="font-semibold mb-2">Low stock ({a.low_stock.length})</h2>
        <Table rows={a.low_stock.map((x) => ({ ...x, id: x.material_id }))} empty="None" columns={[
          { label: 'Code', key: 'code' }, { label: 'Material', key: 'name' }, { label: 'Available', key: 'available' }, { label: 'Reorder lvl', key: 'reorder_level' }]} /></section>
    </div>
  )
}

function Warehouses() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [f, setF] = useState({ code: '', name: '' })
  const [loc, setLoc] = useState({})
  const [err, setErr] = useState('')
  const load = () => api('/warehouses').then(setRows)
  useEffect(() => { load() }, [])
  const run = async (fn) => { setErr(''); try { await fn(); load() } catch (x) { setErr(x.message) } }
  return (
    <div className="space-y-3">
      {err && <p className="text-sm text-red-600">{err}</p>}
      {can('warehouse:write') && (
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); run(async () => { await api('/warehouses', { method: 'POST', body: f }); setF({ code: '', name: '' }) }) }}>
          <input className="input max-w-[10rem]" placeholder="Code" required value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />
          <input className="input max-w-xs" placeholder="Warehouse name" required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
          <button className="btn">Add warehouse</button>
        </form>)}
      {rows.map((w) => (
        <div key={w.id} className="rounded-lg border bg-white p-4">
          <div className="font-medium">{w.code} – {w.name}</div>
          <div className="mt-1 text-sm text-slate-600">Locations: {w.locations.map((l) => l.code).join(', ') || 'none'}</div>
          {can('warehouse:write') && (
            <form className="mt-2 flex gap-2" onSubmit={(e) => { e.preventDefault(); run(async () => { await api(`/warehouses/${w.id}/locations`, { method: 'POST', body: { code: loc[w.id] } }); setLoc({ ...loc, [w.id]: '' }) }) }}>
              <input className="input max-w-[12rem]" placeholder="New location code" required value={loc[w.id] ?? ''} onChange={(e) => setLoc({ ...loc, [w.id]: e.target.value })} />
              <button className="btn-ghost">Add location</button>
            </form>)}
        </div>))}
    </div>
  )
}

export default function Inventory() {
  const [tab, setTab] = useState('Stock')
  const View = { Stock, Batches, Alerts, Warehouses }[tab]
  return (
    <Page title="Inventory">
      <div className="flex gap-1 border-b">
        {TABS.map((t) => (
          <button key={t} onClick={() => setTab(t)} className={`px-4 py-2 text-sm ${tab === t ? 'border-b-2 border-teal-700 font-semibold text-teal-800' : 'text-slate-500'}`}>{t}</button>))}
      </div>
      <View />
    </Page>
  )
}
