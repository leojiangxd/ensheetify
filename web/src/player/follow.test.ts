import { expect, test } from 'vitest'
import { scoreFollower, sheetNotesFromTimemap } from './follow'
import { performanceFromMidi } from './performance'
import { midiFile } from './testMidi'

// The sheet: A, B, then C held for two beats, written as C tied to a second C (C2) across a bar line.
const timemap = [
  { qstamp: 0, on: ['a'] },
  { qstamp: 1, off: ['a'], on: ['b'] },
  { qstamp: 2, off: ['b'], on: ['c'] },
  { qstamp: 3, off: ['c'], on: ['c2'] },
  { qstamp: 4, off: ['c2'] },
]

// The MIDI of the same notes after a two-beat silent lead-in at one beat a second, then two beats a second.
// It plays the tied C as one note, so its last note starts at quarter 4 while the sheet's last struck note is at 2.
const performance = performanceFromMidi(
  midiFile(
    [{ quarter: 0, bpm: 60 }, { quarter: 2, bpm: 120 }],
    [[{ quarter: 2, quarters: 1, pitch: 60 }, { quarter: 3, quarters: 1, pitch: 62 }, { quarter: 4, quarters: 2, pitch: 64 }]],
  ),
)

test('each sheet note lights up while the MIDI plays it, past the lead-in and the tie', () => {
  const soundingAt = scoreFollower(performance, sheetNotesFromTimemap(timemap, new Set(['c2'])))

  expect(soundingAt(1)).toEqual([])
  expect(soundingAt(2)).toEqual(['a'])
  expect(soundingAt(2.4)).toEqual(['a'])
  expect(soundingAt(2.5)).toEqual(['b'])
  expect(soundingAt(3.1)).toEqual(['c'])
  expect(soundingAt(3.6)).toEqual(['c2'])
  expect(soundingAt(4.1)).toEqual([])
})

test('notes that sound together light up together', () => {
  const chord = [{ qstamp: 0, on: ['low', 'high'] }, { qstamp: 1, off: ['low', 'high'] }]
  const soundingAt = scoreFollower(
    performanceFromMidi(midiFile([{ quarter: 0, bpm: 60 }], [[{ quarter: 0, quarters: 1, pitch: 60 }], [{ quarter: 0, quarters: 1, pitch: 48 }]])),
    sheetNotesFromTimemap(chord, new Set()),
  )
  expect(soundingAt(0.5)).toEqual(['low', 'high'])
})
