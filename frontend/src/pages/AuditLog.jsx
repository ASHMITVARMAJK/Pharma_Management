import { useEffect, useState } from 'react'
import { api } from '../api'
import { Page, Table } from '../components'

export default function AuditLog() {
  const [rows, setRows] = useState([])
  const [f, setF] = useState({ entity: '', user_id: '', date_from: '', date_to: '' })
  const [users, setUsers] = useState([])
  const [err, setErr] = useState('')
  const load = () => {
    const p = new URLSearchParams(Object.entries(f).filter(([, v]) => v))
    api(`/audit-logs?${p}&limit=500`).then(setRows).catch((x) => setErr(x.message))
  }
  useEffect(() => { load() }, [f])
  useEffect(() => { api('/users').then(setUsers).catch(() => {}) }, [])
  const json = (o) => (o ? <code className="text-xs break-all">{JSON.stringify(o)}</code> : '—')
  return (
    <Page title="Audit Trail">
      <p className="text-sm text-slate-500">Read-only record of who did what and when. Entries cannot be edited or deleted through the application.</p>
      <div className="flex flex-wrap gap-2">
        <input className="input max-w-[12rem]" placeholder="Entity (e.g. material_batch)" value={f.entity} onChange={(e) => setF({ ...f, entity: e.target.value })} />
        {users.length > 0 && <select className="input max-w-[14rem]" value={f.user_id} onChange={(e) => setF({ ...f, user_id: e.target.value })}>
          <option value="">All users</option>{users.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}</select>}
        <input className="input max-w-[10rem]" type="date" value={f.date_from} onChange={(e) => setF({ ...f, date_from: e.target.value })} />
        <input className="input max-w-[10rem]" type="date" value={f.date_to} onChange={(e) => setF({ ...f, date_to: e.target.value })} />
      </div>
      {err && <p className="text-sm text-red-600">{err}</p>}
      <Table rows={rows} columns={[
        { label: 'Time', render: (r) => new Date(r.timestamp).toLocaleString() },
        { label: 'User', render: (r) => (r.user_name ? `${r.user_name} (${r.employee_code})` : '—') }, { label: 'Action', key: 'action' },
        { label: 'Entity', render: (r) => `${r.entity} #${r.entity_id}` },
        { label: 'Before', render: (r) => json(r.old_values) }, { label: 'After', render: (r) => json(r.new_values) },
      ]} />
    </Page>
  )
}
