import { Suspense, lazy, useEffect, useState } from 'react'
import { NavLink, Navigate, Outlet, Route, Routes } from 'react-router-dom'
import { api } from './api'
import { useAuth } from './auth'
import Login from './pages/Login'
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Employees = lazy(() => import('./pages/Employees'))
const Suppliers = lazy(() => import('./pages/Suppliers'))
const Materials = lazy(() => import('./pages/Materials'))
const AuditLog = lazy(() => import('./pages/AuditLog'))
const PurchaseOrders = lazy(() => import('./pages/PurchaseOrders'))
const Inventory = lazy(() => import('./pages/Inventory'))
const Quality = lazy(() => import('./pages/Quality'))
const Production = lazy(() => import('./pages/Production'))
const Distribution = lazy(() => import('./pages/Distribution'))
const Traceability = lazy(() => import('./pages/Traceability'))
const Documents = lazy(() => import('./pages/Documents'))
const Reports = lazy(() => import('./pages/Reports'))
const Notifications = lazy(() => import('./pages/Notifications'))
const Account = lazy(() => import('./pages/Account'))
const Requisitions = lazy(() => import('./pages/Requisitions'))
const Qualifications = lazy(() => import('./pages/Qualifications'))
const Scan = lazy(() => import('./pages/Scan'))
const Approvals = lazy(() => import('./pages/Approvals'))
const Workflows = lazy(() => import('./pages/Workflows'))
const Signatures = lazy(() => import('./pages/Signatures'))
const Recalls = lazy(() => import('./pages/Recalls'))

const NAV = [
  { to: '/', label: 'Dashboard', end: true },
  { to: '/notifications', label: 'Notifications', badge: true },
  { to: '/approvals', label: 'My approvals' },
  { to: '/requisitions', label: 'Requisitions', perm: 'pr:read' },
  { to: '/purchase-orders', label: 'Purchase Orders', perm: 'po:read' },
  { to: '/inventory', label: 'Inventory', perm: 'inventory:read' },
  { to: '/scan', label: 'Scan labels', perm: 'inventory:read' },
  { to: '/quality', label: 'Quality', perm: 'quality:read' },
  { to: '/production', label: 'Production', perm: 'production:read' },
  { to: '/distribution', label: 'Distribution', perm: 'dispatch:read' },
  { to: '/traceability', label: 'Traceability', perm: 'trace:read' },
  { to: '/recalls', label: 'Recalls', perm: 'recall:read' },
  { to: '/documents', label: 'Documents & SOPs', perm: 'docs:read' },
  { to: '/reports', label: 'Reports', perm: 'report:read' },
  { to: '/suppliers', label: 'Suppliers', perm: 'supplier:read' },
  { to: '/materials', label: 'Materials & Products', perm: 'material:read' },
  { to: '/employees', label: 'Employees', perm: 'user:read' },
  { to: '/workflows', label: 'Approval workflows', perm: 'workflow:read' },
  { to: '/signatures', label: 'Signatures', perm: 'signature:read' },
  { to: '/qualifications', label: 'Qualifications' },
  { to: '/audit', label: 'Audit Trail', perm: 'audit:read' },
]

function Layout() {
  const { user, loading, logout, can } = useAuth()
  const [alerts, setAlerts] = useState(0)
  useEffect(() => {
    if (!user) return
    const load = () => api('/notifications').then((d) => setAlerts(d.count)).catch(() => {})
    load()
    const t = setInterval(load, 60000)
    return () => clearInterval(t)
  }, [user])
  if (loading) return <div className="p-8 text-slate-500">Loading…</div>
  if (!user) return <Navigate to="/login" replace />
  return (
    <div className="flex min-h-screen">
      <aside className="w-60 shrink-0 bg-teal-900 text-teal-50 flex flex-col">
        <div className="px-5 py-4 text-lg font-semibold border-b border-teal-800">PharmaERP</div>
        <nav className="flex-1 p-2 space-y-1 overflow-y-auto">
          {NAV.filter((n) => !n.perm || can(n.perm)).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end}
              className={({ isActive }) => `flex items-center justify-between rounded px-3 py-2 text-sm ${isActive ? 'bg-teal-700' : 'hover:bg-teal-800'}`}>
              {n.label}
              {n.badge && alerts > 0 && <span className="rounded-full bg-amber-400 px-2 text-xs font-semibold text-teal-950">{alerts}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="p-4 text-xs border-t border-teal-800">
          <NavLink to="/account" className="font-medium underline-offset-2 hover:underline">{user.full_name}</NavLink>
          <div className="opacity-70">{user.department?.name ?? '—'}</div>
          <button onClick={logout} className="mt-2 underline">Sign out</button>
        </div>
      </aside>
      <main className="flex-1 p-6 overflow-x-auto"><Suspense fallback={<p className="text-slate-500">Loading…</p>}><Outlet /></Suspense></main>
    </div>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="notifications" element={<Notifications />} />
        <Route path="employees" element={<Employees />} />
        <Route path="suppliers" element={<Suppliers />} />
        <Route path="materials" element={<Materials />} />
        <Route path="requisitions" element={<Requisitions />} />
        <Route path="qualifications" element={<Qualifications />} />
        <Route path="purchase-orders" element={<PurchaseOrders />} />
        <Route path="inventory" element={<Inventory />} />
        <Route path="scan" element={<Scan />} />
        <Route path="approvals" element={<Approvals />} />
        <Route path="workflows" element={<Workflows />} />
        <Route path="signatures" element={<Signatures />} />
        <Route path="recalls" element={<Recalls />} />
        <Route path="quality" element={<Quality />} />
        <Route path="production" element={<Production />} />
        <Route path="distribution" element={<Distribution />} />
        <Route path="traceability" element={<Traceability />} />
        <Route path="documents" element={<Documents />} />
        <Route path="reports" element={<Reports />} />
        <Route path="audit" element={<AuditLog />} />
        <Route path="account" element={<Account />} />
      </Route>
    </Routes>
  )
}
