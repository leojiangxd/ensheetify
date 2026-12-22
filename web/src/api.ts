import { useEffect, useState } from 'react'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

type RequestOptions = { method?: string; json?: unknown; form?: FormData }

const OFFLINE_MESSAGE = "Can't reach the server. Check your connection and try again."

/** The user-facing message for a failed response, from FastAPI's `detail` when it has one. */
function errorMessage(status: number, body: unknown) {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && typeof detail[0]?.msg === 'string') return detail[0].msg as string
  return status >= 500 ? "Can't reach the server. Try again in a moment." : 'Something went wrong. Try again.'
}

/** fetch(), but throws ApiError with a user-facing message on any failure. */
export async function fetchOrThrow(url: string, init?: RequestInit) {
  let response: Response
  try {
    response = await fetch(url, init)
  } catch {
    throw new ApiError(0, OFFLINE_MESSAGE)
  }
  if (!response.ok) throw new ApiError(response.status, errorMessage(response.status, await response.json().catch(() => null)))
  return response
}

/** Calls the API under /api. Throws ApiError with a user-facing message on any failure. */
export async function request<T>(path: string, { method, json, form }: RequestOptions = {}): Promise<T> {
  const response = await fetchOrThrow(`/api${path}`, {
    method: method ?? (json !== undefined || form ? 'POST' : 'GET'),
    headers: json !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: json !== undefined ? JSON.stringify(json) : form,
  })
  return response.status === 204 ? (undefined as T) : response.json()
}

/**
 * POSTs a form and reports how much of it was sent, as a fraction from 0 to 1.
 * Uses XMLHttpRequest because fetch can't report upload progress.
 */
export function postWithProgress<T>(path: string, form: FormData, onProgress: (fraction: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `/api${path}`)
    xhr.responseType = 'json'
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total)
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(xhr.response as T)
      else reject(new ApiError(xhr.status, errorMessage(xhr.status, xhr.response)))
    }
    xhr.onerror = () => reject(new ApiError(0, OFFLINE_MESSAGE))
    xhr.send(form)
  })
}

const POLL_INTERVAL_MS = 3000

/** The server is unreachable or failing, so the same request may work in a moment; other errors stay. */
export const isTemporary = (error: ApiError) => error.status === 0 || error.status >= 500

/**
 * GETs `path`, and keeps re-fetching every few seconds while `keepPolling(data)` is true.
 * A temporary failure keeps the last data and is tried again.
 * Pass a module-level `keepPolling` so its identity is stable; a new function each render restarts polling.
 */
export function usePolled<T>(path: string, keepPolling: (data: T) => boolean) {
  const [state, setState] = useState<{ path: string; data?: T; error?: ApiError }>({ path })
  const [reloadCount, setReloadCount] = useState(0)

  useEffect(() => {
    let cancelled = false
    let timer: number | undefined
    async function load() {
      try {
        const data = await request<T>(path)
        if (cancelled) return
        setState({ path, data })
        if (keepPolling(data)) timer = window.setTimeout(load, POLL_INTERVAL_MS)
      } catch (failure) {
        if (cancelled) return
        const error = failure as ApiError
        const temporary = isTemporary(error)
        setState((previous) => (temporary && previous.path === path && previous.data !== undefined ? previous : { path, error }))
        if (temporary) timer = window.setTimeout(load, POLL_INTERVAL_MS)
      }
    }
    load()
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [path, reloadCount, keepPolling])

  // Ignore results for a previous path while the new one loads.
  const stateForPath = state.path === path ? state : { path }
  return { data: stateForPath.data, error: stateForPath.error, reload: () => setReloadCount((count) => count + 1) }
}
