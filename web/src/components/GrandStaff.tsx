import type { CSSProperties } from 'react'
import { LEVELS } from '../content'
import './GrandStaff.css'

// A grand staff is the two five-line staves of piano music: treble (right hand) above bass (left hand), joined by a brace.
// This one shows one bar whose rhythm gets finer with the level, all the level changes today.
const LINE_GAP = 10
const TREBLE_BOTTOM = 70
const BASS_BOTTOM = 150
const STAFF_LEFT = 24
const STAFF_RIGHT = 316
const TREBLE_CLEF = '\u{1D11E}'
const BASS_CLEF = '\u{1D122}'
// Drawn rather than taken from Noto Music so it spans both staves exactly: two tapered strokes meeting at a point.
const BRACE_PATH =
  'M22 28C15 31 14.8 38 14.8 48L14.8 76C14.8 84 13.5 88 10 90C13.5 92 14.8 96 14.8 104L14.8 132C14.8 142 15 149 22 152' +
  'C18.2 148 18.6 142 18.6 132L18.6 104C18.6 96 16 92 10 90C16 88 18.6 84 18.6 76L18.6 48C18.6 38 18.2 32 22 28Z'

function staffLines(bottom: number) {
  return [0, 1, 2, 3, 4].map((line) => (
    <line key={line} x1={STAFF_LEFT} x2={STAFF_RIGHT} y1={bottom - line * LINE_GAP} y2={bottom - line * LINE_GAP} />
  ))
}

// Notes per beat in the example bar, no finer than GRID_FOR_LEVEL and TUPLET_LEVELS in api/worker.py allow.
const RIGHT_HAND_BEATS: Record<number, number[]> = {
  1: [1, 1, 1, 1],
  2: [2, 1, 2, 2],
  3: [2, 1, 2, 2],
  4: [4, 2, 4, 1],
  5: [3, 4, 3, 2],
}
const LEFT_HAND_BEATS = [1, 1, 1, 1]
const FIRST_BEAT_X = 90
const BEAT_WIDTH = 55
// how far each note of a beat sits above the bottom line, in half line gaps, so the line reads as a tune
const PITCH_STEPS = [1, 3, 2, 4]

type BeatProps = { beat: number; count: number; bottom: number; melody?: boolean }

/** One beat of evenly spaced notes, joined by a beam (two for sixteenths) and marked 3 when they are a triplet. */
function Beat({ beat, count, bottom, melody = false }: BeatProps) {
  const firstX = FIRST_BEAT_X + beat * BEAT_WIDTH
  const notes = Array.from({ length: count }, (_, index) => ({
    x: firstX + (index * BEAT_WIDTH) / count,
    y: bottom - (PITCH_STEPS[(beat + index) % PITCH_STEPS.length] * LINE_GAP) / 2,
  }))
  const stemTop = bottom - 5 * LINE_GAP
  const [beamStart, beamEnd] = [notes[0].x + 5.8, notes[count - 1].x + 5.8]
  return (
    <g>
      {notes.map(({ x, y }, index) => (
        <g key={index}>
          <ellipse
            className={melody ? 'notehead melody' : 'notehead'}
            cx={x}
            cy={y}
            rx={6.4}
            ry={4.4}
            transform={`rotate(-20 ${x} ${y})`}
            style={{ '--beat': beat, '--note': index } as CSSProperties}
          />
          <line className="stem" x1={x + 5.8} x2={x + 5.8} y1={y - 1.5} y2={stemTop} />
        </g>
      ))}
      {count > 1 && <line className="beam" x1={beamStart} x2={beamEnd} y1={stemTop} y2={stemTop} />}
      {count === 4 && <line className="beam" x1={beamStart} x2={beamEnd} y1={stemTop + 6} y2={stemTop + 6} />}
      {count === 3 && <text className="tuplet" x={(beamStart + beamEnd) / 2} y={stemTop - 5}>3</text>}
    </g>
  )
}

/** `waiting` turns the bar into a slow, looping engraving shown while a song is arranged; it is then decorative. */
export function GrandStaff({ level, waiting = false }: { level: number; waiting?: boolean }) {
  const { shortestNotes, triplets } = LEVELS[level - 1]
  const label = `Example bar at level ${level}: ${shortestNotes.toLowerCase()}${triplets ? ' and triplets' : ''}`
  return (
    <svg
      className={waiting ? 'grand-staff is-waiting' : 'grand-staff'}
      viewBox="0 0 340 180"
      {...(waiting ? { 'aria-hidden': true } : { role: 'img', 'aria-label': label })}
    >
      <path className="brace" d={BRACE_PATH} />
      <g className="lines">
        {staffLines(TREBLE_BOTTOM)}
        {staffLines(BASS_BOTTOM)}
        <line x1={STAFF_LEFT} x2={STAFF_LEFT} y1={TREBLE_BOTTOM - 4 * LINE_GAP} y2={BASS_BOTTOM} />
        <line x1={STAFF_RIGHT} x2={STAFF_RIGHT} y1={TREBLE_BOTTOM - 4 * LINE_GAP} y2={BASS_BOTTOM} />
      </g>
      <text className="clef" x={30} y={TREBLE_BOTTOM + 2}>{TREBLE_CLEF}</text>
      <text className="clef clef-bass" x={30} y={BASS_BOTTOM - 5}>{BASS_CLEF}</text>
      <g>
        {RIGHT_HAND_BEATS[level].map((count, beat) => <Beat key={beat} beat={beat} count={count} bottom={TREBLE_BOTTOM} melody />)}
        {LEFT_HAND_BEATS.map((count, beat) => <Beat key={beat} beat={beat} count={count} bottom={BASS_BOTTOM} />)}
      </g>
    </svg>
  )
}
