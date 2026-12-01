const KEY = 'pharma_token'
export const getToken = () => localStorage.getItem(KEY)
export const setToken = (t) => (t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY))

async function request(path, { method = 'GET', body, form, formData } = {}) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let payload
  if (formData) payload = formData // browser sets the multipart boundary
  else if (form) payload = new URLSearchParams(form)
  else if (body) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  const res = await fetch(`/api${path}`, { method, headers, body: payload })
  if (res.status === 401 && token && !path.startsWith('/auth/login')) {
    setToken(null)
    window.location.href = '/login'
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    const d = err.detail
    const msg = Array.isArray(d) ? d.map((x) => x.msg).join('; ') : typeof d === 'string' ? d : d ? JSON.stringify(d) : `Request failed (${res.status})`
    throw new Error(msg)
  }
  return res
}

export async function api(path, opts) {
  return (await request(path, opts)).json()
}

/** Download a file (needs the auth header, so a plain link will not work). */
export async function download(path, fallbackName = 'download') {
  const res = await request(path)
  const cd = res.headers.get('content-disposition') || ''
  const name = (cd.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i) || [])[1] || fallbackName
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = decodeURIComponent(name)
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10000)
}

/** Open a protected file (e.g. a label PDF) in a new tab. The tab is opened first, inside the click, so pop-up blockers allow it. */
export async function openFile(path) {
  const w = window.open('', '_blank')
  try {
    const res = await request(path)
    const url = URL.createObjectURL(await res.blob())
    if (w) w.location.href = url
    else await download(path, 'labels.pdf')
    setTimeout(() => URL.revokeObjectURL(url), 120000)
  } catch (x) {
    if (w) w.close()
    throw x
  }
}
