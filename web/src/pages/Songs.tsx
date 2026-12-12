import { useState } from 'react'
import { Link, Navigate } from 'react-router'
import { usePolled } from '../api'
import { Header } from '../components/Header'
import { SubmitForm } from '../components/SubmitForm'
import { STATUS_LABEL, deleteUpload, displayName, fileUrl, formatDate, isPending, retryUpload, type Upload } from '../uploads'

const anyPending = (uploads: Upload[]) => uploads.some(isPending)

function SongActions({ upload, onChanged }: { upload: Upload; onChanged: () => void }) {
  if (upload.status === 'arranging') return null
  const remove = async () => { if (await deleteUpload(upload)) onChanged() }
  const deleteButton = <button type="button" className="secondary danger" onClick={remove}>Delete</button>
  if (upload.status === 'queued') return deleteButton
  const retry = async () => { if (await retryUpload(upload)) onChanged() }
  return (
    <>
      <Link to={`/songs/${upload.id}`} className="secondary">Open</Link>
      {upload.status === 'failed' ? (
        <button type="button" className="secondary" onClick={retry}>Try again</button>
      ) : (
        <>
          <a href={fileUrl(upload, 'midi')} download className="secondary">MIDI</a>
          <a href={fileUrl(upload, 'pdf')} download className="secondary">PDF</a>
        </>
      )}
      {deleteButton}
    </>
  )
}

export function Songs() {
  const [level, setLevel] = useState(2)
  const { data: uploads, error, reload } = usePolled('/jobs', anyPending)

  if (error?.status === 401) return <Navigate to="/login" replace />

  return (
    <>
      <title>My songs - ensheetify</title>
      <Header />
      <main className="songs wrap">
        <section aria-labelledby="new-title">
          <h2 id="new-title">Arrange a new song</h2>
          <SubmitForm level={level} onLevelChange={setLevel} />
        </section>

        <section aria-labelledby="songs-title">
          <h1 id="songs-title">My songs</h1>
          {error ? (
            <p className="notice notice-failed" role="alert">{error.message}</p>
          ) : !uploads ? (
            <p className="notice">Loading your songs...</p>
          ) : uploads.length === 0 ? (
            <p className="notice">No songs yet. Arrange one with the form.</p>
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">Song</th>
                  <th scope="col">Level</th>
                  <th scope="col">Uploaded</th>
                  <th scope="col">Sheet music</th>
                </tr>
              </thead>
              <tbody>
                {uploads.map((upload) => (
                  <tr key={upload.id}>
                    <th scope="row" className="song-name" title={displayName(upload)}>
                      <span>{upload.source_url ? <a href={upload.source_url} target="_blank" rel="noreferrer">{displayName(upload)}</a> : displayName(upload)}</span>
                    </th>
                    <td data-label="Level">{upload.level}</td>
                    <td data-label="Uploaded"><time dateTime={upload.created_at}>{formatDate(new Date(upload.created_at))}</time></td>
                    <td>
                      <div className="actions">
                        {upload.status !== 'ready' && (
                          <span className={upload.status === 'failed' ? 'status status-failed' : 'status'} title={upload.error ?? undefined}>
                            {STATUS_LABEL[upload.status]}
                          </span>
                        )}
                        <SongActions upload={upload} onChanged={reload} />
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </main>
    </>
  )
}
