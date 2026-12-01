import { useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Link } from 'react-router-dom'
import { api } from '../api'

const TILES = [
  ['employees', 'Active employees'], ['departments', 'Departments'], ['suppliers', 'Active suppliers'],
  ['materials', 'Raw materials'], ['finished_products', 'Finished products'],
  ['pending_inspections', 'Pending inspections'], ['open_deviations', 'Open deviations'],
  ['batches_in_quarantine', 'Batches in quarantine'], ['active_orders', 'Active production orders'],
  ['completed_orders', 'Completed production orders'],
  ['pending_dispatches', 'Dispatches awaiting shipment'], ['delivered_dispatches', 'Delivered dispatches'],
]
const PO_ORDER = ['draft', 'pending_approval', 'approved', 'partially_received', 'received', 'rejected', 'cancelled']

// Categorical slots 1-3 of the validated chart palette (blue, orange, aqua); single-series charts use the app's teal.
const C1 = '#2a78d6', C2 = '#eb6834', C3 = '#1baf7a', TEAL = '#0f766e'
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const monthLabel = (k) => `${MONTHS[Number(k.slice(5)) - 1]} ${k.slice(2, 4)}`
const SLATE = '#64748b'

/** Month-by-month bar chart. series: [{key, label, color}]. >=2 series -> legend; stacked bars get a 2px gap.
 *  A table view is always available (not colour-only). */
function Trend({ title, link, data, series, stacked = false, note, fmt = (v) => v }) {
  const rows = (data || []).map((r) => ({ ...r, label: monthLabel(r.month) }))
  const empty = rows.every((r) => series.every((s) => !r[s.key]))
  return (
    <Card title={title} link={link}>
      {empty ? <p className="text-sm text-slate-500 py-8 text-center">No activity in this period</p> : (
        <div className="h-52"><ResponsiveContainer>
          <BarChart data={rows} barCategoryGap="30%" margin={{ top: 4, right: 8, left: -8, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
            <XAxis dataKey="label" tick={{ fontSize: 11, fill: SLATE }} tickLine={false} axisLine={{ stroke: '#cbd5e1' }} />
            <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: SLATE }} tickLine={false} axisLine={false} />
            <Tooltip cursor={{ fill: '#f1f5f9' }} formatter={(v, n) => [fmt(v), n]} />
            {series.length > 1 && <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} formatter={(v) => <span style={{ color: SLATE }}>{v}</span>} />}
            {series.map((s, i) => (
              <Bar key={s.key} dataKey={s.key} name={s.label} fill={s.color} maxBarSize={18} stackId={stacked ? 'a' : undefined}
                stroke={stacked ? '#ffffff' : undefined} strokeWidth={stacked ? 2 : 0}
                radius={stacked ? (i === series.length - 1 ? [4, 4, 0, 0] : 0) : [4, 4, 0, 0]} />))}
          </BarChart>
        </ResponsiveContainer></div>)}
      {note && <p className="text-xs text-slate-500">{note}</p>}
      <details className="text-xs text-slate-600">
        <summary className="cursor-pointer text-teal-700">Table view</summary>
        <table className="mt-2 w-full"><thead><tr className="text-left text-slate-500"><th>Month</th>{series.map((s) => <th key={s.key}>{s.label}</th>)}</tr></thead>
          <tbody>{rows.map((r) => <tr key={r.month} className="border-t"><td>{r.label}</td>{series.map((s) => <td key={s.key}>{r[s.key] == null ? '—' : fmt(r[s.key])}</td>)}
            {'pass_rate' in r && <td>{r.pass_rate == null ? '—' : `${r.pass_rate}% pass`}</td>}</tr>)}</tbody></table>
      </details>
    </Card>
  )
}

const Card = ({ title, link, children }) => (
  <section className="rounded-lg bg-white p-4 shadow-sm border space-y-3">
    <div className="flex items-center justify-between"><h2 className="font-semibold text-slate-700">{title}</h2>{link && <Link to={link} className="text-xs text-teal-700 underline">Open</Link>}</div>
    {children}
  </section>
)
const Stat = ({ value, label, warn }) => (
  <div><div className={`text-2xl font-semibold ${warn && value > 0 ? 'text-amber-600' : 'text-teal-800'}`}>{value}</div><div className="text-xs text-slate-500">{label}</div></div>
)

export default function Dashboard() {
  const [data, setData] = useState(null)
  const [ov, setOv] = useState(null)
  const [tr, setTr] = useState(null)
  const [months, setMonths] = useState(6)
  useEffect(() => { api('/dashboard/summary').then(setData); api('/dashboard/overview').then(setOv).catch(() => setOv({})) }, [])
  useEffect(() => { api(`/dashboard/trends?months=${months}`).then(setTr).catch(() => setTr({})) }, [months])
  if (!data) return <p className="text-slate-500">Loading…</p>
  const chart = TILES.map(([k, label]) => ({ name: label, value: data[k] }))
  const po = ov?.purchase_orders
  const poChart = po ? PO_ORDER.filter((s) => po.by_status[s]).map((s) => ({ name: s.replace('_', ' '), count: po.by_status[s] })) : []
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Dashboard</h1>
      <div className="grid gap-4 grid-cols-2 lg:grid-cols-5">
        {TILES.map(([k, label]) => (
          <div key={k} className="rounded-lg bg-white p-4 shadow-sm border">
            <div className="text-3xl font-semibold text-teal-800">{data[k]}</div>
            <div className="text-sm text-slate-500">{label}</div>
          </div>
        ))}
      </div>
      <div className="rounded-lg bg-white p-4 shadow-sm border h-72">
        <ResponsiveContainer>
          <BarChart data={chart}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="name" tick={{ fontSize: 12 }} />
            <YAxis allowDecimals={false} />
            <Tooltip />
            <Bar dataKey="value" fill="#0f766e" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>

      {tr && tr.months && (
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold">Trends</h2>
            <div className="flex gap-1 text-sm" role="group" aria-label="Period">
              {[6, 12].map((m) => (
                <button key={m} onClick={() => setMonths(m)} className={`rounded px-3 py-1 border ${months === m ? 'bg-teal-700 text-white border-teal-700' : 'bg-white text-slate-600'}`}>{m} months</button>))}
            </div>
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            {tr.production && <Trend title="Production" link="/production" data={tr.production} fmt={(v) => Number(v).toLocaleString()}
              series={[{ key: 'produced', label: 'Produced', color: C1 }, { key: 'rejected', label: 'Rejected', color: C2 }, { key: 'reworked', label: 'Reworked', color: C3 }]}
              note="Quantities from manufacturing orders, by the month they were completed." />}
            {tr.quality && <Trend title="Quality – inspection decisions" link="/quality" data={tr.quality} stacked
              series={[{ key: 'approved', label: 'Approved', color: C1 }, { key: 'rejected', label: 'Rejected', color: C2 }]}
              note={`Deviations opened in this period: ${tr.quality.reduce((a, r) => a + r.deviations, 0)}. Table view shows monthly pass rate.`} />}
            {tr.dispatch && <Trend title="Dispatch – shipments" link="/distribution" data={tr.dispatch}
              series={[{ key: 'shipments', label: 'Shipments', color: TEAL }]}
              note={`Units shipped in this period: ${tr.dispatch.reduce((a, r) => a + r.units, 0).toLocaleString()}.`} />}
            {tr.procurement && <Trend title="Procurement – purchase order value" link="/purchase-orders" data={tr.procurement} fmt={(v) => Number(v).toLocaleString()}
              series={[{ key: 'value', label: 'PO value', color: TEAL }]}
              note="Value of purchase orders raised that month (cancelled and rejected orders excluded)." />}
            {tr.inventory && <Trend title="Inventory – stock movements" link="/inventory" data={tr.inventory}
              series={[{ key: 'receipts', label: 'Receipts', color: C1 }, { key: 'issues', label: 'Issues', color: C2 }, { key: 'transfers', label: 'Transfers', color: C3 }]}
              note="Number of ledger entries, not quantities (materials have different units)." />}
          </div>
        </section>)}

      {ov && (
        <div className="grid gap-4 lg:grid-cols-2">
          {po && (
            <Card title="Purchase orders" link="/purchase-orders">
              <div className="grid grid-cols-3 gap-3">
                <Stat value={po.pending_approval} label="awaiting approval" warn />
                <Stat value={po.overdue} label="overdue deliveries" warn />
                <Stat value={po.committed_value.toLocaleString()} label="committed value" />
              </div>
              <div className="h-44"><ResponsiveContainer><BarChart data={poChart}>
                <CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="name" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} /><Tooltip />
                <Bar dataKey="count" fill="#0f766e" radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer></div>
            </Card>)}

          {ov.requisitions && (
            <Card title="Purchase requisitions" link="/requisitions">
              <div className="grid grid-cols-2 gap-3">
                <Stat value={ov.requisitions.pending_approval} label="awaiting department approval" warn />
                <Stat value={ov.requisitions.awaiting_conversion} label="approved, waiting for a PO" warn />
              </div>
              {ov.plans && (<div className="grid grid-cols-3 gap-3 border-t pt-3">
                <Stat value={ov.plans.active} label="active production plans" />
                <Stat value={ov.plans.awaiting_approval} label="plans awaiting approval" warn />
                <Stat value={ov.plans.delayed} label="delayed plans" warn />
              </div>)}
            </Card>)}

          {ov.suppliers && (
            <Card title="Suppliers" link="/suppliers">
              <div className="grid grid-cols-2 gap-3">
                <Stat value={ov.suppliers.active} label="active suppliers" />
                <Stat value={ov.suppliers.documents_expiring} label="licences / certificates expiring" warn />
              </div>
              <table className="w-full text-sm"><thead><tr className="text-left text-xs text-slate-500"><th>Supplier</th><th>Score</th><th>On-time</th><th>QC reject</th></tr></thead>
                <tbody>{ov.suppliers.ranking.length === 0 && <tr><td className="text-slate-500" colSpan={4}>No suppliers yet</td></tr>}
                  {ov.suppliers.ranking.map((s) => (<tr key={s.code} className="border-t"><td className="py-1">{s.name}</td><td>{s.score ?? '—'}</td>
                    <td>{s.on_time_pct == null ? '—' : `${s.on_time_pct}%`}</td><td>{s.rejection_pct == null ? '—' : `${s.rejection_pct}%`}</td></tr>))}</tbody></table>
            </Card>)}

          {ov.warehouse_stock && (
            <Card title="Warehouse inventory (batches with stock)" link="/inventory">
              <div className="h-52"><ResponsiveContainer><BarChart data={ov.warehouse_stock}>
                <CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="warehouse" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} /><Tooltip /><Legend />
                <Bar dataKey="released" stackId="a" fill="#0f766e" name="Released" />
                <Bar dataKey="quarantine" stackId="a" fill="#d97706" name="Quarantine" />
                <Bar dataKey="rejected" stackId="a" fill="#dc2626" name="Rejected" />
                <Bar dataKey="recalled" stackId="a" fill="#7f1d1d" name="Recalled" /></BarChart></ResponsiveContainer></div>
              <div className="text-xs text-slate-500">{ov.warehouse_stock.map((w) => `${w.warehouse}: ${w.materials} materials · ${w.near_expiry} near expiry · ${w.expired} expired`).join('  |  ')}</div>
            </Card>)}

          {ov.recalls && (
            <Card title="Product recalls" link="/recalls">
              <div className="grid grid-cols-2 gap-3">
                <Stat value={ov.recalls.in_progress} label="recalls in progress" warn />
                <Stat value={ov.recalls.awaiting_approval} label="awaiting approval" warn />
                <Stat value={ov.recalls.customers_to_notify} label="customers still to notify" warn />
                <Stat value={ov.recalls.outstanding_qty} label="units not yet accounted for" warn />
              </div>
            </Card>)}

          {ov.departments && (
            <Card title="Department summary">
              <table className="w-full text-sm"><thead><tr className="text-left text-xs text-slate-500"><th>Department</th><th>Staff</th><th>Open requisitions</th><th>Open plans</th><th>Documents</th></tr></thead>
                <tbody>{ov.departments.map((d) => (<tr key={d.department} className="border-t"><td className="py-1">{d.department}</td><td>{d.employees}</td><td>{d.open_requisitions}</td><td>{d.open_plans}</td><td>{d.documents}</td></tr>))}</tbody></table>
            </Card>)}

          {(ov.regulatory || ov.qualifications) && (
            <Card title="Compliance watch">
              <div className="grid grid-cols-2 gap-3">
                {ov.regulatory && <Stat value={ov.regulatory.expiring} label="regulatory / inspection records due within 60 days" warn />}
                {ov.qualifications && <><Stat value={ov.qualifications.expired} label="expired qualifications" warn /><Stat value={ov.qualifications.expiring} label="qualifications expiring within 60 days" warn />
                  <Stat value={ov.qualifications.unverified} label="qualifications not yet verified" /></>}
              </div>
            </Card>)}
        </div>)}
    </div>
  )
}
