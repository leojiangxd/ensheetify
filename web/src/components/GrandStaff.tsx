import type { CSSProperties } from 'react'
import './GrandStaff.css'

// A grand staff is the two five-line staves of piano music: treble (right hand) above bass (left hand), joined by a brace.
// This one shows one bar whose chords grow with the level: level n plays up to n notes per hand at once.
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

type ChordProps = { x: number; bottom: number; count: number; beat: number; melody?: boolean }

// Noteheads on consecutive lines from the bottom line up (each a third apart, the usual way chords are stacked),
// with the stem on the right. In the right hand the top note is the melody, so it gets highlighted.
function Chord({ x, bottom, count, beat, melody = false }: ChordProps) {
  const noteYs = Array.from({ length: count }, (_, index) => bottom - index * LINE_GAP)
  const topNoteY = noteYs[noteYs.length - 1]
  return (
    <g className="chord">
      {noteYs.map((y, index) => (
        <ellipse
          key={index}
          className={melody && index === count - 1 ? 'notehead melody' : 'notehead'}
          cx={x}
          cy={y}
          rx={6.4}
          ry={4.4}
          transform={`rotate(-20 ${x} ${y})`}
          style={{ '--beat': beat, '--note': index } as CSSProperties}
        />
      ))}
      <line className="stem" x1={x + 5.8} x2={x + 5.8} y1={bottom - 1.5} y2={topNoteY - 32} />
    </g>
  )
}

/** `waiting` turns the bar into a slow, looping engraving shown while a song is arranged; it is then decorative. */
export function GrandStaff({ level, waiting = false }: { level: number; waiting?: boolean }) {
  // One bar with four beats; the chord on each beat varies a little so it reads as music, never exceeding `level`.
  const notesPerBeat = [level, Math.max(1, level - 1), level, Math.max(1, level - 2)]
  const label = `Example bar at level ${level}: up to ${level} ${level === 1 ? 'note' : 'notes'} per hand`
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
      <g key={level}>
        {notesPerBeat.map((count, beat) => (
          <g key={beat}>
            <Chord x={110 + beat * 56} bottom={TREBLE_BOTTOM} count={count} beat={beat} melody />
            <Chord x={110 + beat * 56} bottom={BASS_BOTTOM} count={count} beat={beat} />
          </g>
        ))}
      </g>
    </svg>
  )
}
