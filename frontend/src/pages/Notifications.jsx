import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { Page } from '../components'

const STYLE = { critical: 'border-red-500 bg-red-50', warning: 'border-amber-500 bg-amber-50', info: 'border-teal-600 bg-white' }

export default function Notifications() {
  const [data, setData] = useState(null)
  useEffect(() => { api('/notifications').then(setData) }, [])
  if (!data) return <p className="text-slate-500">Loading…</p>
  return (
    <Page title="Notifications">
      <p className="text-sm text-slate-500">Live alerts based on current data and your permissions (low stock, expiry, pending approvals, overdue quality actions, SOP acknowledgements…).</p>
      {data.items.length === 0 && <p className="rounded-lg border bg-white p-4 text-sm">All clear – nothing needs your attention.</p>}
      <div className="space-y-2">
        {data.items.map((i, n) => (
          <Link key={n} to={i.link} className={`block rounded-lg border-l-4 border p-3 text-sm hover:shadow ${STYLE[i.severity]}`}>
            <span className="mr-2 text-xs font-semibold uppercase text-slate-500">{i.category}</span>{i.message}
          </Link>))}
      </div>
    </Page>
  )
}
