import { request } from './api'

/** A job as returned by the API (api/db.py JOB_FIELDS). */
export type Upload = {
  id: string
  title: string
  source_kind: 'file' | 'youtube'
  source_url: string | null
  level: number
  status: 'queued' | 'arranging' | 'ready' | 'failed'
  error: string | null
  created_at: string
}

type StatusInfo = {
  label: string
  /** Colour role of the status badge; matches a `.status-<tone>` rule in styles/components.css. */
  tone: 'neutral' | 'progress' | 'success' | 'danger'
  /** Completes "<song name> ..." in the screen-reader announcement when a song changes to this status. */
  announcement: string
  /** The API refuses to delete a song while the pipeline is writing its files. */
  canDelete: boolean
} & ({ pending: true; waitingMessage: string } | { pending: false })

export const STATUS: Record<Upload['status'], StatusInfo> = {
  queued: {
    label: 'Queued',
    tone: 'neutral',
    announcement: 'is waiting in line',
    canDelete: true,
    pending: true,
    waitingMessage: 'This song is waiting in line. It will start arranging shortly.',
  },
  arranging: {
    label: 'Arranging',
    tone: 'progress',
    announcement: 'is being arranged',
    canDelete: false,
    pending: true,
    waitingMessage: "This song is being arranged. This page updates when it's ready.",
  },
  ready: { label: 'Ready', tone: 'success', announcement: 'is ready', canDelete: true, pending: false },
  failed: { label: 'Failed', tone: 'danger', announcement: 'failed', canDelete: true, pending: false },
}

export const isPending = (upload: Upload) => STATUS[upload.status].pending

/** One sentence per song whose status differs between two polls; songs that appeared or vanished are not news. */
export function statusChanges(before: Upload[], after: Upload[]) {
  const previousStatus = new Map(before.map((upload) => [upload.id, upload.status]))
  return after
    .filter((upload) => previousStatus.has(upload.id) && previousStatus.get(upload.id) !== upload.status)
    .map((upload) => `${displayName(upload)} ${STATUS[upload.status].announcement}.`)
    .join(' ')
}

export const fileUrl = (upload: Upload, kind: 'midi' | 'pdf' | 'musicxml') => `/api/jobs/${upload.id}/files/${kind}`

export const formatDate = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format

function youTubeVideoId(url: string) {
  const parsed = new URL(url)
  return parsed.searchParams.get('v') ?? parsed.pathname.slice(1)
}

/** Same as MAX_TITLE_LENGTH in api/app.py. */
export const MAX_TITLE_LENGTH = 200
/** Same as MAX_UPLOAD_BYTES in api/app.py. */
export const MAX_UPLOAD_BYTES = 100 * 1024 * 1024
/** Same as MAX_DURATION_SECONDS in ensheet/ingest.py. */
export const MAX_DURATION_SECONDS = 600

/**
 * What the API would reject this file for, in the API's own words, so the player learns before a long upload.
 * `durationSeconds` is null when the browser can't decode the file; the server then decides.
 */
export function fileProblem(sizeBytes: number, durationSeconds: number | null) {
  if (sizeBytes === 0) return 'That file is empty.'
  if (sizeBytes > MAX_UPLOAD_BYTES) return `Files can be at most ${MAX_UPLOAD_BYTES / 1024 / 1024} MB.`
  if (durationSeconds !== null && durationSeconds > MAX_DURATION_SECONDS) {
    return `Songs can be at most ${MAX_DURATION_SECONDS / 60} minutes long.`
  }
  return null
}

/** A YouTube job still showing its raw URL (before the video title is known) gets a short form. */
export function displayName(upload: Upload) {
  return upload.source_url && upload.title === upload.source_url ? `youtu.be/${youTubeVideoId(upload.source_url)}` : upload.title
}

export const deleteUpload = (upload: Upload) => request(`/jobs/${upload.id}`, { method: 'DELETE' })

export const retryUpload = (upload: Upload) => request(`/jobs/${upload.id}/retry`, { method: 'POST' })

/** Arranges the song again at another level; its files are replaced. */
export const changeLevel = (upload: Upload, level: number) => (
  request(`/jobs/${upload.id}/level`, { method: 'POST', json: { level } })
)

/** What a guest picked before being sent to sign up. Kept in memory because a File can't be stored anywhere else. */
type SubmissionDraft = { file: File | null; url: string; title: string; level: number }

let submissionDraft: SubmissionDraft | null = null

export const saveSubmissionDraft = (draft: SubmissionDraft | null) => {
  submissionDraft = draft
}

export const savedSubmissionDraft = () => submissionDraft

export const DEFAULT_LEVEL = 2
