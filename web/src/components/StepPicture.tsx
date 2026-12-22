import { QUARTERS_PER_BAR, type ExampleNote } from '../example'
import type { StepStage } from '../content'
import { ExampleStaff } from './ExampleStaff'
import './StepPicture.css'

const WIDTH = 320
const HEIGHT = 130
const NOTE_HEIGHT = 7
const STEP_HEIGHT = 5.9
const MIDDLE_C_Y = 63
const STAGES: StepStage[] = ['sound', 'notes', 'beats', 'rhythm', 'hands', 'sheet']
/**
 * Written for these pictures: long and short notes, steps and leaps, so each stage has something to show.
 * The left hand stays below D3 on average in each beat, or its stems would point down and out of the last picture.
 */
const BAR: ExampleNote[] = [
  { start: 0, quarters: 0.5, step: 2, hand: 'right' },
  { start: 0, quarters: 1, step: -7, hand: 'left' },
  { start: 0.5, quarters: 0.5, step: 4, hand: 'right' },
  { start: 1, quarters: 1, step: 7, hand: 'right' },
  { start: 1, quarters: 0.5, step: -9, hand: 'left' },
  { start: 1.5, quarters: 0.5, step: -5, hand: 'left' },
  { start: 2, quarters: 0.25, step: 9, hand: 'right' },
  { start: 2, quarters: 1, step: -10, hand: 'left' },
  { start: 2.25, quarters: 0.25, step: 8, hand: 'right' },
  { start: 2.5, quarters: 0.25, step: 7, hand: 'right' },
  { start: 2.75, quarters: 0.25, step: 5, hand: 'right' },
  { start: 3, quarters: 1, step: 4, hand: 'right' },
  { start: 3, quarters: 1, step: -7, hand: 'left' },
]
/** When each beat falls in a performance that slows down and speeds up, in quarter notes of the steady version. */
const PLAYED_BEATS = [0, 0.86, 1.92, 3.1, 4]
/** How far off the beat a player's notes land, in quarter notes. */
const PLAYED_OFFSETS = [0.05, -0.04, 0.07, 0.02, -0.06, 0.04]

const xAt = (quarter: number) => 4 + (quarter * (WIDTH - 8)) / QUARTERS_PER_BAR
const playedX = (quarter: number) => {
  const beat = Math.min(Math.floor(quarter), QUARTERS_PER_BAR - 1)
  return xAt(PLAYED_BEATS[beat] + (quarter - beat) * (PLAYED_BEATS[beat + 1] - PLAYED_BEATS[beat]))
}

/** The bar's notes as a player strikes them: when, how loud, and how long each rings, times in quarter notes. */
const STRIKES = [
  { start: 0.05, loudness: 0.45, ring: 0.4 },
  { start: 0.48, loudness: 0.3, ring: 0.3 },
  { start: 0.9, loudness: 0.7, ring: 0.45 },
  { start: 1.4, loudness: 0.2, ring: 0.5 },
  { start: 1.95, loudness: 0.85, ring: 0.3 },
  { start: 2.22, loudness: 0.45, ring: 0.25 },
  { start: 2.5, loudness: 0.4, ring: 0.25 },
  { start: 2.8, loudness: 0.3, ring: 0.25 },
  { start: 3.12, loudness: 0.6, ring: 0.55 },
]

function Waveform() {
  return Array.from({ length: 64 }, (_, index) => {
    const quarter = (index * QUARTERS_PER_BAR) / 64
    // each struck note is loud at first and dies away, over what still rings from the notes before it
    const loudness = STRIKES.filter(({ start }) => start <= quarter)
      .reduce((total, strike) => total + strike.loudness * Math.exp((strike.start - quarter) / strike.ring), 0)
    // two waves that never line up, so no two notes get the same outline
    const ripple = 0.76 + 0.14 * Math.sin(index * 2.4) + 0.1 * Math.sin(index * 5.3)
    const height = 6 + 104 * Math.min(loudness, 1) * ripple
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
