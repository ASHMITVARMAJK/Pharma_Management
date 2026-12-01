import { createContext, useContext, useEffect, useState } from 'react'
import { api, getToken, setToken } from './api'

const Ctx = createContext(null)
export const useAuth = () => useContext(Ctx)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(!!getToken())

  useEffect(() => {
    if (!getToken()) return
    api('/auth/me').then(setUser).catch(() => setToken(null)).finally(() => setLoading(false))
  }, [])

  const login = async (email, password) => {
    const { access_token } = await api('/auth/login', { method: 'POST', form: { username: email, password } })
    setToken(access_token)
    setUser(await api('/auth/me'))
  }
  const logout = () => { setToken(null); setUser(null) }
  const can = (perm) => !!user && (user.is_superuser || user.permissions.includes(perm))

  return <Ctx.Provider value={{ user, loading, login, logout, can }}>{children}</Ctx.Provider>
}
