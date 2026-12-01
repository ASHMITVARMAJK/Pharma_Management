import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { Page } from '../components'

const when = (v) => (v ? new Date(v).toLocaleString() : '')
const authority = (s) => (s.role_id ? `role “${s.role_name}”` : `permission ${s.permission}`)
const blank = { name: '', approver: '', min_approvals: 1, scope: 'any', min_amount: '', signature: false }
const toDraft = (s) => ({ name: s.name, approver: s.role_id ? `r:${s.role_id}` : `p:${s.permission}`, min_approvals: s.min_approvals, scope: s.scope, min_amount: s.min_amount ?? '', signature: !!s.signature })
const toStep = (d) => ({ name: d.name, permission: d.approver.startsWith('p:') ? d.approver.slice(2) : null, role_id: d.approver.startsWith('r:') ? Number(d.approver.slice(2)) : null,
  min_approvals: Number(d.min_approvals), scope: d.scope, min_amount: d.min_amount === '' ? null : Number(d.min_amount), signature: !!d.signature })

function Steps({ w }) {
  return (
    <ol className="space-y-1 text-sm">
      {w.steps.map((s) => (
        <li key={s.seq} className="flex flex-wrap items-baseline gap-x-2">
          <span className="rounded-full bg-teal-700 px-2 text-xs text-white">{s.seq}</span>
          <b>{s.name}</b>
          <span className="text-slate-600">– {authority(s)}{s.min_approvals > 1 && `, ${s.min_approvals} different people`}{s.scope === 'department' && ', same department as the requester'}{s.signature && ', ✎ electronic signature (password)'}
            {s.min_amount ? `, only for value ≥ ${Number(s.min_amount).toLocaleString()}` : ''}</span>
        </li>))}
    </ol>
  )
}

function Editor({ w, data, onCancel, onSaved }) {
  const [steps, setSteps] = useState(w.steps.map(toDraft))
  const [err, setErr] = useState('')
  const set = (i, k, v) => setSteps((l) => l.map((x, j) => (j === i ? { ...x, [k]: v } : x)))
  const move = (i, d) => setSteps((l) => { const a = [...l]; const j = i + d; if (j < 0 || j >= a.length) return a; [a[i], a[j]] = [a[j], a[i]]; return a })
  const save = async (e) => {
    e.preventDefault(); setErr('')
    try { onSaved(await api(`/workflows/${w.entity_type}`, { method: 'PUT', body: { steps: steps.map(toStep) } })) } catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={save} className="space-y-3">
      {steps.map((s, i) => (
        <div key={i} className="grid gap-2 rounded border bg-slate-50 p-3 sm:grid-cols-12">
          <div className="sm:col-span-1 text-sm font-semibold text-slate-500">#{i + 1}</div>
          <input className="input sm:col-span-3" required minLength={2} maxLength={60} placeholder="Step name (e.g. Manager review)" value={s.name} onChange={(e) => set(i, 'name', e.target.value)} />
          <select className="input sm:col-span-4" required value={s.approver} onChange={(e) => set(i, 'approver', e.target.value)} aria-label="Who approves">
            <option value="">Who approves…</option>
            <optgroup label="A role (anyone holding it)">{data.roles.map((r) => <option key={r.id} value={`r:${r.id}`}>{r.name}</option>)}</optgroup>
            <optgroup label="A permission (any role that includes it)">{data.permissions.map((p) => <option key={p} value={`p:${p}`}>{p}</option>)}</optgroup>
          </select>
          <label className="text-xs text-slate-600 sm:col-span-2">People needed
            <input className="input" type="number" min="1" max={data.limits.max_approvals} value={s.min_approvals} onChange={(e) => set(i, 'min_approvals', e.target.value)} /></label>
          <div className="flex items-end gap-2 sm:col-span-2 text-sm">
            <button type="button" aria-label="Move up" disabled={i === 0} onClick={() => move(i, -1)}>↑</button>
            <button type="button" aria-label="Move down" disabled={i === steps.length - 1} onClick={() => move(i, 1)}>↓</button>
            <button type="button" className="text-red-600" disabled={steps.length === 1} onClick={() => setSteps(steps.filter((_, j) => j !== i))}>Remove</button>
          </div>
          <label className="flex items-center gap-2 text-sm sm:col-span-12"><input type="checkbox" checked={!!s.signature} onChange={(e) => set(i, 'signature', e.target.checked)} />
            Approver must sign electronically (re-enter their password) at this step</label>
          {w.has_department && (
            <label className="flex items-center gap-2 text-sm sm:col-span-12"><input type="checkbox" checked={s.scope === 'department'} onChange={(e) => set(i, 'scope', e.target.checked ? 'department' : 'any')} />
              Approver must belong to the requester’s department (or have cross-department access)</label>)}
          {w.has_amount && (
            <label className="text-sm sm:col-span-12">Only for orders worth at least <input className="input inline-block w-32" type="number" min="0" step="any" placeholder="always" value={s.min_amount} onChange={(e) => set(i, 'min_amount', e.target.value)} />
              <span className="text-xs text-slate-500"> (leave empty to apply to every order)</span></label>)}
        </div>))}
      {err && <p className="text-sm text-red-600" role="alert">{err}</p>}
      <div className="flex flex-wrap gap-2">
        {steps.length < data.limits.max_steps && <button type="button" className="btn-ghost" onClick={() => setSteps([...steps, { ...blank }])}>+ Add step</button>}
        <button className="btn">Save workflow</button><button type="button" className="btn-ghost" onClick={onCancel}>Cancel</button>
      </div>
      <p className="text-xs text-slate-500">Steps run in order. Nobody can approve a record they created, and one person can never approve two steps of the same record.
        Records already part-way through approval keep the steps they started with.</p>
    </form>
  )
}

export default function Workflows() {
  const { can } = useAuth()
  const [data, setData] = useState(null)
  const [editing, setEditing] = useState(null)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const load = () => api('/workflows').then(setData).catch((x) => setErr(x.message))
  useEffect(() => { load() }, [])
  const write = can('workflow:write')
  const replace = (w) => { setData({ ...data, workflows: data.workflows.map((x) => (x.entity_type === w.entity_type ? w : x)) }); setEditing(null); setMsg(`${w.label}: workflow saved.`) }
  const reset = async (w) => {
    if (!window.confirm(`Reset the ${w.label.toLowerCase()} workflow to the standard single-step approval?`)) return
    setErr(''); setMsg('')
    try { replace(await api(`/workflows/${w.entity_type}/reset`, { method: 'POST' })) } catch (x) { setErr(x.message) }
  }
  return (
    <Page title="Approval workflows">
      <p className="text-sm text-slate-600">Decide who must approve each kind of record, in what order, and how many people. The standard setting is one step, as before.
        {!write && ' You can view the workflows; changing them needs the “workflow:write” permission.'} Every change is recorded in the audit trail.</p>
      {err && <p className="text-sm text-red-600" role="alert">{err}</p>}
      {msg && <p className="text-sm text-green-700" role="status">{msg}</p>}
      {!data ? <p className="text-slate-500">Loading…</p> : data.workflows.map((w) => (
        <section key={w.entity_type} className="space-y-3 rounded-lg border bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold">{w.label}</h2>
            <span className="text-xs text-slate-500">
              {w.is_default ? 'Standard (one step)' : `Customised${w.updated_by ? ` by ${w.updated_by}` : ''} ${when(w.updated_at)}`}
              {w.in_flight > 0 && ` · ${w.in_flight} in approval now`}</span>
          </div>
          {editing === w.entity_type ? <Editor w={w} data={data} onCancel={() => setEditing(null)} onSaved={replace} /> : (
            <>
              <Steps w={w} />
              {write && (
                <div className="flex gap-3 text-sm text-teal-700 underline">
                  <button onClick={() => { setMsg(''); setEditing(w.entity_type) }}>Edit steps</button>
                  {!w.is_default && <button onClick={() => reset(w)}>Reset to standard</button>}
                </div>)}
            </>)}
        </section>))}
    </Page>
  )
}
