import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { Page, Table } from '../components'
import { DepartmentFilter, qs } from '../filters'
import { StepLine, canApprove, useProgress } from '../approvals'
import { signed, useSign } from '../esign'

const COLORS = { draft: 'bg-slate-200', pending_approval: 'bg-amber-200', approved: 'bg-green-200', rejected: 'bg-red-200',
  converted: 'bg-teal-200', cancelled: 'bg-slate-300' }
const Badge = ({ s }) => <span className={`rounded px-2 py-0.5 text-xs ${COLORS[s] || ''}`}>{s.replace('_', ' ')}</span>
const day = (v) => (v ? new Date(v).toLocaleDateString() : '—')

function NewRequisition({ onDone }) {
  const [mats, setMats] = useState([])
  const [f, setF] = useState({ priority: 'normal', needed_by: '', justification: '' })
  const [lines, setLines] = useState([{ material_id: '', quantity: '' }])
  const [err, setErr] = useState('')
  useEffect(() => { api('/materials').then((m) => setMats(m.filter((x) => !x.is_finished_product && x.is_active))) }, [])
  const setLine = (i, k, v) => setLines((l) => l.map((x, j) => (j === i ? { ...x, [k]: v } : x)))
  const submit = async (e) => {
    e.preventDefault(); setErr('')
    try {
      await api('/requisitions', { method: 'POST', body: { priority: f.priority, needed_by: f.needed_by || null, justification: f.justification || null,
        items: lines.map((l) => ({ material_id: Number(l.material_id), quantity: Number(l.quantity) })) } })
      onDone()
    } catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={submit} className="rounded-lg border bg-white p-4 space-y-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <select className="input" value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })}>
          <option value="normal">Normal priority</option><option value="urgent">Urgent</option></select>
        <label className="text-sm text-slate-600">Needed by<input className="input mt-1" type="date" value={f.needed_by} onChange={(e) => setF({ ...f, needed_by: e.target.value })} /></label>
        <input className="input" placeholder="Justification (why is it needed?)" value={f.justification} onChange={(e) => setF({ ...f, justification: e.target.value })} />
      </div>
      {lines.map((l, i) => (
        <div key={i} className="grid gap-2 grid-cols-12">
          <select className="input col-span-8" required value={l.material_id} onChange={(e) => setLine(i, 'material_id', e.target.value)}>
            <option value="">Material…</option>{mats.map((m) => <option key={m.id} value={m.id}>{m.code} – {m.name} ({m.unit})</option>)}</select>
          <input className="input col-span-3" type="number" step="any" min="0" required placeholder="Qty" value={l.quantity} onChange={(e) => setLine(i, 'quantity', e.target.value)} />
          <button type="button" className="col-span-1 text-red-600" disabled={lines.length === 1} onClick={() => setLines(lines.filter((_, j) => j !== i))}>✕</button>
        </div>))}
      <button type="button" className="text-sm text-teal-700 underline" onClick={() => setLines([...lines, { material_id: '', quantity: '' }])}>+ Add line</button>
      <p className="text-xs text-slate-500">The requisition is raised for your department. After you submit it, a colleague in your department approves it and Procurement turns it into a purchase order.</p>
      {err && <p className="text-sm text-red-600">{err}</p>}
      <div className="flex gap-2"><button className="btn">Save draft</button><button type="button" className="btn-ghost" onClick={onDone}>Cancel</button></div>
    </form>
  )
}

function Convert({ req, onDone }) {
  const [suppliers, setSuppliers] = useState([])
  const [sup, setSup] = useState('')
  const [expected, setExpected] = useState('')
  const [prices, setPrices] = useState({})
  const [err, setErr] = useState('')
  useEffect(() => { api('/suppliers').then((s) => setSuppliers(s.filter((x) => x.is_active))) }, [])
  const submit = async (e) => {
    e.preventDefault(); setErr('')
    try {
      await api(`/requisitions/${req.id}/convert`, { method: 'POST', body: { supplier_id: Number(sup), expected_date: expected || null,
        prices: Object.fromEntries(Object.entries(prices).filter(([, v]) => v !== '').map(([k, v]) => [k, Number(v)])) } })
      onDone()
    } catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={submit} className="rounded-lg border bg-white p-4 space-y-3">
      <h2 className="font-semibold">Create purchase order from {req.pr_number}</h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <select className="input" required value={sup} onChange={(e) => setSup(e.target.value)}>
          <option value="">Supplier…</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <label className="text-sm text-slate-600">Expected delivery<input className="input mt-1" type="date" value={expected} onChange={(e) => setExpected(e.target.value)} /></label>
      </div>
      {req.items.map((i) => (
        <div key={i.id} className="grid grid-cols-12 gap-2 items-center text-sm">
          <span className="col-span-8">{i.code} – {i.name}: {i.quantity} {i.unit}</span>
          <input className="input col-span-4" type="number" step="any" min="0" placeholder="Unit price (optional)" value={prices[i.material_id] ?? ''} onChange={(e) => setPrices({ ...prices, [i.material_id]: e.target.value })} />
        </div>))}
      {err && <p className="text-sm text-red-600">{err}</p>}
      <div className="flex gap-2"><button className="btn">Create draft PO</button><button type="button" className="btn-ghost" onClick={onDone}>Cancel</button></div>
    </form>
  )
}

export default function Requisitions() {
  const { user, can } = useAuth()
  const [rows, setRows] = useState([])
  const [status, setStatus] = useState('')
  const [dept, setDept] = useState('')
  const [mode, setMode] = useState(null) // 'new' | { convert: req }
  const [err, setErr] = useState('')
  const load = () => api(`/requisitions${qs({ status, department_id: dept })}`).then(setRows)
  useEffect(() => { load() }, [status, dept])
  const prog = useProgress('requisition', rows)
  const [ask, dialog] = useSign()
  const act = async (r, action, body) => {
    setErr('')
    const call = (pw) => api(`/requisitions/${r.id}/${action}`, { method: 'POST', body: pw ? { ...(body || {}), password: pw } : body })
    try {
      if ((action === 'approve' || action === 'reject') && prog[r.id]?.requires_signature)
        await signed(ask, { meaning: `${action === 'approve' ? 'Approve' : 'Reject'} – requisition`, record: r.pr_number }, call)
      else await call()
      load()
    } catch (x) { setErr(x.message) }
  }
  const reject = (r) => {
    const comment = window.prompt('Reason for rejection (required):')
    if (comment && comment.trim()) act(r, 'reject', { comment })
  }
  const done = () => { setMode(null); load() }
  const mine = (r) => r.requested_by === user.id
  return (
    <Page title="Purchase Requisitions" action={can('pr:write') && <button className="btn" onClick={() => setMode('new')}>New requisition</button>}>
      <div className="flex gap-2">
        <select className="input max-w-xs" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>{Object.keys(COLORS).map((s) => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}</select>
        <DepartmentFilter value={dept} onChange={setDept} />
      </div>
      <p className="text-xs text-slate-500">You see your own department's requisitions. Approved ones are visible to Procurement, who convert them into purchase orders.</p>
      {dialog}
      {err && <p className="text-sm text-red-600">{err}</p>}
      {mode === 'new' && <NewRequisition onDone={done} />}
      {mode?.convert && <Convert req={mode.convert} onDone={done} />}
      <Table rows={rows} empty="No requisitions" columns={[
        { label: 'PR #', key: 'pr_number' }, { label: 'Dept', render: (r) => r.department ?? '—' }, { label: 'Requested by', key: 'requested_by_name' },
        { label: 'Items', render: (r) => r.items.map((i) => `${i.code} × ${i.quantity}`).join(', ') },
        { label: 'Needed by', render: (r) => (<span>{day(r.needed_by)}{r.priority === 'urgent' && <span className="ml-1 rounded bg-red-200 px-1 text-xs">urgent</span>}</span>) },
        { label: 'Status', render: (r) => (<span><Badge s={r.status} /><StepLine p={prog[r.id]} />{r.po_number && <span className="ml-1 text-xs text-slate-500">{r.po_number}</span>}
          {r.decision_comment && <div className="text-xs text-slate-500">“{r.decision_comment}”</div>}</span>) },
        { label: 'Actions', render: (r) => (
          <div className="flex flex-wrap gap-3 text-sm text-teal-700 underline">
            {r.status === 'draft' && mine(r) && <button onClick={() => act(r, 'submit')}>Submit</button>}
            {r.status === 'pending_approval' && canApprove(prog[r.id], can('pr:approve') && !mine(r)) && <><button onClick={() => act(r, 'approve', {})}>Approve</button><button onClick={() => reject(r)}>Reject</button></>}
            {r.status === 'approved' && can('po:write') && <button onClick={() => setMode({ convert: r })}>Create PO</button>}
            {['draft', 'pending_approval', 'approved'].includes(r.status) && (mine(r) || can('pr:approve')) && <button onClick={() => act(r, 'cancel')}>Cancel</button>}
          </div>) },
      ]} />
    </Page>
  )
}
