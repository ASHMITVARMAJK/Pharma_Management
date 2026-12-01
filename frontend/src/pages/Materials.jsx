import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { CreateForm, Page, Table } from '../components'

const toBody = (m) => ({ code: m.code, name: m.name, category_id: m.category?.id ?? null, unit: m.unit, reorder_level: Number(m.reorder_level),
  storage_conditions: m.storage_conditions ?? null, shelf_life_months: m.shelf_life_months ?? null, is_finished_product: m.is_finished_product,
  is_active: m.is_active })

export default function Materials() {
  const { can } = useAuth()
  const [rows, setRows] = useState([])
  const [cats, setCats] = useState([])
  const [q, setQ] = useState('')
  const [form, setForm] = useState(null) // null | 'new' | material
  const [err, setErr] = useState('')
  const load = () => api(`/materials${q ? `?q=${encodeURIComponent(q)}` : ''}`).then(setRows)
  useEffect(() => { load() }, [q])
  useEffect(() => { api('/material-categories').then(setCats) }, [])
  const write = can('material:write')

  const fields = [
    { name: 'code', label: 'Material code', required: true },
    { name: 'name', label: 'Name', required: true },
    { name: 'category_id', label: 'Category', options: cats },
    { name: 'unit', label: 'Unit (kg, L, pcs…)', required: true },
    { name: 'reorder_level', label: 'Reorder level', type: 'number' },
    { name: 'shelf_life_months', label: 'Shelf life (months)', type: 'number' },
    { name: 'storage_conditions', label: 'Storage conditions' },
  ]
  const initial = form && form !== 'new'
    ? { code: form.code, name: form.name, category_id: form.category?.id ?? null, unit: form.unit, reorder_level: form.reorder_level,
        shelf_life_months: form.shelf_life_months, storage_conditions: form.storage_conditions ?? '' }
    : { unit: 'kg' }
  const save = async (v) => {
    const finished = cats.find((c) => c.id === v.category_id)?.name === 'Finished Product'
    const body = { ...(form === 'new' ? { is_active: true } : toBody(form)), ...v, reorder_level: Number(v.reorder_level || 0),
      storage_conditions: v.storage_conditions || null, shelf_life_months: v.shelf_life_months || null, is_finished_product: finished }
    if (form === 'new') await api('/materials', { method: 'POST', body })
    else await api(`/materials/${form.id}`, { method: 'PUT', body })
    setForm(null); load()
  }
  const toggle = async (m) => {
    setErr('')
    try { await api(`/materials/${m.id}`, { method: 'PUT', body: { ...toBody(m), is_active: !m.is_active } }); load() } catch (x) { setErr(x.message) }
  }
  return (
    <Page title="Materials & Products" action={write && <button className="btn" onClick={() => setForm('new')}>Add material</button>}>
      <input className="input max-w-xs" placeholder="Search name or code…" value={q} onChange={(e) => setQ(e.target.value)} />
      {form && (<>
        {form !== 'new' && <p className="text-xs text-slate-500">Unit and product type cannot be changed once batches exist for this material.</p>}
        <CreateForm key={form === 'new' ? 'new' : form.id} fields={fields} initial={initial} onCancel={() => setForm(null)} onSubmit={save} /></>)}
      {err && <p className="text-sm text-red-600">{err}</p>}
      <Table rows={rows} columns={[
        { label: 'Code', key: 'code' }, { label: 'Name', key: 'name' },
        { label: 'Category', render: (r) => r.category?.name ?? '—' },
        { label: 'Unit', key: 'unit' }, { label: 'Reorder lvl', key: 'reorder_level' },
        { label: 'Shelf life (mo)', render: (r) => r.shelf_life_months ?? '—' },
        { label: 'Status', render: (r) => <span className={r.is_active ? 'text-green-700' : 'text-red-600'}>{r.is_active ? 'Active' : 'Inactive'}</span> },
        ...(write ? [{ label: '', render: (r) => (
          <div className="flex gap-3 text-sm text-teal-700 underline">
            <button onClick={() => setForm(r)}>Edit</button>
            <button onClick={() => toggle(r)}>{r.is_active ? 'Deactivate' : 'Activate'}</button>
          </div>) }] : []),
      ]} />
    </Page>
  )
}
