import { QUARTERS_PER_BAR, exampleNotes } from '../example'
import type { StepStage } from '../content'
import { ExampleStaff } from './ExampleStaff'
import './StepPicture.css'

const WIDTH = 320
const HEIGHT = 130
const NOTE_HEIGHT = 7
const STEP_HEIGHT = 5.9
const MIDDLE_C_Y = 63
const STAGES: StepStage[] = ['sound', 'notes', 'beats', 'rhythm', 'hands', 'sheet']
const EXAMPLE_LEVEL = 2
const BAR = exampleNotes(EXAMPLE_LEVEL).filter((note) => note.start < QUARTERS_PER_BAR)
/** When each beat falls in a performance that slows down and speeds up, in quarter notes of the steady version. */
const PLAYED_BEATS = [0, 0.86, 1.92, 3.1, 4]
/** How far off the beat a player's notes land, in quarter notes. */
const PLAYED_OFFSETS = [0.05, -0.04, 0.07, 0.02, -0.06, 0.04]

const xAt = (quarter: number) => 4 + (quarter * (WIDTH - 8)) / QUARTERS_PER_BAR
const playedX = (quarter: number) => {
  const beat = Math.min(Math.floor(quarter), QUARTERS_PER_BAR - 1)
  return xAt(PLAYED_BEATS[beat] + (quarter - beat) * (PLAYED_BEATS[beat + 1] - PLAYED_BEATS[beat]))
}

function Waveform() {
  return Array.from({ length: 64 }, (_, index) => {
    const quarter = (index * QUARTERS_PER_BAR) / 64
    // each struck note is loud at first and dies away
    const sinceNote = (quarter * 2) % 1
    const height = 10 + 92 * (1 - sinceNote) ** 1.4 * (0.62 + 0.38 * Math.abs(Math.sin(index * 2.4)))
    return <line key={index} className="wave" x1={xAt(quarter) + 2} x2={xAt(quarter) + 2} y1={(HEIGHT - height) / 2} y2={(HEIGHT + height) / 2} />
  })
}

/** One bar of the example as each step of the pipeline leaves it, from sound to sheet music. */
export function StepPicture({ stage }: { stage: StepStage }) {
  const reached = (other: StepStage) => STAGES.indexOf(stage) >= STAGES.indexOf(other)
  if (stage === 'sheet') {
    return <div className="step-picture is-sheet"><ExampleStaff notes={BAR} startBar={0} endBar={1} width={380} /></div>
  }
  const steady = reached('rhythm')
  return (
    <svg className="step-picture" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
      {stage === 'sound' && <Waveform />}
      {reached('beats') && PLAYED_BEATS.map((played, beat) => {
        const x = xAt(steady ? beat : played)
        return <line key={beat} className="beat" x1={x} x2={x} y1={0} y2={HEIGHT} />
      })}
      {stage === 'hands' && <line className="middle-c" x1={0} x2={WIDTH} y1={MIDDLE_C_Y} y2={MIDDLE_C_Y} />}
      {reached('notes') && BAR.map(({ start, quarters, step, hand }, index) => {
        const offset = steady ? 0 : PLAYED_OFFSETS[index % PLAYED_OFFSETS.length] * (WIDTH / QUARTERS_PER_BAR)
        const [from, to] = steady ? [xAt(start), xAt(start + quarters)] : [playedX(start), playedX(start + quarters)]
        return (
          <rect
            key={`${start} ${step}`}
            className={stage === 'hands' && hand === 'right' ? 'played right' : 'played'}
            x={Math.max(from + offset, 2)}
            y={MIDDLE_C_Y - step * STEP_HEIGHT - NOTE_HEIGHT / 2}
            width={to - from - 5}
            height={NOTE_HEIGHT}
            rx={1.5}
          />
        )
      })}
    </svg>
  )
}
