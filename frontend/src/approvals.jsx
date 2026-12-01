import { useEffect, useState } from 'react'
import { api } from './api'

/** Approval progress for a list of records of one type: { [id]: { steps, can_act, why_not, ... } }.
 *  Reloads whenever `rows` is replaced (i.e. after every list reload). */
export function useProgress(type, rows) {
  const [map, setMap] = useState({})
  useEffect(() => {
    const ids = rows.map((r) => r.id).join(',')
    if (!ids) { setMap({}); return }
    api(`/approvals/progress?type=${type}&ids=${ids}`).then(setMap).catch(() => setMap({}))
  }, [type, rows])
  return map
}

/** Whether to offer approve/reject buttons: the server's answer once loaded, else the old permission check. */
export const canApprove = (p, fallback) => (p ? p.can_act : fallback)

/** Compact step pipeline, e.g. “✓ Manager review → ● Director sign-off (1/2)”. Shown only for multi-step / multi-approver workflows. */
export function StepLine({ p }) {
  if (!p || !p.awaiting || p.status === 'approved' || p.status === 'rejected') return null
  if (p.total_steps <= 1 && !p.steps.some((s) => s.min_approvals > 1)) return null
  const mark = { done: '✓', current: '●', waiting: '○', rejected: '✕' }
  return (
    <div className="mt-1 text-xs text-slate-600" title={p.can_act ? 'You can decide the current step' : p.why_not || ''}>
      {p.steps.map((s, i) => (
        <span key={s.seq} className={s.state === 'current' ? 'font-semibold text-amber-800' : s.state === 'done' ? 'text-green-700' : ''}>
          {i > 0 && ' → '}{mark[s.state]} {s.name}{s.min_approvals > 1 ? ` (${s.approvals.length}/${s.min_approvals})` : ''}
        </span>))}
    </div>
  )
}
