import { useEffect, useRef, useState } from 'react'
import { statusChanges, type Upload } from '../uploads'

/** A polite live region that tells screen-reader users when a song's status changes while they wait. */
export function StatusAnnouncer({ uploads }: { uploads: Upload[] }) {
  const previous = useRef(uploads)
  const [message, setMessage] = useState('')

  // Compares statuses rather than array identity, so callers may pass a fresh array on every render.
  useEffect(() => {
    const changes = statusChanges(previous.current, uploads)
    previous.current = uploads
    if (changes) setMessage(changes)
  }, [uploads])

  return <p role="status" className="visually-hidden">{message}</p>
}
