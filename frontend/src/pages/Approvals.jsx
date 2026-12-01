import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { Page, Table } from '../components'
import { signed, useSign } from '../esign'

// where each kind of record is decided (the same endpoints the module pages use)
const PATH = {
  purchase_order: (id) => ({ approve: `/purchase-orders/${id}/approve`, reject: `/purchase-orders/${id}/reject` }),
  requisition: (id) => ({ approve: `/requisitions/${id}/approve`, reject: `/requisitions/${id}/reject`, needsComment: true }),
  production_plan: (id) => ({ approve: `/production/plans/${id}/approve` }),
  formulation: (id) => ({ approve: `/production/formulations/${id}/approve` }),
  manufacturing_order: (id) => ({ approve: `/production/orders/${id}/authorize` }),
  recall: (id) => ({ approve: `/recalls/${id}/approve`, reject: `/recalls/${id}/reject`, needsComment: true }),
}

export default function Approvals() {
  const [items, setItems] = useState(null)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [ask, dialog] = useSign()
  const load = () => api('/approvals/inbox').then(setItems).catch((x) => setErr(x.message))
  useEffect(() => { load() }, [])
  const decide = async (it, action) => {
    setErr(''); setMsg('')
    const p = PATH[it.type](it.rid)
    let body
    if (action === 'reject') {
      const comment = p.needsComment ? window.prompt('Reason for rejection (required):') : ''
      if (p.needsComment && !(comment && comment.trim())) return
      body = p.needsComment ? { comment } : undefined
    } else if (p.needsComment) body = {}
    const call = (pw) => api(p[action], { method: 'POST', body: pw ? { ...(body || {}), password: pw } : body })
    try {
      const done = it.requires_signature
        ? await signed(ask, { meaning: `${action === 'approve' ? 'Approve' : 'Reject'} – ${it.step}`, record: `${it.type_label} ${it.number}` }, call)
        : (await call(), true)
      if (done) setMsg(`${it.number}: ${action === 'approve' ? 'your approval is recorded' : 'rejected'}${it.requires_signature ? ' and signed' : ''}.`)
    } catch (x) { setErr(x.message) }
    load()
  }
  return (
    <Page title="My approvals">
      {dialog}
      <p className="text-sm text-slate-600">Records waiting for <b>you</b> to decide the current approval step. Records you created, or that are waiting for someone else’s step, are not listed.
        Approval rules are set under <i>Approval workflows</i>.</p>
      {err && <p className="text-sm text-red-600" role="alert">{err}</p>}
      {msg && <p className="text-sm text-green-700" role="status">{msg}</p>}
      <Table rows={(items ?? []).map((i) => ({ ...i, rid: i.id, id: `${i.type}-${i.id}` }))} empty={items ? 'Nothing is waiting for your approval.' : 'Loading…'} columns={[
        { label: 'Type', render: (r) => r.type_label },
        { label: 'Record', render: (r) => <span><b>{r.number}</b><div className="text-xs text-slate-500">{r.summary}{r.amount != null && ` · value ${Number(r.amount).toLocaleString()}`}</div></span> },
        { label: 'Your step', render: (r) => (
          <span>Step {r.step_no} of {r.of}: <b>{r.step}</b>{r.required_at_step > 1 && <span className="text-slate-500"> ({r.approvals_at_step}/{r.required_at_step} approvals so far)</span>}</span>) },
        { label: 'Already approved', render: (r) => (r.approved_so_far.length ? r.approved_so_far.join('; ') : '—') },
        { label: '', render: (r) => (
          <div className="flex flex-wrap gap-3 text-sm text-teal-700 underline">
            <button onClick={() => decide(r, 'approve')}>Approve</button>
            {r.can_reject && <button onClick={() => decide(r, 'reject')}>Reject</button>}
            {r.requires_signature && <span className="text-xs text-slate-500 no-underline" title="You will be asked for your password">✎ signed step</span>}
            <Link to={r.link}>Open</Link>
          </div>) },
      ]} />
    </Page>
  )
}
