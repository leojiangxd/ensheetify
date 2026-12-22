import { afterEach, expect, test, vi } from 'vitest'
import { ApiError, isTemporary, postWithProgress } from './api'

/** Stands in for the browser's XMLHttpRequest; each test drives the request it opened. */
class FakeRequest {
  static last: FakeRequest
  url = ''
  status = 0
  response: unknown = null
  responseType = ''
  sent: unknown
  upload: { onprogress?: (event: { lengthComputable: boolean; loaded: number; total: number }) => void } = {}
  onload?: () => void
  onerror?: () => void
  constructor() {
    FakeRequest.last = this
  }
  open(_method: string, url: string) {
    this.url = url
  }
  send(body: unknown) {
    this.sent = body
  }
  respond(status: number, response: unknown) {
    this.status = status
    this.response = response
    this.onload?.()
  }
}

vi.stubGlobal('XMLHttpRequest', FakeRequest)
afterEach(() => vi.clearAllMocks())

test('reports upload progress and resolves with the created song', async () => {
  const onProgress = vi.fn()
  const form = new FormData()
  const created = postWithProgress('/jobs', form, onProgress)
  const request = FakeRequest.last
  expect(request.url).toBe('/api/jobs')
  expect(request.sent).toBe(form)
  request.upload.onprogress?.({ lengthComputable: true, loaded: 21, total: 50 })
  request.upload.onprogress?.({ lengthComputable: false, loaded: 0, total: 0 })
  request.respond(201, { id: 'abc' })
  await expect(created).resolves.toEqual({ id: 'abc' })
  expect(onProgress.mock.calls).toEqual([[0.42]])
})

test("rejects with the API's message when it refuses the upload", async () => {
  const created = postWithProgress('/jobs', new FormData(), () => {})
  FakeRequest.last.respond(413, { detail: 'Files can be at most 100 MB.' })
  await expect(created).rejects.toEqual(new ApiError(413, 'Files can be at most 100 MB.'))
  await expect(created).rejects.toHaveProperty('status', 413)
})

test('rejects as offline when the request never reaches the server', async () => {
  const created = postWithProgress('/jobs', new FormData(), () => {})
  FakeRequest.last.onerror?.()
  await expect(created).rejects.toHaveProperty('status', 0)
  await expect(created).rejects.toThrow("Can't reach the server. Check your connection and try again.")
})

test('polling goes on after an unreachable or failing server, not after a refusal', () => {
  expect([0, 500, 502].map((status) => isTemporary(new ApiError(status, '')))).toEqual([true, true, true])
  expect([401, 404].map((status) => isTemporary(new ApiError(status, '')))).toEqual([false, false])
})
