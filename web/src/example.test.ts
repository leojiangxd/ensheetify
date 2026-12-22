import { expect, test } from 'vitest'
import { LEVELS } from './content'
import { exampleNotes, examplePerformance } from './example'

const SHORTEST = { 'Quarter notes': 1, 'Eighth notes': 1 / 2, 'Sixteenth notes': 1 / 4 }

test('the example at each level uses exactly the note lengths that level promises', () => {
  for (const { number, shortestNotes, triplets } of LEVELS) {
    const lengths = new Set(exampleNotes(number).map((note) => note.quarters))
    expect(Math.min(...lengths)).toBe(SHORTEST[shortestNotes as keyof typeof SHORTEST])
    expect(lengths.has(1 / 3)).toBe(triplets)
  }
})

test('each hand stays on its own side of middle C, and every level lasts as long as the others', () => {
  for (const { number } of LEVELS) {
    for (const { step, hand } of exampleNotes(number)) expect(step >= 0).toBe(hand === 'right')
    const { notes, duration } = examplePerformance(number)
    expect(duration).toBe(examplePerformance(1).duration)
    expect(Math.max(...notes.map((note) => note.end))).toBeCloseTo(duration)
  }
  expect(examplePerformance(1).notes.filter((note) => note.start === 0).map((note) => note.pitch).sort()).toEqual([48, 76])
})
