import type { Playable } from './player/piano'

/**
 * The opening of Pachelbel's Canon, moved to C major and written out by hand so every level can be seen and heard
 * before anyone submits a song. The lengths follow GRID_FOR_LEVEL and TUPLET_LEVELS in api/worker.py.
 */
export type ExampleNote = {
  /** Quarter notes from the start. */
  start: number
  quarters: number
  /** White keys above middle C, which is 0; the example has no black keys. */
  step: number
  hand: 'left' | 'right'
}

// The melody of each beat at its fullest; simpler levels keep the first note and fewer of the rest.
const MELODY_BEATS = [
  [9, 8, 7, 4], [8, 7, 6, 4], [7, 6, 5, 2], [6, 5, 4, 2],
  [5, 4, 3, 5], [4, 3, 2, 4], [5, 4, 3, 5], [6, 5, 4, 6],
]
const BASS_BEATS = [-7, -10, -9, -5, -4, -7, -4, -3]
const LAST_CHORD = { right: [4, 7, 9], left: [-7] }
const NOTES_KEPT: Record<number, number[]> = { 1: [0], 2: [0, 2], 3: [0, 1, 2], 4: [0, 1, 2, 3] }
const NOTES_PER_BEAT: Record<number, number[]> = {
  1: [1, 1, 1, 1, 1, 1, 1, 1],
  2: [2, 2, 2, 2, 2, 2, 2, 2],
  3: [2, 2, 2, 2, 2, 2, 2, 2],
  4: [4, 4, 4, 4, 4, 4, 4, 4],
  5: [4, 3, 4, 3, 4, 3, 4, 4],
}

export const QUARTERS_PER_BAR = 4
const EXAMPLE_QUARTERS = 12
const SECONDS_PER_QUARTER = 60 / 76
const SEMITONES = [0, 2, 4, 5, 7, 9, 11]

export function exampleNotes(level: number): ExampleNote[] {
  const melody = MELODY_BEATS.flatMap((steps, beat) => {
    const count = NOTES_PER_BEAT[level][beat]
    return NOTES_KEPT[count].map((kept, index) => (
      { start: beat + index / count, quarters: 1 / count, step: steps[kept], hand: 'right' as const }
    ))
  })
  const bass = BASS_BEATS.map((step, beat) => ({ start: beat, quarters: 1, step, hand: 'left' as const }))
  const lastChord = (['right', 'left'] as const).flatMap((hand) => (
    LAST_CHORD[hand].map((step) => ({ start: BASS_BEATS.length, quarters: QUARTERS_PER_BAR, step, hand }))
  ))
  return [...melody, ...bass, ...lastChord].sort((first, second) => first.start - second.start)
}

const midiPitch = (step: number) => 60 + 12 * Math.floor(step / 7) + SEMITONES[((step % 7) + 7) % 7]

export function examplePerformance(level: number): Playable {
  return {
    notes: exampleNotes(level).map(({ start, quarters, step, hand }) => ({
      start: start * SECONDS_PER_QUARTER,
      end: (start + quarters) * SECONDS_PER_QUARTER,
      pitch: midiPitch(step),
      velocity: hand === 'right' ? 0.72 : 0.56,
    })),
    duration: EXAMPLE_QUARTERS * SECONDS_PER_QUARTER,
  }
}

/** The finest step both sixteenths and triplets start on is a twelfth of a quarter note. */
export const exampleQuarterAt = (seconds: number) => Math.floor((seconds / SECONDS_PER_QUARTER) * 12 + 1e-6) / 12
