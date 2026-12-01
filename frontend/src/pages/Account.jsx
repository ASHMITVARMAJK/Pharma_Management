import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { Page, Table } from '../components'

export default function Account() {
  const { user, can } = useAuth()
  const [f, setF] = useState({ current_password: '', new_password: '', confirm: '' })
  const [msg, setMsg] = useState({ ok: '', err: '' })
  const [settings, setSettings] = useState(null)
  const [days, setDays] = useState('')
  const [training, setTraining] = useState([])
  const [prefs, setPrefs] = useState(null)
  const [mail, setMail] = useState(null) // admin: e-mail status
  const [preview, setPreview] = useState(null)
  const [mailMsg, setMailMsg] = useState({ ok: '', err: '' })
  const loadMail = () => api('/email/status').then(setMail).catch(() => {})
  useEffect(() => {
    api('/settings').then((s) => { setSettings(s); setDays(String(s.near_expiry_days)) })
    api('/documents/training/me').then(setTraining).catch(() => {})
    api('/auth/preferences').then(setPrefs).catch(() => {})
  }, [])
  useEffect(() => { if (can('setting:write')) loadMail() }, [])
  const toggleAlerts = async () => {
    try { setPrefs(await api('/auth/preferences', { method: 'PATCH', body: { email_alerts: !prefs.email_alerts } })) } catch (x) { setMsg({ ok: '', err: x.message }) }
  }
  const mailAct = async (fn, okText) => {
    setMailMsg({ ok: '', err: '' })
    try { const r = await fn(); setMailMsg({ ok: okText(r), err: '' }); loadMail() } catch (x) { setMailMsg({ ok: '', err: x.message }); loadMail() }
  }
  const sendNow = async () => {
    const n = preview ? preview.length : (await api('/email/preview')).length
    if (!window.confirm(`Send the alert digest now to ${n} people?`)) return
    mailAct(() => api('/email/send-digest', { method: 'POST' }), (r) => `Digest sent: ${r.sent} sent, ${r.failed} failed (${r.recipients} recipients).`)
  }

  const change = async (e) => {
    e.preventDefault(); setMsg({ ok: '', err: '' })
    if (f.new_password !== f.confirm) return setMsg({ ok: '', err: 'New passwords do not match' })
    try {
      await api('/auth/change-password', { method: 'POST', body: { current_password: f.current_password, new_password: f.new_password } })
      setF({ current_password: '', new_password: '', confirm: '' }); setMsg({ ok: 'Password changed.', err: '' })
    } catch (x) { setMsg({ ok: '', err: x.message }) }
  }
  const togglePolicy = async (key) => {
    setMsg({ ok: '', err: '' })
    const value = settings[key] ? 0 : 1
    try { await api(`/settings/${key}`, { method: 'PUT', body: { value } }); setSettings({ ...settings, [key]: value }) } catch (x) { setMsg({ ok: '', err: x.message }) }
  }
  const toggleScanPolicy = async () => {
    setMsg({ ok: '', err: '' })
    const value = settings.require_scan_on_dispatch ? 0 : 1
    try { await api('/settings/require_scan_on_dispatch', { method: 'PUT', body: { value } }); setSettings({ ...settings, require_scan_on_dispatch: value }) } catch (x) { setMsg({ ok: '', err: x.message }) }
  }
  const saveDays = async () => {
    setMsg({ ok: '', err: '' })
    try { await api('/settings/near_expiry_days', { method: 'PUT', body: { value: Number(days) } }); setMsg({ ok: 'Setting saved.', err: '' }) } catch (x) { setMsg({ ok: '', err: x.message }) }
  }
  return (
    <Page title="My account">
      <div className="rounded-lg border bg-white p-4 text-sm">
        <b>{user.full_name}</b> · {user.email} · {user.department?.name ?? 'no department'} · {user.roles.map((r) => r.name).join(', ') || (user.is_superuser ? 'Super administrator' : 'no role')}
      </div>
      {(msg.ok || msg.err) && <p className={`text-sm ${msg.err ? 'text-red-600' : 'text-green-700'}`}>{msg.err || msg.ok}</p>}
      <form onSubmit={change} className="rounded-lg border bg-white p-4 grid gap-3 max-w-md">
        <h2 className="font-semibold">Change password</h2>
        <input className="input" type="password" required autoComplete="current-password" placeholder="Current password" value={f.current_password} onChange={(e) => setF({ ...f, current_password: e.target.value })} />
        <input className="input" type="password" required autoComplete="new-password" placeholder="New password (8+ chars, a letter and a digit)" value={f.new_password} onChange={(e) => setF({ ...f, new_password: e.target.value })} />
        <input className="input" type="password" required autoComplete="new-password" placeholder="Repeat new password" value={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.value })} />
        <button className="btn w-fit">Change password</button>
      </form>
      {can('setting:write') && settings && (
        <div className="rounded-lg border bg-white p-4 max-w-md space-y-2">
          <h2 className="font-semibold">Alert rules</h2>
          <label className="text-sm block">Flag batches as “near expiry” within (days)
            <input className="input mt-1 w-32" type="number" min="1" max="730" value={days} onChange={(e) => setDays(e.target.value)} /></label>
          <button className="btn" onClick={saveDays}>Save</button>
        </div>)}
      {can('setting:write') && settings && (
        <div className="rounded-lg border bg-white p-4 max-w-md space-y-1">
          <h2 className="font-semibold">Dispatch policy</h2>
          <label className="flex items-start gap-2 text-sm">
            <input className="mt-1" type="checkbox" checked={!!settings.require_scan_on_dispatch} onChange={toggleScanPolicy} />
            Require every picked batch to be scanned (Distribution → Scan to verify) before an order can be shipped
          </label>
        </div>)}
      {can('setting:write') && settings && (
        <div className="rounded-lg border bg-white p-4 max-w-md space-y-2">
          <h2 className="font-semibold">Electronic signatures</h2>
          <p className="text-xs text-slate-500">When on, the person must re-enter their password to complete the action; the signature records their name, the time and its meaning,
            and is tied to the record. Approval steps can also require a signature (Approval workflows).</p>
          {[['esign_inspections', 'QC release / rejection of a batch'], ['esign_documents', 'Approval / rejection of an SOP or document version'],
            ['esign_training', 'SOP “read and understood” acknowledgement'], ['esign_recalls', 'Closing a product recall']].map(([k, label]) => (
            <label key={k} className="flex items-start gap-2 text-sm"><input className="mt-1" type="checkbox" checked={!!settings[k]} onChange={() => togglePolicy(k)} /> Require a signature for: {label}</label>))}
        </div>)}
      {prefs && (
        <div className="rounded-lg border bg-white p-4 max-w-md space-y-1">
          <h2 className="font-semibold">E-mail alerts</h2>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={prefs.email_alerts} onChange={toggleAlerts} />
            Send me a daily e-mail when something needs my attention (warnings, expiry, approvals)
          </label>
          {!prefs.email_configured && <p className="text-xs text-slate-500">E-mail sending is not switched on for this system yet, so nothing is sent regardless of this setting.</p>}
        </div>)}
      {can('setting:write') && mail && (
        <div className="rounded-lg border bg-white p-4 space-y-3">
          <h2 className="font-semibold">E-mail alerts – administration</h2>
          <p className="text-sm">
            Status: {mail.configured ? <b className="text-green-700">ON</b> : <b className="text-slate-600">OFF</b>}
            {mail.configured ? <> · server {mail.smtp_host} · from {mail.from} · daily at {String(mail.digest_hour).padStart(2, '0')}:00 · last digest {mail.last_digest_date ?? 'never'}</>
              : <> – set <code>EMAIL_ENABLED=true</code>, <code>SMTP_HOST</code> and <code>SMTP_FROM</code> (plus user/password) in the server settings and restart.</>}
          </p>
          <div className="flex flex-wrap gap-2">
            <button className="btn-ghost" onClick={() => mailAct(async () => { const p = await api('/email/preview'); setPreview(p); return p }, (p) => `${p.length} people would receive a digest right now (nothing sent).`)}>Preview recipients</button>
            <button className="btn-ghost" disabled={!mail.configured} onClick={() => mailAct(() => api('/email/test', { method: 'POST' }), (r) => `Test message sent to ${r.sent_to}.`)}>Send test to me</button>
            <button className="btn" disabled={!mail.configured} onClick={sendNow}>Send digest now</button>
          </div>
          {(mailMsg.ok || mailMsg.err) && <p className={`text-sm ${mailMsg.err ? 'text-red-600' : 'text-green-700'}`}>{mailMsg.err || mailMsg.ok}</p>}
          {preview && preview.length > 0 && (
            <ul className="text-sm space-y-1">{preview.map((p) => <li key={p.user_id}><b>{p.name}</b> ({p.email}) – {p.items.length} item(s): {p.items.map((i) => i.category).join(', ')}</li>)}</ul>)}
          <Table rows={mail.recent.map((r, i) => ({ ...r, id: i }))} empty="No e-mails sent yet" columns={[
            { label: 'When', render: (r) => new Date(r.at).toLocaleString() }, { label: 'To', key: 'to' }, { label: 'Type', key: 'kind' },
            { label: 'Items', key: 'items' }, { label: 'Result', render: (r) => (r.status === 'sent' ? <span className="text-green-700">sent</span> : <span className="text-red-600" title={r.error}>failed</span>) }]} />
        </div>)}
      <section className="space-y-2">
        <h2 className="font-semibold">My SOP training record</h2>
        <Table rows={training.map((t, i) => ({ ...t, id: i }))} empty="No training recorded yet" columns={[
          { label: 'Document', key: 'document' }, { label: 'Title', key: 'title' }, { label: 'Version', key: 'version_no' },
          { label: 'Date', render: (t) => new Date(t.trained_at).toLocaleDateString() }]} />
      </section>
    </Page>
  )
}
