import { expect, test } from 'vitest'
import { scoreFollower, sheetFromTimemap } from './follow'
import { performanceFromMidi } from './performance'
import { midiFile } from './testMidi'

// The sheet: A, B, then C held for two beats, written as C tied to a second C (C2) across the line between bars 1 and 2.
const timemap = [
  { qstamp: 0, on: ['a'], measureOn: 'bar1' },
  { qstamp: 1, off: ['a'], on: ['b'] },
  { qstamp: 2, off: ['b'], on: ['c'] },
  { qstamp: 3, off: ['c'], on: ['c2'], measureOn: 'bar2' },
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

test('each sheet note and its bar light up while the MIDI plays the note, past the lead-in and the tie', () => {
  const followAt = scoreFollower(performance, sheetFromTimemap(timemap, new Set(['c2'])))

  expect(followAt(1)).toEqual({ noteIds: [], barId: undefined })
  expect(followAt(2)).toEqual({ noteIds: ['a'], barId: 'bar1' })
  expect(followAt(2.4)).toEqual({ noteIds: ['a'], barId: 'bar1' })
  expect(followAt(2.5)).toEqual({ noteIds: ['b'], barId: 'bar1' })
  expect(followAt(3.1)).toEqual({ noteIds: ['c'], barId: 'bar1' })
  expect(followAt(3.6)).toEqual({ noteIds: ['c2'], barId: 'bar2' })
  expect(followAt(4.1)).toEqual({ noteIds: [], barId: undefined })
})

test('a bar stays lit through its rests', () => {
  // bar 1: a note, then a beat of rest; bar 2: a note
  const withRest = [
    { qstamp: 0, on: ['first'], measureOn: 'bar1' },
    { qstamp: 1, off: ['first'] },
    { qstamp: 2, on: ['second'], measureOn: 'bar2' },
    { qstamp: 3, off: ['second'] },
  ]
  const followAt = scoreFollower(
    performanceFromMidi(midiFile([{ quarter: 0, bpm: 60 }], [[{ quarter: 0, quarters: 1, pitch: 60 }, { quarter: 2, quarters: 1, pitch: 62 }]])),
    sheetFromTimemap(withRest, new Set()),
  )
  expect(followAt(1.5)).toEqual({ noteIds: [], barId: 'bar1' })
  expect(followAt(2.5)).toEqual({ noteIds: ['second'], barId: 'bar2' })
})

test('notes that sound together light up together', () => {
  const chord = [{ qstamp: 0, on: ['low', 'high'] }, { qstamp: 1, off: ['low', 'high'] }]
  const followAt = scoreFollower(
    performanceFromMidi(midiFile([{ quarter: 0, bpm: 60 }], [[{ quarter: 0, quarters: 1, pitch: 60 }], [{ quarter: 0, quarters: 1, pitch: 48 }]])),
    sheetFromTimemap(chord, new Set()),
  )
  expect(followAt(0.5).noteIds).toEqual(['low', 'high'])
})
