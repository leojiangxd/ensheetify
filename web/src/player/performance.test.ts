import { expect, test } from 'vitest'
import { formatTime, performanceFromMidi } from './performance'
import { midiFile } from './testMidi'

test('notes from both hands come out in start order, timed through every tempo change', () => {
  // one second per quarter note for two quarters, then half a second
  const midi = midiFile(
    [{ quarter: 0, bpm: 60 }, { quarter: 2, bpm: 120 }],
    [
      [{ quarter: 2, quarters: 1, pitch: 72 }],
      [{ quarter: 0, quarters: 1, pitch: 48 }, { quarter: 3, quarters: 2, pitch: 50 }],
    ],
  )
  const performance = performanceFromMidi(midi)

  expect(performance.notes.map(({ start, end, pitch }) => ({ start, end, pitch }))).toEqual([
    { start: 0, end: 1, pitch: 48 },
    { start: 2, end: 2.5, pitch: 72 },
    { start: 2.5, end: 3.5, pitch: 50 },
  ])
  expect(performance.notes[0].velocity).toBeCloseTo(0.8, 2)
  expect(performance.duration).toBe(3.5)
  expect(performance.quartersAt(1.5)).toBe(1.5)
  expect(performance.quartersAt(2.25)).toBe(2.5)
  expect(performance.lastStartQuarter).toBe(3)
})

test('an empty MIDI has no notes and no length', () => {
  const performance = performanceFromMidi(midiFile([{ quarter: 0, bpm: 120 }], []))
  expect(performance.notes).toEqual([])
  expect(performance.duration).toBe(0)
})

test('times read as minutes and seconds, rounded down', () => {
  expect(formatTime(0)).toBe('0:00')
  expect(formatTime(9.99)).toBe('0:09')
  expect(formatTime(83.4)).toBe('1:23')
  expect(formatTime(600)).toBe('10:00')
})
