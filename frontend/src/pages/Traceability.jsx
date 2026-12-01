import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth'
import { api } from '../api'
import { Page, Table } from '../components'

const d = (v) => (v ? new Date(v).toLocaleString() : '—')
const Section = ({ title, children }) => (
  <section className="rounded-lg border bg-white p-4 space-y-2"><h2 className="font-semibold">{title}</h2>{children}</section>)
const BatchLink = ({ b, onOpen }) => (
  <button className="text-teal-700 underline" onClick={() => onOpen(b.id)}>{b.batch_number}</button>)

export default function Traceability() {
  const { can } = useAuth()
  const [q, setQ] = useState('')
  const [hits, setHits] = useState(null)
  const [t, setT] = useState(null)
  const [err, setErr] = useState('')
  const search = async (e) => {
    e.preventDefault(); setErr(''); setT(null)
    try { setHits(await api(`/trace/search?q=${encodeURIComponent(q)}`)) } catch (x) { setErr(x.message) }
  }
  const open = async (id) => {
    setErr('')
    try { setT(await api(`/trace/batch/${id}`)); window.scrollTo({ top: 0 }) } catch (x) { setErr(x.message) }
  }
  const who = (id) => (id && t?.people[id]) || (id ? `user #${id}` : '—')
  const [params] = useSearchParams()
  useEffect(() => { // arrive from a scan: /traceability?q=<batch number>
    const q0 = params.get('q')
    if (!q0) return
    setQ(q0)
    api(`/trace/search?q=${encodeURIComponent(q0)}`).then((h) => {
      const exact = h.find((x) => x.batch_number.toLowerCase() === q0.toLowerCase())
      if (exact || h.length === 1) open((exact || h[0]).id)
      else setHits(h)
    }).catch((x) => setErr(x.message))
  }, [])

  return (
    <Page title="Batch Traceability & Recall">
      <form onSubmit={search} className="flex gap-2">
        <input className="input max-w-md" required placeholder="Batch no., supplier batch no., or material…" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn">Search</button>
      </form>
      {err && <p className="text-sm text-red-600">{err}</p>}
      {hits && !t && (
        <Table rows={hits} empty="No matching batches" columns={[
          { label: 'Batch', render: (r) => <BatchLink b={r} onOpen={open} /> }, { label: 'Material', render: (r) => `${r.material_code} – ${r.material_name}` },
          { label: 'Supplier batch', render: (r) => r.supplier_batch_no ?? '—' }, { label: 'Status', key: 'status' },
          { label: 'Qty', render: (r) => `${r.quantity} ${r.unit}` }, { label: 'Expiry', key: 'expiry_date' }]} />)}

      {t && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-4">
            <button className="btn-ghost" onClick={() => setT(null)}>← Back to results</button>
            {can('recall:write') && <Link className="text-sm text-red-700 underline" to={`/recalls?new=${t.batch.id}`}>Start a recall from this batch</Link>}
          </div>
          <Section title={`${t.batch.batch_number} – ${t.batch.material_code} ${t.batch.material_name} (${t.kind === 'finished' ? 'finished product' : 'raw material'})`}>
            <div className="grid gap-x-8 gap-y-1 text-sm sm:grid-cols-3">
              <div>Status: <b>{t.batch.status}</b></div><div>On hand: <b>{t.batch.quantity} {t.batch.unit}</b></div>
              <div>Expiry: <b>{t.batch.expiry_date ?? '—'}</b></div><div>Mfg date: {t.batch.mfg_date ?? '—'}</div>
              <div>Supplier batch: {t.batch.supplier_batch_no ?? '—'}</div>
              <div>Released: {t.release ? `${d(t.release.released_at)} by ${who(t.release.released_by)} (${t.release.inspection})` : 'not via QC inspection'}</div>
            </div>
          </Section>

          {(t.lineage.parent || t.lineage.children.length > 0) && <Section title={`Lot lineage (${t.lineage.family_size} batches)`}>
            <div className="text-sm space-y-1">
              {t.lineage.root && <div>Original batch: <BatchLink b={t.lineage.root} onOpen={open} /> – receipt / production origin and the recall apply to the whole lot</div>}
              {t.lineage.parent && <div>Split or reworked from: <BatchLink b={t.lineage.parent} onOpen={open} /></div>}
              {t.lineage.children.length > 0 && <div>Split / reworked into: {t.lineage.children.map((b) => (
                <span key={b.id} className="mr-3"><BatchLink b={b} onOpen={open} /> ({b.quantity} {b.unit}, {b.status})</span>))}</div>}
            </div>
          </Section>}

          {t.receipt && <Section title="Origin – goods receipt">
            <p className="text-sm">Supplier <b>{t.receipt.supplier}</b> · PO {t.receipt.po_number} · GRN {t.receipt.grn_number} · invoice {t.receipt.invoice_no ?? '—'} · received {d(t.receipt.received_at)} by {who(t.receipt.received_by)}</p></Section>}

          {t.production && <Section title={`Origin – manufacturing order ${t.production.mo_number}`}>
            <p className="text-sm">Produced {t.production.quantity_produced}, rejected {t.production.quantity_rejected}, reworked {t.production.quantity_reworked} (returned to stock {t.production.rework_returned_qty}) · started {d(t.production.started_at)}, completed {d(t.production.completed_at)} · authorized by {who(t.production.authorized_by)}</p>
            <h3 className="text-sm font-medium mt-2">Raw materials consumed</h3>
            <Table rows={t.production.inputs.map((i, n) => ({ ...i, id: n }))} columns={[
              { label: 'Batch', render: (r) => <BatchLink b={r.batch} onOpen={open} /> }, { label: 'Material', render: (r) => `${r.batch.material_code} – ${r.batch.material_name}` },
              { label: 'Consumed', render: (r) => `${r.consumed_qty} ${r.batch.unit}` },
              { label: 'Supplier / PO / GRN', render: (r) => r.receipt ? `${r.receipt.supplier} · ${r.receipt.po_number} · ${r.receipt.grn_number}` : '—' }]} />
            <h3 className="text-sm font-medium mt-2">Production stages</h3>
            <ul className="text-sm">{t.production.stages.map((s) => <li key={s.name}>{s.name}: {s.status} {s.completed_at && `(${d(s.completed_at)}, ${who(s.recorded_by)})`}</li>)}</ul>
          </Section>}

          {t.kind === 'raw' && <Section title="Used in production">
            <Table rows={t.used_in.map((u, n) => ({ ...u, id: n }))} empty="Not consumed in any manufacturing order" columns={[
              { label: 'MO', key: 'mo_number' }, { label: 'Consumed', key: 'consumed_qty' }, { label: 'From batch', render: (r) => r.from_batch ?? '—' },
              { label: 'Finished batch', render: (r) => r.finished_batch ? <BatchLink b={r.finished_batch} onOpen={open} /> : '—' },
              { label: 'Product', render: (r) => r.finished_batch?.material_name ?? '—' }]} /></Section>}

          <Section title="Recall impact">
            <p className="text-sm">Affected finished batches: {t.recall.affected_finished_batches.map((b) => <span key={b.id} className="mr-2"><BatchLink b={b} onOpen={open} /> ({b.quantity} on hand, {b.status})</span>)}{t.recall.affected_finished_batches.length === 0 && 'none'}</p>
            <p className="text-sm">Dispatched to customers: <b>{t.recall.total_dispatched}</b> · Still in stock: <b>{t.recall.total_in_stock}</b></p>
            <Table rows={t.recall.customers.map((c, n) => ({ ...c, id: n }))} empty="No dispatches to customers" columns={[
              { label: 'Customer', render: (r) => `${r.customer_code} – ${r.customer}` }, { label: 'Quantity received', key: 'quantity' },
              { label: 'Dispatches', render: (r) => r.dispatches.join(', ') }]} />
          </Section>

          {t.dispatches.length > 0 && <Section title="Dispatch history">
            <Table rows={t.dispatches.map((x, n) => ({ ...x, id: n }))} columns={[
              { label: 'Dispatch', key: 'dispatch_number' }, { label: 'Customer', key: 'customer' }, { label: 'Batch', key: 'batch_number' },
              { label: 'Qty', key: 'quantity' }, { label: 'Status', key: 'status' }, { label: 'Dispatched', render: (r) => d(r.dispatched_at) }]} /></Section>}

          <Section title="Quality history">
            <Table rows={t.inspections.map((x, n) => ({ ...x, id: n }))} empty="No inspections recorded" columns={[
              { label: 'No.', key: 'number' }, { label: 'Template', key: 'template' }, { label: 'Status', key: 'status' },
              { label: 'Inspector', render: (r) => who(r.inspector_id) }, { label: 'Decided by', render: (r) => who(r.decided_by) },
              { label: 'Failed params', render: (r) => r.failed_parameters.join(', ') || '—' }]} />
            {t.deviations.length > 0 && <p className="text-sm">Deviations: {t.deviations.map((v) => `${v.number} (${v.severity}, ${v.status})`).join('; ')}</p>}
          </Section>

          <Section title="Stock movements">
            <Table rows={t.ledger.map((x, n) => ({ ...x, id: n }))} columns={[
              { label: 'When', render: (r) => d(r.created_at) }, { label: 'Type', key: 'type' }, { label: 'Qty', key: 'quantity' },
              { label: 'Reference', render: (r) => r.reference ?? '—' }, { label: 'By', render: (r) => who(r.user_id) }, { label: 'Note', render: (r) => r.reason ?? '' }]} />
          </Section>
          <Section title="Employee activity">
            <Table rows={t.activity.map((x, n) => ({ ...x, id: n }))} empty="No audit entries" columns={[
              { label: 'When', render: (r) => d(r.timestamp) }, { label: 'By', render: (r) => who(r.user_id) }, { label: 'Action', key: 'action' },
              { label: 'Before', render: (r) => r.old ? <code className="text-xs">{JSON.stringify(r.old)}</code> : '—' },
              { label: 'After', render: (r) => r.new ? <code className="text-xs">{JSON.stringify(r.new)}</code> : '—' }]} />
          </Section>
        </div>)}
    </Page>
  )
}
