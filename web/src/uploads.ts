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

export const STATUS_LABEL = { queued: 'Queued', arranging: 'Arranging', ready: 'Ready', failed: 'Failed' }

export const isPending = (upload: Upload) => upload.status === 'queued' || upload.status === 'arranging'

export const fileUrl = (upload: Upload, kind: 'midi' | 'pdf' | 'musicxml') => `/api/jobs/${upload.id}/files/${kind}`

export const formatDate = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format

function youTubeVideoId(url: string) {
  const parsed = new URL(url)
  return parsed.searchParams.get('v') ?? parsed.pathname.slice(1)
}

/** Same as MAX_TITLE_LENGTH in api/app.py. */
export const MAX_TITLE_LENGTH = 200

/** A YouTube job still showing its raw URL (before the video title is known) gets a short form. */
export function displayName(upload: Upload) {
  return upload.source_url && upload.title === upload.source_url ? `youtu.be/${youTubeVideoId(upload.source_url)}` : upload.title
}

/** Asks for confirmation, then deletes. Returns whether it was deleted; shows failures in an alert. */
export async function deleteUpload(upload: Upload) {
  if (!confirm(`Delete "${displayName(upload)}"? Its sheet music and files are removed for good.`)) return false
  try {
    await request(`/jobs/${upload.id}`, { method: 'DELETE' })
    return true
  } catch (error) {
    alert((error as Error).message)
    return false
  }
}

/** Re-queues a failed upload. Returns whether it worked; shows failures in an alert. */
export async function retryUpload(upload: Upload) {
  try {
    await request(`/jobs/${upload.id}/retry`, { method: 'POST' })
    return true
  } catch (error) {
    alert((error as Error).message)
    return false
  }
}
