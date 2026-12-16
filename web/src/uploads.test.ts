import { expect, test } from 'vitest'
import { STATUS, fileProblem, isPending, statusChanges, type Upload } from './uploads'

function song(overrides: Partial<Upload>): Upload {
  return {
    id: 'a',
    title: 'Clair de lune',
    source_kind: 'file',
    source_url: null,
    level: 2,
    status: 'queued',
    error: null,
    created_at: '2026-12-16T02:22:02+00:00',
    ...overrides,
  }
}

test('every status has a label and only queued and arranging songs are pending', () => {
  expect(Object.values(STATUS).map((status) => status.label)).toEqual(['Queued', 'Arranging', 'Ready', 'Failed'])
  expect(isPending(song({ status: 'queued' }))).toBe(true)
  expect(isPending(song({ status: 'arranging' }))).toBe(true)
  expect(isPending(song({ status: 'ready' }))).toBe(false)
  expect(isPending(song({ status: 'failed' }))).toBe(false)
})

test('a song being arranged cannot be deleted, like the API says', () => {
  expect(STATUS.arranging.canDelete).toBe(false)
  expect(STATUS.queued.canDelete && STATUS.ready.canDelete && STATUS.failed.canDelete).toBe(true)
})

test('a status change is announced by song name', () => {
  const before = [song({ id: 'a', status: 'arranging' }), song({ id: 'b', title: 'Prelude', status: 'queued' })]
  const after = [song({ id: 'a', status: 'ready' }), song({ id: 'b', title: 'Prelude', status: 'arranging' })]
  expect(statusChanges(before, after)).toBe('Clair de lune is ready. Prelude is being arranged.')
})

test('a YouTube song still named by its link is announced by its short link', () => {
  const url = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
  const before = [song({ title: url, source_url: url, source_kind: 'youtube', status: 'arranging' })]
  const after = [song({ title: url, source_url: url, source_kind: 'youtube', status: 'failed' })]
  expect(statusChanges(before, after)).toBe('youtu.be/dQw4w9WgXcQ failed.')
})

test('nothing is announced on the first load, for new songs, or when nothing changed', () => {
  expect(statusChanges([], [song({ status: 'ready' })])).toBe('')
  expect(statusChanges([song({ id: 'a' })], [song({ id: 'a' }), song({ id: 'b', status: 'failed' })])).toBe('')
})

test('files the API would refuse are caught with its own messages', () => {
  const megabyte = 1024 * 1024
  expect(fileProblem(0, null)).toBe('That file is empty.')
  expect(fileProblem(100 * megabyte + 1, 60)).toBe('Files can be at most 100 MB.')
  expect(fileProblem(5 * megabyte, 600.5)).toBe('Songs can be at most 10 minutes long.')
})

test('files within the limits, or whose length the browser cannot tell, go through', () => {
  const megabyte = 1024 * 1024
  expect(fileProblem(100 * megabyte, 600)).toBeNull()
  expect(fileProblem(5 * megabyte, null)).toBeNull()
})
