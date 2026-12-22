import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { request, usePolled } from '../api'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { DownloadIcon } from '../components/DownloadIcon'
import { GrandStaff } from '../components/GrandStaff'
import { Header } from '../components/Header'
import { LevelPicker } from '../components/LevelPicker'
import { NewTabLink } from '../components/NewTabLink'
import { SessionExpired } from '../components/SessionExpired'
import { StatusAnnouncer } from '../components/StatusAnnouncer'
import { StatusBadge } from '../components/StatusBadge'
import { LEVELS } from '../content'
import { ScorePlayer } from '../player/ScorePlayer'
import {
  MAX_TITLE_LENGTH,
  STATUS,
  changeLevel,
  deleteUpload,
  displayName,
  fileUrl,
  formatDate,
  isPending,
  retryUpload,
  type Upload,
} from '../uploads'
import './Song.css'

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
    <div className="notice failed-panel">
      <p>{upload.error ?? 'Arranging this song failed.'}</p>
      <button type="button" className="primary" onClick={retry} disabled={busy}>Try again</button>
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
      <div className="downloads" role="group" aria-label="Download">
        <a href={fileUrl(upload, 'pdf')} download className="secondary compact"><DownloadIcon />PDF</a>
        <a href={fileUrl(upload, 'midi')} download className="secondary compact"><DownloadIcon />MIDI</a>
        <a href={fileUrl(upload, 'musicxml')} download className="secondary compact"><DownloadIcon />MusicXML</a>
      </div>
      <ScorePlayer
        key={upload.level}
        songName={displayName(upload)}
        midiUrl={fileUrl(upload, 'midi')}
        musicxmlUrl={fileUrl(upload, 'musicxml')}
        pdfUrl={fileUrl(upload, 'pdf')}
      />
    </>
  )
}

/**
 * The title, and under it the song's details with Rename, Change level and Delete at the end of their line. Renaming swaps the heading for a field set in the same type and box,
 * and Save and Cancel take the buttons' place, so nothing on the page moves unless the title was cut short.
 */
function SongHead({ upload, onChanged }: { upload: Upload; onChanged: () => void }) {
  // The name being typed while renaming; null when not renaming.
  const [draft, setDraft] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirmingDelete, setConfirmingDelete] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const [deleting, setDeleting] = useState(false)
  // The level picked in the dialog; null while it is closed.
  const [newLevel, setNewLevel] = useState<number | null>(null)
  const [levelError, setLevelError] = useState('')
  const [changingLevel, setChangingLevel] = useState(false)
  const levelButton = useRef<HTMLButtonElement>(null)
  const returnFocusToLevel = useRef(false)
  const renameButton = useRef<HTMLButtonElement>(null)
  const returnFocusToRename = useRef(false)
  const navigate = useNavigate()

  useEffect(() => {
    if (draft !== null || !returnFocusToRename.current) return
    returnFocusToRename.current = false
    renameButton.current?.focus()
  }, [draft])

  useEffect(() => {
    if (newLevel !== null || !returnFocusToLevel.current) return
    returnFocusToLevel.current = false
    levelButton.current?.focus()
  }, [newLevel])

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
      onChanged()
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

  async function confirmLevel(level: number) {
    setChangingLevel(true)
    setLevelError('')
    try {
      await changeLevel(upload, level)
      returnFocusToLevel.current = true
      setNewLevel(null)
      onChanged()
    } catch (failure) {
      setLevelError((failure as Error).message)
    } finally {
      setChangingLevel(false)
    }
  }

  const meta = (
    <dl className="song-meta">
      <div><dt>Level</dt><dd>{upload.level} {LEVELS[upload.level - 1].name}</dd></div>
      <div><dt>Uploaded</dt><dd><time dateTime={upload.created_at}>{formatDate(new Date(upload.created_at))}</time></dd></div>
      {upload.status !== 'ready' && <div><dt>Status</dt><dd><StatusBadge status={upload.status} /></dd></div>}
      {upload.source_url && <div><dt>Source</dt><dd><NewTabLink href={upload.source_url}>YouTube</NewTabLink></dd></div>}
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
        {meta}
        <div className="song-actions">
          <button type="submit" className="quiet compact song-action-lead" disabled={busy}>{busy ? 'Saving...' : 'Save'}</button>
          <button type="button" className="quiet compact" onClick={stopRenaming}>Cancel</button>
        </div>
        {error && <p className="error song-head-error" id="song-title-error" role="alert">{error}</p>}
      </form>
    )
  }
  return (
    <div className="song-head">
      <h1 className="song-title" title={displayName(upload)}><span className="song-title-text">{displayName(upload)}</span></h1>
      {meta}
      <div className="song-actions">
        <button ref={renameButton} type="button" className="quiet compact" onClick={() => setDraft(displayName(upload))}>
          Rename
        </button>
        {upload.status !== 'arranging' && (
          <button ref={levelButton} type="button" className="quiet compact" onClick={() => { setLevelError(''); setNewLevel(upload.level) }}>
            Change level
          </button>
        )}
        {STATUS[upload.status].canDelete && (
          <button type="button" className="quiet compact danger" onClick={() => { setDeleteError(''); setConfirmingDelete(true) }}>
            Delete
          </button>
        )}
      </div>
      {newLevel !== null && (
        <ConfirmDialog
          message={`Arrange "${displayName(upload)}" at another level?`}
          confirmLabel={newLevel === upload.level ? 'Pick another level' : `Arrange at level ${newLevel}`}
          busy={changingLevel}
          error={levelError}
          onConfirm={() => confirmLevel(newLevel)}
          onClose={() => setNewLevel(null)}
          destructive={false}
          canConfirm={newLevel !== upload.level}
        >
          <LevelPicker level={newLevel} onLevelChange={setNewLevel} />
          {upload.status === 'ready' && <p className="hint">The new PDF, MIDI and MusicXML replace the ones you have now.</p>}
        </ConfirmDialog>
      )}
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

  if (error?.status === 401) return <SessionExpired />

  const title = notFound ? 'Song not found' : upload ? `${STATUS[upload.status].label} - ${displayName(upload)}` : 'Song'
  return (
    <>
      <title>{`${title} - Ensheetify`}</title>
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
            <SongHead upload={upload} onChanged={reload} />
            <SongBody upload={upload} onRetried={reload} />
          </>
        )}
      </main>
    </>
  )
}
