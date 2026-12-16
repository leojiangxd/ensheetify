import { useEffect, useId, useRef } from 'react'

type ConfirmDialogProps = {
  message: string
  confirmLabel: string
  busy: boolean
  error: string
  onConfirm: () => void
  onClose: () => void
}

/** A modal question with Cancel first, so Enter on open never confirms a destructive action. Mount it to open it. */
export function ConfirmDialog({ message, confirmLabel, busy, error, onConfirm, onClose }: ConfirmDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const messageId = useId()

  useEffect(() => {
    dialog.current?.showModal()
  }, [])

  return (
    <dialog ref={dialog} className="dialog" aria-labelledby={messageId} onClose={onClose}>
      <p id={messageId} className="dialog-message">{message}</p>
      {error && <p className="error dialog-error" role="alert">{error}</p>}
      <div className="dialog-actions">
        <button type="button" className="secondary" onClick={() => dialog.current?.close()}>Cancel</button>
        <button type="button" className="primary danger" onClick={onConfirm} disabled={busy}>{confirmLabel}</button>
      </div>
    </dialog>
  )
}
