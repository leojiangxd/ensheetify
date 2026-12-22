import { useId, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { Link } from 'react-router'
import { usePolled } from '../api'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { DownloadIcon } from '../components/DownloadIcon'
import { Header } from '../components/Header'
import { SessionExpired } from '../components/SessionExpired'
import { StatusAnnouncer } from '../components/StatusAnnouncer'
import { StatusBadge } from '../components/StatusBadge'
import { SubmitForm } from '../components/SubmitForm'
import { LEVELS } from '../content'
import {
  DEFAULT_LEVEL,
  STATUS,
  deleteUpload,
  displayName,
  fileUrl,
  formatDate,
  isPending,
  retryUpload,
  savedSubmissionDraft,
  type Upload,
} from '../uploads'
import './Songs.css'

const anyPending = (uploads: Upload[]) => uploads.some(isPending)

type RowActionsProps = { upload: Upload; onRetry: (upload: Upload) => void; onDelete: (upload: Upload) => void }

/** The PDF leads; everything else sits back. Each control names its song for screen readers, as rows repeat them. */
function RowActions({ upload, onRetry, onDelete }: RowActionsProps) {
  const forSong = (action: string) => `${action}, ${displayName(upload)}`
  return (
    <div className="row-actions">
      {upload.status === 'ready' && (
        <>
          <a href={fileUrl(upload, 'pdf')} download className="quiet compact lead" aria-label={forSong('PDF')}><DownloadIcon />PDF</a>
          <a href={fileUrl(upload, 'midi')} download className="quiet compact lead" aria-label={forSong('MIDI')}><DownloadIcon />MIDI</a>
        </>
      )}
      {upload.status === 'failed' && (
        <button type="button" className="quiet compact lead" onClick={() => onRetry(upload)} aria-label={forSong('Try again')}>
          Try again
        </button>
      )}
      {STATUS[upload.status].canDelete && (
        <button type="button" className="quiet compact danger" onClick={() => onDelete(upload)} aria-label={forSong('Delete')}>
          Delete
        </button>
      )}
    </div>
  )
}

export function Songs() {
  const [level, setLevel] = useState(() => savedSubmissionDraft()?.level ?? DEFAULT_LEVEL)
  const { data: uploads, error, reload } = usePolled('/jobs', anyPending)
  // null until the player chooses; then the form shows by default only when there is nothing else to see
  const [formOpen, setFormOpen] = useState<boolean | null>(() => (savedSubmissionDraft() ? true : null))
  const [actionError, setActionError] = useState('')
  const [confirming, setConfirming] = useState<Upload | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  const formId = useId()
  const toggleId = useId()

  if (error?.status === 401) return <SessionExpired />

  const showForm = formOpen ?? uploads?.length === 0

  async function retry(upload: Upload) {
    setActionError('')
    try {
      await retryUpload(upload)
      reload()
    } catch (retryError) {
      setActionError((retryError as Error).message)
    }
  }

  async function confirmDelete(upload: Upload) {
    setDeleting(true)
    setDeleteError('')
    try {
      await deleteUpload(upload)
      // close the modal first: while it is open the rest of the page is inert and can't take focus
      flushSync(() => setConfirming(null))
      // the row and its Delete button are gone, so focus moves to the list's heading
      heading.current?.focus()
      reload()
    } catch (failure) {
      setDeleteError((failure as Error).message)
    } finally {
      setDeleting(false)
    }
  }

  return (
    <>
      <title>My songs - Ensheetify</title>
      <Header />
      <main className="songs wrap">
        <div className="songs-head">
          <h1 ref={heading} tabIndex={-1}>My songs</h1>
          <button
            id={toggleId}
            type="button"
            className={showForm ? 'secondary' : 'primary'}
            aria-expanded={showForm}
            aria-controls={formId}
            onClick={() => setFormOpen(!showForm)}
          >
            Arrange a new song
            <svg className="icon chevron" viewBox="0 0 16 16" aria-hidden="true">
              <path d="M4 6l4 4 4-4" />
            </svg>
          </button>
        </div>
        <StatusAnnouncer uploads={uploads ?? []} />

        <section id={formId} className={showForm ? 'new-song is-open' : 'new-song'} aria-labelledby={toggleId}>
          <div>
            <SubmitForm level={level} onLevelChange={setLevel} />
          </div>
        </section>

        {actionError && <p className="notice danger" role="alert">{actionError}</p>}
        {error ? (
          <p className="notice danger" role="alert">{error.message}</p>
        ) : !uploads ? (
          <p className="notice">Loading your songs...</p>
        ) : uploads.length === 0 ? (
          // with no songs the form opens by itself, and needs no pointing to until it is closed
          !showForm && <p className="notice">No songs yet. Arrange one with the form.</p>
        ) : (
          <ul className="song-list">
            {uploads.map((upload) => (
              <li key={upload.id} className="song-item sheet">
                <div className="song-about">
                  <h2 className="song-name">
                    <Link to={`/songs/${upload.id}`} title={displayName(upload)}>{displayName(upload)}</Link>
                  </h2>
                  <p className="song-facts">
                    <span>Level {upload.level} {LEVELS[upload.level - 1].name}</span>
                    <time dateTime={upload.created_at}>{formatDate(new Date(upload.created_at))}</time>
                    {upload.status !== 'ready' && <StatusBadge status={upload.status} />}
                  </p>
                  {upload.status === 'failed' && upload.error && <p className="error">{upload.error}</p>}
                </div>
                <RowActions
                  upload={upload}
                  onRetry={retry}
                  onDelete={(target) => { setDeleteError(''); setConfirming(target) }}
                />
              </li>
            ))}
          </ul>
        )}

        {confirming && (
          <ConfirmDialog
            message={`Delete "${displayName(confirming)}"? Its sheet music and files are removed for good.`}
            confirmLabel="Delete"
            busy={deleting}
            error={deleteError}
            onConfirm={() => confirmDelete(confirming)}
            onClose={() => setConfirming(null)}
          />
        )}
      </main>
    </>
  )
}
