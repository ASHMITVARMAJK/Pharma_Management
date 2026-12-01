import { useEffect, useState } from 'react'
import { DepartmentFilter, qs } from '../filters'
import { api } from '../api'
import { useAuth } from '../auth'
import { Page, Table } from '../components'

const useAct = () => {
  const [err, setErr] = useState('')
  const run = async (fn) => { setErr(''); try { await fn(); return true } catch (x) { setErr(x.message); return false } }
  return [err, run, setErr]
}

function RoleChecks({ roles, value, onChange, disabled }) {
  const toggle = (id) => onChange(value.includes(id) ? value.filter((x) => x !== id) : [...value, id])
  return (
    <div className="grid gap-1 sm:grid-cols-2">
      {roles.map((r) => (
        <label key={r.id} className="flex items-center gap-2 text-sm">
          <input type="checkbox" disabled={disabled} checked={value.includes(r.id)} onChange={() => toggle(r.id)} />{r.name}
        </label>))}
    </div>
  )
}

function UserForm({ user, departments, roles, onDone, onCancel }) {
  const { user: me } = useAuth()
  const editing = !!user
  const [f, setF] = useState(() => ({
    employee_code: user?.employee_code ?? '', full_name: user?.full_name ?? '', email: user?.email ?? '', designation: user?.designation ?? '',
    department_id: user?.department?.id ?? '', password: '', role_ids: user?.roles.map((r) => r.id) ?? [],
  }))
  const [err, run] = useAct()
  const self = editing && user.id === me.id
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }))
  const submit = async (e) => {
    e.preventDefault()
    const body = { employee_code: f.employee_code, full_name: f.full_name, email: f.email, designation: f.designation || null,
      department_id: f.department_id ? Number(f.department_id) : null }
    if (!self || me.is_superuser) body.role_ids = f.role_ids
    if (f.password) body.password = f.password
    const ok = await run(() => (editing ? api(`/users/${user.id}`, { method: 'PATCH', body }) : api('/users', { method: 'POST', body: { ...body, password: f.password } })))
    if (ok) onDone()
  }
  return (
    <form onSubmit={submit} className="rounded-lg border bg-white p-4 grid gap-3 sm:grid-cols-2">
      <h2 className="sm:col-span-2 font-semibold">{editing ? `Edit ${user.full_name}` : 'New employee'}</h2>
      <input className="input" required placeholder="Employee code" value={f.employee_code} onChange={(e) => set('employee_code', e.target.value)} />
      <input className="input" required placeholder="Full name" value={f.full_name} onChange={(e) => set('full_name', e.target.value)} />
      <input className="input" required type="email" placeholder="Email (sign-in name)" value={f.email} onChange={(e) => set('email', e.target.value)} />
      <input className="input" placeholder="Designation" value={f.designation} onChange={(e) => set('designation', e.target.value)} />
      <select className="input" value={f.department_id} onChange={(e) => set('department_id', e.target.value)}>
        <option value="">Department…</option>{departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
      <input className="input" type="password" autoComplete="new-password" required={!editing} minLength={8}
        placeholder={editing ? 'New password (leave blank to keep; also unlocks)' : 'Initial password (8+ chars, letter + digit)'} value={f.password} onChange={(e) => set('password', e.target.value)} />
      <div className="sm:col-span-2">
        <div className="text-sm text-slate-600 mb-1">Roles {self && !me.is_superuser && <span className="text-xs">(you cannot change your own roles)</span>}</div>
        <RoleChecks roles={roles} value={f.role_ids} onChange={(v) => set('role_ids', v)} disabled={self && !me.is_superuser} />
      </div>
      {err && <p className="sm:col-span-2 text-sm text-red-600">{err}</p>}
      <div className="sm:col-span-2 flex gap-2"><button className="btn">Save</button><button type="button" className="btn-ghost" onClick={onCancel}>Cancel</button></div>
    </form>
  )
}

function People() {
  const { user: me, can } = useAuth()
  const [rows, setRows] = useState([])
  const [depts, setDepts] = useState([])
  const [roles, setRoles] = useState([])
  const [form, setForm] = useState(null) // null | 'new' | user
  const [q, setQ] = useState('')
  const [dept, setDept] = useState('')
  const [err, run] = useAct()
  const load = () => api(`/users${qs({ department_id: dept })}`).then(setRows)
  useEffect(() => { load() }, [dept])
  useEffect(() => { api('/departments').then(setDepts); api('/roles').then(setRoles) }, [])
  const shown = rows.filter((u) => !q || `${u.full_name} ${u.email} ${u.employee_code}`.toLowerCase().includes(q.toLowerCase()))
  const toggle = (u) => run(async () => { await api(`/users/${u.id}`, { method: 'PATCH', body: { is_active: !u.is_active } }); load() })
  const unlock = (u) => run(async () => { await api(`/users/${u.id}/unlock`, { method: 'POST' }); load() })
  const write = can('user:write')
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        {write && <button className="btn" onClick={() => setForm('new')}>Add employee</button>}
        <input className="input max-w-xs" placeholder="Search name, email or code…" value={q} onChange={(e) => setQ(e.target.value)} />
        <DepartmentFilter value={dept} onChange={setDept} />
      </div>
      {form && <UserForm user={form === 'new' ? null : form} departments={depts} roles={roles} onCancel={() => setForm(null)} onDone={() => { setForm(null); load() }} />}
      {err && <p className="text-sm text-red-600">{err}</p>}
      <Table rows={shown} columns={[
        { label: 'Code', key: 'employee_code' }, { label: 'Name', key: 'full_name' }, { label: 'Email', key: 'email' },
        { label: 'Department', render: (r) => r.department?.name ?? '—' },
        { label: 'Roles', render: (r) => r.roles.map((x) => x.name).join(', ') || (r.is_superuser ? 'Super administrator' : '—') },
        { label: 'Status', render: (r) => (<>
          <span className={r.is_active ? 'text-green-700' : 'text-red-600'}>{r.is_active ? 'Active' : 'Inactive'}</span>
          {r.locked && <span className="ml-2 rounded bg-amber-200 px-2 py-0.5 text-xs">locked</span>}</>) },
        ...(write ? [{ label: '', render: (r) => (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            {(!r.is_superuser || me.is_superuser) && <button onClick={() => setForm(r)}>Edit</button>}
            {r.locked && <button onClick={() => unlock(r)}>Unlock</button>}
            {r.id !== me.id && (!r.is_superuser || me.is_superuser) && <button onClick={() => toggle(r)}>{r.is_active ? 'Deactivate' : 'Activate'}</button>}
          </div>) }] : []),
      ]} />
    </div>
  )
}

function RoleEditor() {
  const { can } = useAuth()
  const [roles, setRoles] = useState([])
  const [perms, setPerms] = useState([])
  const [sel, setSel] = useState(null)
  const [draft, setDraft] = useState([])
  const [name, setName] = useState('')
  const [msg, setMsg] = useState('')
  const [err, run] = useAct()
  const load = async (keep) => {
    const r = await api('/roles/detail'); setRoles(r)
    const cur = r.find((x) => x.id === (keep ?? sel)) ?? r[0]
    if (cur) { setSel(cur.id); setDraft(cur.permissions) }
  }
  useEffect(() => { load(); api('/permissions').then(setPerms) }, [])
  const role = roles.find((r) => r.id === sel)
  const groups = perms.reduce((g, p) => { const k = p.split(':')[0]; (g[k] ||= []).push(p); return g }, {})
  const writable = can('role:write') && role && !role.locked
  const toggle = (p) => setDraft(draft.includes(p) ? draft.filter((x) => x !== p) : [...draft, p])
  const save = () => run(async () => { await api(`/roles/${sel}/permissions`, { method: 'PUT', body: { permissions: draft } }); setMsg('Saved – applies immediately to everyone with this role.'); await load(sel) })
  const create = (e) => { e.preventDefault(); run(async () => { const r = await api('/roles', { method: 'POST', body: { name, permissions: [] } }); setName(''); await load(r.id) }) }
  const dirty = role && JSON.stringify([...draft].sort()) !== JSON.stringify([...role.permissions].sort())
  return (
    <div className="grid gap-4 lg:grid-cols-[16rem_1fr]">
      <div className="space-y-2">
        {roles.map((r) => (
          <button key={r.id} onClick={() => { setSel(r.id); setDraft(r.permissions); setMsg('') }}
            className={`block w-full rounded border px-3 py-2 text-left text-sm ${sel === r.id ? 'border-teal-700 bg-teal-50' : 'bg-white hover:bg-slate-50'}`}>
            {r.name}<div className="text-xs text-slate-500">{r.users} user(s){r.locked && ' · locked'}</div>
          </button>))}
        {can('role:write') && (
          <form onSubmit={create} className="flex gap-2 pt-2">
            <input className="input" required minLength={2} placeholder="New role name" value={name} onChange={(e) => setName(e.target.value)} />
            <button className="btn">Add</button>
          </form>)}
      </div>
      {role && (
        <div className="rounded-lg border bg-white p-4 space-y-3">
          <h2 className="font-semibold">{role.name}</h2>
          {role.locked && <p className="text-sm text-slate-600">Administrator roles always hold every permission and cannot be edited.</p>}
          {!can('role:write') && <p className="text-sm text-slate-600">You can view roles but not change them.</p>}
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {Object.entries(groups).map(([g, list]) => (
              <fieldset key={g} className="rounded border p-2">
                <legend className="px-1 text-xs font-semibold uppercase text-slate-500">{g}</legend>
                {list.map((p) => (
                  <label key={p} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" disabled={!writable} checked={draft.includes(p)} onChange={() => toggle(p)} />{p.split(':')[1]}
                  </label>))}
              </fieldset>))}
          </div>
          {err && <p className="text-sm text-red-600">{err}</p>}
          {msg && !err && <p className="text-sm text-green-700">{msg}</p>}
          {writable && <button className="btn" disabled={!dirty} onClick={save}>Save permissions</button>}
          <p className="text-xs text-slate-500">You can only grant permissions you hold yourself. Changes are written to the audit trail.</p>
        </div>)}
    </div>
  )
}

export default function Employees() {
  const [tab, setTab] = useState('Employees')
  return (
    <Page title="Employees & Roles">
      <div className="flex gap-1 border-b">
        {['Employees', 'Roles & permissions'].map((t) => (
          <button key={t} onClick={() => setTab(t)} className={`px-4 py-2 text-sm ${tab === t ? 'border-b-2 border-teal-700 font-semibold text-teal-800' : 'text-slate-500'}`}>{t}</button>))}
      </div>
      {tab === 'Employees' ? <People /> : <RoleEditor />}
    </Page>
  )
}
