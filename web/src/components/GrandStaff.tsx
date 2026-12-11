// A grand staff is the two five-line staves of piano music: treble (right hand) above bass (left hand).
// This one shows one bar whose chords grow with the level: level n plays up to n notes per hand at once.
const LINE_GAP = 10
const TREBLE_BOTTOM = 70
const BASS_BOTTOM = 150
const STAFF_LEFT = 24
const STAFF_RIGHT = 316
const TREBLE_CLEF = '\u{1D11E}'
const BASS_CLEF = '\u{1D122}'

function staffLines(bottom: number) {
  return [0, 1, 2, 3, 4].map((line) => (
    <line key={line} x1={STAFF_LEFT} x2={STAFF_RIGHT} y1={bottom - line * LINE_GAP} y2={bottom - line * LINE_GAP} />
  ))
}

// Noteheads on consecutive lines from the bottom line up (each a third apart, the usual way chords are stacked),
// with the stem on the right. In the right hand the top note is the melody, so it gets highlighted.
function Chord({ x, bottom, count, melody = false }: { x: number; bottom: number; count: number; melody?: boolean }) {
  const noteYs = Array.from({ length: count }, (_, i) => bottom - i * LINE_GAP)
  const topNoteY = noteYs[noteYs.length - 1]
  return (
    <g className="chord">
      {noteYs.map((y, i) => (
        <ellipse key={i} className={melody && i === count - 1 ? 'notehead melody' : 'notehead'} cx={x} cy={y} rx={6.4} ry={4.4} transform={`rotate(-20 ${x} ${y})`} style={{ animationDelay: `${i * 40}ms` }} />
      ))}
      <line className="stem" x1={x + 5.8} x2={x + 5.8} y1={bottom - 1.5} y2={topNoteY - 32} />
    </g>
  )
}

export function GrandStaff({ level }: { level: number }) {
  // One bar with four beats; the chord on each beat varies a little so it reads as music, never exceeding `level`.
  const notesPerBeat = [level, Math.max(1, level - 1), level, Math.max(1, level - 2)]
  return (
    <svg className="grand-staff" viewBox="0 0 340 180" role="img" aria-label={`Example bar at level ${level}: up to ${level} ${level === 1 ? 'note' : 'notes'} per hand`}>
      <g className="lines">
        {staffLines(TREBLE_BOTTOM)}
        {staffLines(BASS_BOTTOM)}
        <line x1={STAFF_LEFT} x2={STAFF_LEFT} y1={TREBLE_BOTTOM - 4 * LINE_GAP} y2={BASS_BOTTOM} />
        <line x1={STAFF_RIGHT} x2={STAFF_RIGHT} y1={TREBLE_BOTTOM - 4 * LINE_GAP} y2={BASS_BOTTOM} />
      </g>
      <text className="clef" x={30} y={TREBLE_BOTTOM + 2}>{TREBLE_CLEF}</text>
      <text className="clef clef-bass" x={30} y={BASS_BOTTOM - 5}>{BASS_CLEF}</text>
      <g key={level}>
        {notesPerBeat.map((count, i) => (
          <g key={i}>
            <Chord x={110 + i * 56} bottom={TREBLE_BOTTOM} count={count} melody />
            <Chord x={110 + i * 56} bottom={BASS_BOTTOM} count={count} />
          </g>
        ))}
      </g>
    </svg>
  )
}
