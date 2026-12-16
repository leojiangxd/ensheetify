import { expect, test } from 'vitest'
import { sampleFor } from './piano'

test('each pitch plays from the nearest recorded note, shifted by at most a semitone and a half', () => {
  expect(sampleFor(60)).toEqual({ name: 'C4', playbackRate: 1 })
  expect(sampleFor(61)).toEqual({ name: 'C4', playbackRate: 2 ** (1 / 12) })
  expect(sampleFor(62)).toEqual({ name: 'Ds4', playbackRate: 2 ** (-1 / 12) })
  expect(sampleFor(69).name).toBe('A4')
  expect(sampleFor(78).name).toBe('Fs5')
  for (let pitch = 21; pitch <= 108; pitch += 1) {
    expect(Math.abs(Math.log2(sampleFor(pitch).playbackRate) * 12)).toBeLessThanOrEqual(1.5)
  }
})

test('pitches beyond the piano play from its lowest and highest recordings', () => {
  expect(sampleFor(21)).toEqual({ name: 'A0', playbackRate: 1 })
  expect(sampleFor(20)).toEqual({ name: 'A0', playbackRate: 2 ** (-1 / 12) })
  expect(sampleFor(108)).toEqual({ name: 'C8', playbackRate: 1 })
  expect(sampleFor(110).name).toBe('C8')
})
