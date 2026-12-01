import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, openFile } from '../api'
import { Page } from '../components'
import { useAuth } from '../auth'

const BANNER = { released: 'bg-green-700', quarantine: 'bg-amber-600', rejected: 'bg-red-700', recalled: 'bg-red-900' }
const day = (v) => v ?? '—'

function Result({ r }) {
  const { can } = useAuth()
  const [err, setErr] = useState('')
  const banner = r.expired ? 'bg-red-700' : BANNER[r.status] || 'bg-slate-600'
  const word = r.expired ? 'EXPIRED' : r.status.toUpperCase()
  return (
    <div className="max-w-2xl overflow-hidden rounded-lg border bg-white" role="status">
      <div className={`${banner} flex items-center justify-between px-4 py-3 text-white`}>
        <span className="text-lg font-semibold">{word} · {r.usable ? 'OK to use' : 'do not use'}</span>
        <span className="font-mono text-sm">{r.batch_number}</span>
      </div>
      <div className="grid gap-x-8 gap-y-1 p-4 text-sm sm:grid-cols-2">
        <div>Material: <b>{r.material_code} – {r.material_name}</b></div>
        <div>On hand: <b>{r.quantity} {r.unit}</b> <span className="text-slate-500">({r.free} free)</span></div>
        <div>Expiry: <b>{day(r.expiry_date)}</b>{r.days_to_expiry != null && <span className="text-slate-500"> ({r.days_to_expiry} days)</span>}</div>
        <div>Mfg: {day(r.mfg_date)}</div>
        <div>Where: {r.warehouse ?? '—'}{r.location ? ` / ${r.location}` : ''}</div>
        <div>Supplier batch: {r.supplier_batch_no ?? '—'}</div>
        {r.parent_batch_number && <div className="sm:col-span-2">Split / reworked from: {r.parent_batch_number}</div>}
      </div>
      {r.warnings.length > 0 && (
        <ul className="mx-4 mb-3 space-y-1 text-sm">{r.warnings.map((w) => <li key={w} className="rounded bg-amber-50 px-3 py-1 text-amber-900">⚠ {w}</li>)}</ul>)}
      <div className="flex gap-4 border-t px-4 py-3 text-sm text-teal-700 underline">
        <Link to={`/traceability?q=${encodeURIComponent(r.batch_number)}`}>Trace this batch</Link>
        {can('recall:write') && r.status !== 'recalled' && <Link to={`/recalls?new=${r.id}`} className="text-red-700">Start a recall</Link>}
        <button onClick={() => openFile(`/labels/batches?ids=${r.id}`).catch((x) => setErr(x.message))}>Print label</button>
      </div>
      {err && <p className="px-4 pb-3 text-sm text-red-600">{err}</p>}
    </div>
  )
}

/** Camera scanner. Uses the browser's BarcodeDetector (QR + Code 128) when it exists, otherwise jsQR (QR only). */
function Camera({ onCode, onClose }) {
  const video = useRef(null)
  const [err, setErr] = useState('')
  useEffect(() => {
    let stop = false, stream, raf, last = 0
    ;(async () => {
      if (!navigator.mediaDevices?.getUserMedia) return setErr('The camera needs a secure address (https:// or localhost).')
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } })
        if (stop) return stream.getTracks().forEach((t) => t.stop())
        video.current.srcObject = stream
        await video.current.play()
        let native = null
        try { native = window.BarcodeDetector ? new window.BarcodeDetector({ formats: ['qr_code', 'code_128'] }) : null } catch { native = null }
        const jsQR = native ? null : (await import('jsqr')).default
        const canvas = document.createElement('canvas')
        const ctx = canvas.getContext('2d', { willReadFrequently: true })
        const tick = async (t) => {
          if (stop) return
          const v = video.current
          if (v && t - last > 120 && v.readyState >= 2) {
            last = t
            try {
              let text = null
              if (native) text = (await native.detect(v))[0]?.rawValue
              else {
                canvas.width = v.videoWidth; canvas.height = v.videoHeight
                ctx.drawImage(v, 0, 0)
                const img = ctx.getImageData(0, 0, canvas.width, canvas.height)
                text = jsQR(img.data, img.width, img.height)?.data
              }
              if (text) { stop = true; onCode(text); return }
            } catch { /* keep trying */ }
          }
          raf = requestAnimationFrame(tick)
        }
        raf = requestAnimationFrame(tick)
      } catch (x) { setErr(x.name === 'NotAllowedError' ? 'Camera permission was denied.' : x.message) }
    })()
    return () => { stop = true; cancelAnimationFrame(raf); stream?.getTracks().forEach((t) => t.stop()) }
  }, [])
  return (
    <div className="max-w-md space-y-2 rounded-lg border bg-white p-3">
      {err ? <p className="text-sm text-red-600">{err}</p> : <video ref={video} className="w-full rounded bg-black" playsInline muted />}
      <p className="text-xs text-slate-500">Hold the label’s QR code in view. (Camera scanning reads QR codes everywhere; Code 128 bars only where the browser supports it –
        a USB / handheld scanner reads both.)</p>
      <button className="btn-ghost" onClick={onClose}>Close camera</button>
    </div>
  )
}

export default function Scan() {
  const [code, setCode] = useState('')
  const [res, setRes] = useState(null)
  const [err, setErr] = useState('')
  const [history, setHistory] = useState([])
  const [camera, setCamera] = useState(false)
  const input = useRef(null)
  useEffect(() => { input.current?.focus() }, [])
  const lookup = async (raw) => {
    const c = raw.trim()
    if (!c) return
    setErr('')
    try {
      const r = await api(`/scan?code=${encodeURIComponent(c)}`)
      setRes(r)
      setHistory((h) => [{ code: r.batch_number, status: r.status, usable: r.usable, at: new Date() }, ...h.filter((x) => x.code !== r.batch_number)].slice(0, 8))
    } catch (x) { setRes(null); setErr(x.message) }
    setCode('')
    input.current?.focus()
  }
  return (
    <Page title="Scan a batch label">
      <p className="text-sm text-slate-600">Scan the QR code or barcode on a batch label to see its <b>current</b> status. With a USB or handheld scanner, click the box and scan –
        the scanner types the code and presses Enter. You can also type a batch number.</p>
      <form onSubmit={(e) => { e.preventDefault(); lookup(code) }} className="flex max-w-xl gap-2">
        <input ref={input} className="input" placeholder="Scan or type a batch number…" autoComplete="off" value={code} onChange={(e) => setCode(e.target.value)} />
        <button className="btn">Look up</button>
        <button type="button" className="btn-ghost" onClick={() => setCamera((c) => !c)}>{camera ? 'Stop camera' : 'Use camera'}</button>
      </form>
      {camera && <Camera onCode={(t) => { setCamera(false); lookup(t) }} onClose={() => setCamera(false)} />}
      {err && <p className="max-w-xl rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">{err}</p>}
      {res && <Result r={res} />}
      {history.length > 0 && (
        <div className="max-w-xl space-y-1">
          <h2 className="text-sm font-semibold text-slate-700">Recent scans (this session)</h2>
          <ul className="divide-y rounded-lg border bg-white text-sm">
            {history.map((h) => (
              <li key={h.code} className="flex items-center justify-between px-3 py-1.5">
                <button className="font-mono text-teal-700 underline" onClick={() => lookup(h.code)}>{h.code}</button>
                <span className="text-slate-500">{h.status} · {h.at.toLocaleTimeString()}</span>
              </li>))}
          </ul>
        </div>)}
    </Page>
  )
}
