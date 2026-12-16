import { useState } from 'react'

/** A button for something not built yet. Pressing it says so in the page; the note stays mounted as a live region. */
export function ComingSoon({ label, message, className }: { label: string; message: string; className: string }) {
  const [shown, setShown] = useState(false)
  return (
    <>
      <button type="button" className={className} onClick={() => setShown(true)}>{label}</button>
      <p className="stub-note" role="status">{shown ? message : ''}</p>
    </>
  )
}
