import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { Link, Navigate, useNavigate, useParams } from 'react-router'
import { request, usePolled } from '../api'
import { ComingSoon } from '../components/ComingSoon'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { GrandStaff } from '../components/GrandStaff'
import { Header } from '../components/Header'
import { StatusAnnouncer } from '../components/StatusAnnouncer'
import { StatusBadge } from '../components/StatusBadge'
import { LEVELS } from '../content'
import {
  MAX_TITLE_LENGTH,
  STATUS,
  deleteUpload,
  displayName,
  fileUrl,
  formatDate,
  isPending,
  retryUpload,
  type Upload,
} from '../uploads'
import './Song.css'

// Chrome and Firefox read these from the URL: fit the page to the frame's width and hide the page thumbnails.
const PDF_VIEW = '#view=FitH&navpanes=0'

function FailedPanel({ upload, onRetried }: { upload: Upload; onRetried: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function retry() {
    setBusy(true)
    setError('')
    try {
      await retryUpload(upload)
      onRetried()
    } catch (retryError) {
      setError((retryError as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="notice danger failed-panel">
      <p>Arranging this song failed. {upload.error}</p>
      <button type="button" className="secondary" onClick={retry} disabled={busy}>Try again</button>
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  )
}

/** What sits under the title: the waiting panel, the failure and its retry, or the downloads and the score. */
function SongBody({ upload, onRetried }: { upload: Upload; onRetried: () => void }) {
  const status = STATUS[upload.status]
  if (status.pending) {
    return (
      <div className="sheet waiting-panel">
        <GrandStaff level={upload.level} waiting />
        <p>{status.waitingMessage}</p>
      </div>
    )
  }
  if (upload.status === 'failed') return <FailedPanel upload={upload} onRetried={onRetried} />
  return (
    <>
      <div className="player">
        <div className="downloads" role="group" aria-label="Download">
          <a href={fileUrl(upload, 'pdf')} download className="primary">PDF</a>
          <a href={fileUrl(upload, 'midi')} download className="secondary">MIDI</a>
          <a href={fileUrl(upload, 'musicxml')} download className="secondary">MusicXML</a>
        </div>
        <ComingSoon
          label="Play"
          className="secondary play"
          message="Coming soon: this will play the arrangement and scroll the score along with it."
        />
      </div>
      <div className="score-frame">
        <object className="score-pdf" data={fileUrl(upload, 'pdf') + PDF_VIEW} type="application/pdf" aria-label="Sheet music">
          <p className="notice">
            Your browser can't show the PDF here. <a href={fileUrl(upload, 'pdf')} download>Download the sheet music</a> instead.
          </p>
        </object>
      </div>
    </>
  )
}

/**
 * The title with Rename and Delete beside it. Renaming swaps the heading for a field set in the same type and box,
 * and Save and Cancel take the buttons' place, so nothing on the page moves.
 */
function SongHead({ upload, onRenamed }: { upload: Upload; onRenamed: () => void }) {
  // The name being typed while renaming; null when not renaming.
  const [draft, setDraft] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirmingDelete, setConfirmingDelete] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const [deleting, setDeleting] = useState(false)
  const renameButton = useRef<HTMLButtonElement>(null)
  const returnFocusToRename = useRef(false)
  const navigate = useNavigate()

  useEffect(() => {
    if (draft !== null || !returnFocusToRename.current) return
    returnFocusToRename.current = false
    renameButton.current?.focus()
  }, [draft])

  function stopRenaming() {
    returnFocusToRename.current = true
    setDraft(null)
    setError('')
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (!draft?.trim()) return setError('Enter a name for this song.')
    setBusy(true)
    try {
      await request(`/jobs/${upload.id}`, { method: 'PATCH', json: { title: draft } })
      stopRenaming()
      onRenamed()
    } catch (saveError) {
      setError((saveError as Error).message)
    } finally {
      setBusy(false)
    }
  }

  function handleKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Escape') stopRenaming()
    // a song name is one line; Enter saves, as it would in a text input
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      event.currentTarget.form?.requestSubmit()
    }
  }

  async function confirmDelete() {
    setDeleting(true)
    setDeleteError('')
    try {
      await deleteUpload(upload)
      navigate('/songs')
    } catch (failure) {
      setDeleteError((failure as Error).message)
      setDeleting(false)
    }
  }

  const meta = (
    <dl className="song-meta">
      <div><dt>Level</dt><dd>{upload.level} {LEVELS[upload.level - 1].name}</dd></div>
      <div><dt>Uploaded</dt><dd><time dateTime={upload.created_at}>{formatDate(new Date(upload.created_at))}</time></dd></div>
      <div><dt>Status</dt><dd><StatusBadge status={upload.status} /></dd></div>
    </dl>
  )

  if (draft !== null) {
    return (
      <form className="song-head" onSubmit={save} noValidate>
        <label className="visually-hidden" htmlFor="song-title">Song name</label>
        <textarea
          id="song-title"
          className="song-title rename-field"
          rows={1}
          maxLength={MAX_TITLE_LENGTH}
          value={draft}
          onChange={(event) => { setDraft(event.target.value); setError('') }}
          onKeyDown={handleKey}
          aria-invalid={!!error}
          aria-describedby={error ? 'song-title-error' : undefined}
          autoFocus
        />
        <div className="song-actions">
          <button type="submit" className="secondary compact" disabled={busy}>{busy ? 'Saving...' : 'Save'}</button>
          <button type="button" className="quiet compact" onClick={stopRenaming}>Cancel</button>
        </div>
        {meta}
        {error && <p className="error song-head-error" id="song-title-error" role="alert">{error}</p>}
      </form>
    )
  }
  return (
    <div className="song-head">
      <h1 className="song-title">{displayName(upload)}</h1>
      <div className="song-actions">
        <button ref={renameButton} type="button" className="secondary compact" onClick={() => setDraft(displayName(upload))}>
          Rename
        </button>
        {STATUS[upload.status].canDelete && (
          <button type="button" className="quiet compact danger" onClick={() => { setDeleteError(''); setConfirmingDelete(true) }}>
            Delete
          </button>
        )}
      </div>
      {meta}
      {confirmingDelete && (
        <ConfirmDialog
          message={`Delete "${displayName(upload)}"? Its sheet music and files are removed for good.`}
          confirmLabel="Delete"
          busy={deleting}
          error={deleteError}
          onConfirm={confirmDelete}
          onClose={() => setConfirmingDelete(false)}
        />
      )}
    </div>
  )
}

export function Song() {
  const { id } = useParams()
  const { data: upload, error, reload } = usePolled(`/jobs/${id}`, isPending)
  const notFound = error?.status === 404

  if (error?.status === 401) return <Navigate to="/login" replace />

  const title = notFound ? 'Song not found' : upload ? `${STATUS[upload.status].label} - ${displayName(upload)}` : 'Song'
  return (
    <>
      <title>{`${title} - ensheetify`}</title>
      <Header />
      <main className="song wrap">
        {!notFound && <Link to="/songs" className="back">Back to My songs</Link>}
        <StatusAnnouncer uploads={upload ? [upload] : []} />
        {notFound ? (
          <>
            <h1>Song not found</h1>
            <div className="notice not-found">
              <p>This song doesn't exist or was removed. Pick one from My songs.</p>
              <Link to="/songs" className="secondary">Back to My songs</Link>
            </div>
          </>
        ) : error ? (
          <p className="notice danger" role="alert">{error.message}</p>
        ) : !upload ? (
          <p className="notice">Loading...</p>
        ) : (
          <>
            <SongHead upload={upload} onRenamed={reload} />
            <SongBody upload={upload} onRetried={reload} />
          </>
        )}
      </main>
    </>
  )
}
