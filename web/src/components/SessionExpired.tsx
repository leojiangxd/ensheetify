import { useEffect } from 'react'
import { Navigate } from 'react-router'
import { useSession } from '../session'

/** Sends the player to log in again. The user is forgotten first, or the log in page would send them straight back. */
export function SessionExpired() {
  const { setUser } = useSession()
  useEffect(() => setUser(null), [setUser])
  return <Navigate to="/login" replace />
}
