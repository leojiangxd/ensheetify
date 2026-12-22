import { QUARTERS_PER_BAR, type ExampleNote } from '../example'
import { BASS_BOTTOM, BASS_CLEF, BRACE_PATH, LINE_GAP, STAFF_LEFT, TREBLE_BOTTOM, TREBLE_CLEF } from './staff'
import './ExampleStaff.css'

const FIRST_NOTE_X = 96
const LAST_BAR_WIDTH = 72
const STEM_LENGTH = 32
const SHORTEST_STEM = 24
const MOST_BEAM_SLOPE = 7
const BEAM_GAP = 6.5
const NOTEHEAD_HALF_WIDTH = 5.8
// The staff line each hand's steps are counted from: E above middle C (2) is the treble's lowest, low G (-10) the bass's.
const STAVES = {
  right: { bottom: TREBLE_BOTTOM, bottomStep: 2 },
  left: { bottom: BASS_BOTTOM, bottomStep: -10 },
}

const noteY = ({ step, hand }: ExampleNote) => STAVES[hand].bottom - ((step - STAVES[hand].bottomStep) * LINE_GAP) / 2

type BeatNotesProps = { notes: ExampleNote[]; xAt: (quarter: number) => number; soundingAt: number | null }

function Noteheads({ notes, xAt, soundingAt }: BeatNotesProps) {
  return notes.map((note) => {
    const [x, y] = [xAt(note.start), noteY(note)]
    const sounding = soundingAt !== null && note.start <= soundingAt && soundingAt < note.start + note.quarters
    return (
      <g key={`${note.start} ${note.step}`} className={`example-note ${note.hand}${sounding ? ' is-sounding' : ''}`}>
        <circle className="glow" cx={x} cy={y} r={11} />
        <ellipse
          className={note.quarters === QUARTERS_PER_BAR ? 'head whole' : 'head'}
          cx={x}
          cy={y}
          rx={6.4}
          ry={4.4}
          transform={`rotate(-20 ${x} ${y})`}
        />
      </g>
    )
  })
}

/** One hand's notes in one beat, on stems joined by a beam; stems point toward the middle of the staff, as in print. */
function Beat({ notes, xAt, soundingAt }: BeatNotesProps) {
  const { bottom } = STAVES[notes[0].hand]
  const heads = notes.map((note) => ({ x: xAt(note.start), y: noteY(note) }))
  const averageY = heads.reduce((total, head) => total + head.y, 0) / heads.length
  // 1 points down the page, -1 up
  const direction = averageY <= bottom - 2 * LINE_GAP ? 1 : -1
  const stems = heads.map(({ x, y }) => ({ x: x - direction * NOTEHEAD_HALF_WIDTH, y }))
  const [first, last] = [stems[0], stems[stems.length - 1]]
  const slope = stems.length > 1 ? Math.max(-MOST_BEAM_SLOPE, Math.min(MOST_BEAM_SLOPE, last.y - first.y)) / (last.x - first.x) : 0
  const unshifted = (x: number) => first.y + direction * STEM_LENGTH + slope * (x - first.x)
  const shift = Math.max(0, ...stems.map(({ x, y }) => SHORTEST_STEM - direction * (unshifted(x) - y)))
  const beamY = (x: number) => unshifted(x) + direction * shift
  const beams = notes.length === 1 ? [] : notes.length === 4 ? [0, -direction * BEAM_GAP] : [0]
  const middleX = (first.x + last.x) / 2
  return (
    <g>
      {stems.map(({ x, y }) => <line key={x} className="stem" x1={x} x2={x} y1={y} y2={beamY(x)} />)}
      {beams.map((offset) => (
        <line key={offset} className="beam" x1={first.x} x2={last.x} y1={beamY(first.x) + offset} y2={beamY(last.x) + offset} />
      ))}
      {notes.length === 3 && <text className="tuplet" x={middleX} y={beamY(middleX) + (direction === 1 ? 15 : -6)}>3</text>}
      <Noteheads notes={notes} xAt={xAt} soundingAt={soundingAt} />
    </g>
  )
}

type ExampleStaffProps = {
  notes: ExampleNote[]
  /** Which bars to draw, counting from 0; `endBar` is not drawn. */
  startBar: number
  endBar: number
  width: number
  /** Draws the staff lines on past the last bar; the container then clips them. */
  runsOn?: boolean
  /** The quarter note being heard, whose notes light up; null while nothing plays. */
  soundingAt?: number | null
}

/** A line of the example's sheet music. */
export function ExampleStaff({ notes, startBar, endBar, width, runsOn = false, soundingAt = null }: ExampleStaffProps) {
  const bars = Array.from({ length: endBar - startBar }, (_, index) => startBar + index)
  const isWholeBar = (bar: number) => notes.some((note) => note.start === bar * QUARTERS_PER_BAR && note.quarters === QUARTERS_PER_BAR)
  const wholeBars = bars.filter(isWholeBar).length
  const barWidth = (width - FIRST_NOTE_X + 18 - wholeBars * LAST_BAR_WIDTH) / (bars.length - wholeBars)
  // the first note of a bar stands clear of the bar line before it
  const barX = (bar: number) => FIRST_NOTE_X + (bar - startBar) * barWidth
  const xAt = (quarter: number) => {
    const bar = Math.floor(quarter / QUARTERS_PER_BAR)
    return barX(bar) + ((quarter - bar * QUARTERS_PER_BAR) * (barWidth - 10)) / QUARTERS_PER_BAR
  }
  const top = TREBLE_BOTTOM - 4 * LINE_GAP
  const barLines = [STAFF_LEFT, ...bars.map((bar) => Math.min(isWholeBar(bar) ? width : barX(bar + 1) - 18, width - 1))]
  const quarters = Array.from({ length: bars.length * QUARTERS_PER_BAR }, (_, index) => startBar * QUARTERS_PER_BAR + index)
  const beats = (['right', 'left'] as const).flatMap((hand) => (
    quarters.map((quarter) => notes.filter((note) => note.hand === hand && Math.floor(note.start) === quarter))
  )).filter((beatNotes) => beatNotes.length > 0)
  return (
    <svg className="example-staff" viewBox={`0 0 ${width} 180`} aria-hidden="true">
      <path className="brace" d={BRACE_PATH} />
      <g className="lines">
        {[TREBLE_BOTTOM, BASS_BOTTOM].flatMap((bottom) => [0, 1, 2, 3, 4].map((line) => bottom - line * LINE_GAP)).map((y) => (
          <line key={y} x1={STAFF_LEFT} x2={runsOn ? width + 3000 : width - 1} y1={y} y2={y} />
        ))}
        {barLines.map((x) => <line key={x} x1={x} x2={x} y1={top} y2={BASS_BOTTOM} />)}
      </g>
      <text className="clef" x={30} y={TREBLE_BOTTOM + 2}>{TREBLE_CLEF}</text>
      <text className="clef clef-bass" x={30} y={BASS_BOTTOM - 5}>{BASS_CLEF}</text>
      {beats.map((beatNotes) => {
        const [{ hand, start, quarters: length }] = beatNotes
        const BeatNotes = length === QUARTERS_PER_BAR ? Noteheads : Beat
        return <BeatNotes key={`${hand} ${start}`} notes={beatNotes} xAt={xAt} soundingAt={soundingAt} />
      })}
    </svg>
  )
}
