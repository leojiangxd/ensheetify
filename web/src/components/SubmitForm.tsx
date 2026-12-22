import { useEffect, useId, useRef, useState, type CSSProperties, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { ApiError, postWithProgress, request } from '../api'
import type { AuthState } from '../auth'
import { LEVELS } from '../content'
import { useSession } from '../session'
import { MAX_TITLE_LENGTH, fileProblem, saveSubmissionDraft, savedSubmissionDraft, type Upload } from '../uploads'
import { GrandStaff } from './GrandStaff'
import './SubmitForm.css'

/** Same rule as is_youtube_url in api/app.py. */
function isYouTubeUrl(value: string) {
  try {
    const host = new URL(value).hostname.replace(/^(www|m|music)\./, '')
    return host === 'youtube.com' || host === 'youtu.be'
  } catch {
    return false
  }
}

/** The file's length in seconds, or null when this browser can't decode it. */
function audioDuration(file: File) {
  return new Promise<number | null>((resolve) => {
    const audio = new Audio()
    const objectUrl = URL.createObjectURL(file)
    const finish = (seconds: number | null) => {
      URL.revokeObjectURL(objectUrl)
      resolve(seconds)
    }
    audio.preload = 'metadata'
    audio.onloadedmetadata = () => finish(Number.isFinite(audio.duration) ? audio.duration : null)
    audio.onerror = () => finish(null)
    audio.src = objectUrl
  })
}

// The size check needs no decoding, so an oversized file is refused without reading it.
const checkFile = async (file: File) => fileProblem(file.size, null) ?? fileProblem(file.size, await audioDuration(file))

export function SubmitForm({ level, onLevelChange }: { level: number; onLevelChange: (level: number) => void }) {
  // A guest's choices come back here after they sign up (see sendToAuth).
  const [file, setFile] = useState<File | null>(() => savedSubmissionDraft()?.file ?? null)
  const [url, setUrl] = useState(() => savedSubmissionDraft()?.url ?? '')
  const [title, setTitle] = useState(() => savedSubmissionDraft()?.title ?? '')
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)
  const [busy, setBusy] = useState(false)
  /** Fraction of the file sent so far, while uploading one. */
  const [progress, setProgress] = useState<number | null>(null)
  const fileCheck = useRef<Promise<string | null> | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const submitButton = useRef<HTMLButtonElement>(null)
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const { user } = useSession()
  const idPrefix = useId()
  const levelInfo = LEVELS[level - 1]

  useEffect(() => {
    if (!savedSubmissionDraft()) return
    saveSubmissionDraft(null)
    submitButton.current?.focus()
  }, [])

  function pickFile(picked: File | undefined) {
    if (!picked) return
    setFile(picked)
    setUrl('')
    setError('')
    const check = checkFile(picked)
    fileCheck.current = check
    check.then((problem) => {
      if (problem && fileCheck.current === check) setError(problem)
    })
  }

  function clearFile() {
    setFile(null)
    fileCheck.current = null
    if (fileInput.current) fileInput.current.value = ''
  }

  function sendToAuth(path: '/login' | '/register') {
    saveSubmissionDraft({ file, url, title, level })
    navigate(path, { state: { returnTo: pathname } satisfies AuthState })
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    const youTubeUrl = url.trim()
    if (!file && !youTubeUrl) return setError('Choose an audio file or paste a YouTube link first.')
    if (!file && !isYouTubeUrl(youTubeUrl)) return setError('That is not a YouTube link. Paste one like https://www.youtube.com/watch?v=...')
    setError('')
    setBusy(true)
    try {
      const problem = file ? await (fileCheck.current ??= checkFile(file)) : null
      if (problem) return setError(problem)
      // check the session first, so a guest doesn't upload a whole file only to be turned away
      if (user === null) return sendToAuth('/register')
      if (file) await request('/auth/me')
      const form = new FormData()
      form.set('level', String(level))
      if (title.trim()) form.set('title', title.trim())
      if (file) form.set('file', file)
      else form.set('url', youTubeUrl)
      const job = await postWithProgress<Upload>('/jobs', form, setProgress)
      navigate(`/songs/${job.id}`)
    } catch (failure) {
      // a known player whose session ran out logs back in; anyone else is most likely new
      if (failure instanceof ApiError && failure.status === 401) return sendToAuth(user ? '/login' : '/register')
      setError((failure as Error).message)
    } finally {
      setBusy(false)
      setProgress(null)
    }
  }

  const uploadLabel = progress === null ? 'Uploading...' : `Uploading ${Math.round(progress * 100)}%`
  return (
    <form className="submit sheet" onSubmit={submit} noValidate>
      <div className="submit-grid">
        <div className="submit-source">
          <div
            className={`drop${dragging ? ' is-dragging' : ''}${file ? ' has-file' : ''}`}
            onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => { event.preventDefault(); setDragging(false); pickFile(event.dataTransfer.files[0]) }}
          >
            <input ref={fileInput} id={`${idPrefix}-file`} type="file" accept="audio/*" className="visually-hidden" onChange={(event) => pickFile(event.target.files?.[0])} />
            {file ? (
              <p className="drop-file">
                <span className="drop-name">{file.name}</span>
                <button type="button" className="link-button" onClick={clearFile}>Remove</button>
              </p>
            ) : (
              <label htmlFor={`${idPrefix}-file`} className="drop-target">
                <span>Drop an audio file here, or <span className="link-text">browse your files</span></span>
              </label>
            )}
          </div>

          <div className="field">
            <label className="field-label" htmlFor={`${idPrefix}-url`}>Or paste a YouTube link</label>
            <input
              id={`${idPrefix}-url`}
              className="text-input"
              type="url"
              inputMode="url"
              placeholder="https://www.youtube.com/watch?v=..."
              value={url}
              onChange={(event) => { setUrl(event.target.value); if (event.target.value) clearFile(); setError('') }}
              aria-describedby={error ? `${idPrefix}-error` : undefined}
              aria-invalid={!!error}
            />
          </div>

          <div className="field">
            <label className="field-label" htmlFor={`${idPrefix}-title`}>Name <span className="optional">(optional)</span></label>
            <input
              id={`${idPrefix}-title`}
              className="text-input"
              type="text"
              maxLength={MAX_TITLE_LENGTH}
              placeholder={file ? file.name.replace(/\.[^.]+$/, '') : 'Uses the file name or video title'}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
        </div>

        <fieldset className="levels">
          <legend className="field-label">Difficulty</legend>
          <div className="segmented level-picker">
            {LEVELS.map((option) => (
              <label key={option.number} className="segment">
                <input
                  type="radio"
                  className="visually-hidden"
                  name={`${idPrefix}-level`}
                  value={option.number}
                  checked={level === option.number}
                  onChange={() => onLevelChange(option.number)}
                />
                <span aria-label={`Level ${option.number}, ${option.name}`}>{option.number}</span>
              </label>
            ))}
          </div>
          <p className="level-summary" aria-live="polite">
            <strong>{levelInfo.name}.</strong> Shortest notes: {levelInfo.shortestNotes.toLowerCase()}, {levelInfo.triplets ? 'with' : 'without'} triplets.
          </p>
          <GrandStaff level={level} />
        </fieldset>

        {error && <p className="error submit-error" id={`${idPrefix}-error`} role="alert">{error}</p>}
        <button
          ref={submitButton}
          type="submit"
          className="primary submit-button"
          disabled={busy}
          style={progress === null ? undefined : ({ '--progress': progress } as CSSProperties)}
        >
          {busy ? uploadLabel : 'Arrange this song'}
        </button>
      </div>
    </form>
  )
}
