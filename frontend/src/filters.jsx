import { useEffect, useState } from 'react'
import { api } from './api'

/** Warehouse picker for list filters. Renders nothing if the user may not list warehouses. */
export function WarehouseFilter({ value, onChange }) {
  const [whs, setWhs] = useState([])
  useEffect(() => { api('/warehouses').then(setWhs).catch(() => {}) }, [])
  if (!whs.length) return null
  return (
    <select className="input max-w-xs" aria-label="Filter by warehouse" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">All warehouses</option>{whs.map((w) => <option key={w.id} value={w.id}>{w.code} – {w.name}</option>)}
    </select>
  )
}

/** Department picker for list filters. It only narrows the list; it never widens what the user may see. */
export function DepartmentFilter({ value, onChange }) {
  const [deps, setDeps] = useState([])
  useEffect(() => { api('/departments').then(setDeps).catch(() => {}) }, [])
  if (!deps.length) return null
  return (
    <select className="input max-w-xs" aria-label="Filter by department" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">All departments</option>{deps.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
    </select>
  )
}

export const qs = (params) => {
  const p = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null))
  const s = p.toString()
  return s ? `?${s}` : ''
}
