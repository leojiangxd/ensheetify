import { useEffect, useId, useRef, type ReactNode } from 'react'

type ConfirmDialogProps = {
  message: string
  confirmLabel: string
  busy: boolean
  error: string
  onConfirm: () => void
  onClose: () => void
  /** What there is to choose before confirming. */
  children?: ReactNode
  destructive?: boolean
  canConfirm?: boolean
}

/** A modal question with Cancel first, so Enter on open never confirms a destructive action. Mount it to open it. */
export function ConfirmDialog({
  message,
  confirmLabel,
  busy,
  error,
  onConfirm,
  onClose,
  children,
  destructive = true,
  canConfirm = true,
}: ConfirmDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const messageId = useId()

  useEffect(() => {
    dialog.current?.showModal()
    // the browser focuses the first radio button, even when another one is checked
    dialog.current?.querySelector<HTMLElement>(':checked')?.focus()
  }, [])

  return (
    <dialog ref={dialog} className="sheet dialog" aria-labelledby={messageId} onClose={onClose}>
      <p id={messageId} className="dialog-message">{message}</p>
      {children}
      {error && <p className="error dialog-error" role="alert">{error}</p>}
      <div className="dialog-actions">
        <button type="button" className="secondary" onClick={() => dialog.current?.close()}>Cancel</button>
        <button type="button" className={destructive ? 'primary danger' : 'primary'} onClick={onConfirm} disabled={busy || !canConfirm}>{confirmLabel}</button>
      </div>
    </dialog>
  )
}
