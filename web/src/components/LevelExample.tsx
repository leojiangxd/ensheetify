import { useEffect, useMemo, useRef, useState } from 'react'
import { LEVELS } from '../content'
import { exampleNotes, examplePerformance, exampleQuarterAt } from '../example'
import { PianoPlayback } from '../player/piano'
import { PlayIcon } from '../player/PlayIcon'
import { SoundCredit } from '../player/SoundCredit'
import { ExampleStaff } from './ExampleStaff'
import './LevelExample.css'

type LevelExampleProps = { level: number; onLevelChange: (level: number) => void }

/** The same music at each level, to read and to hear; the level can change while it plays. */
export function LevelExample({ level, onLevelChange }: LevelExampleProps) {
  const [playing, setPlaying] = useState(false)
  const [loadingSound, setLoadingSound] = useState(false)
  const [soundingAt, setSoundingAt] = useState<number | null>(null)
  const [error, setError] = useState('')
  const playback = useRef<PianoPlayback>(null)
  const notes = useMemo(() => exampleNotes(level), [level])
  const { name, shortestNotes, triplets } = LEVELS[level - 1]

  useEffect(() => () => {
    playback.current?.close()
    playback.current = null
  }, [])

  // the form above changes the level too
  useEffect(() => playback.current?.swap(examplePerformance(level)), [level])

  useEffect(() => {
    if (!playing) return
    let frame = requestAnimationFrame(function followAudio() {
      if (playback.current) setSoundingAt(exampleQuarterAt(playback.current.position()))
      frame = requestAnimationFrame(followAudio)
    })
    return () => cancelAnimationFrame(frame)
  }, [playing])

  async function togglePlay() {
    let current = playback.current
    if (current && !current.loaded) return
    if (current?.playing) {
      current.pause()
      setPlaying(false)
      return
    }
    if (!current) {
      current = new PianoPlayback(examplePerformance(level), () => {
        setPlaying(false)
        setSoundingAt(null)
      })
      playback.current = current
      setError('')
      setLoadingSound(true)
      try {
        await current.loadSamples(LEVELS.flatMap((option) => examplePerformance(option.number).notes))
      } catch (failure) {
        current.close()
        playback.current = null
        setError((failure as Error).message)
        return
      } finally {
        setLoadingSound(false)
      }
      // the page was left while the piano loaded
      if (playback.current !== current) return
    }
    current.play()
    setPlaying(true)
  }

  return (
    <section className="level-example" id="levels" aria-labelledby="levels-title">
      <div className="wrap">
        <div className="level-example-head">
          <h2 id="levels-title">Hear what a level changes</h2>
          <button type="button" className="primary example-play" onClick={togglePlay} aria-busy={loadingSound}>
            <PlayIcon playing={playing} />
            {loadingSound ? 'Loading...' : playing ? 'Pause' : `Play level ${level}`}
          </button>
        </div>
        {error && <p className="error" role="alert">{error}</p>}

        <div
          role="img"
          aria-label={`Pachelbel's Canon at level ${level}, ${name}. Shortest notes: ${shortestNotes.toLowerCase()}, ${triplets ? 'with' : 'without'} triplets.`}
        >
          <div className="staff-wide">
            <ExampleStaff notes={notes} startBar={0} endBar={3} width={1000} runsOn soundingAt={soundingAt} />
          </div>
          <div className="staff-narrow">
            <ExampleStaff notes={notes} startBar={0} endBar={1} width={380} soundingAt={soundingAt} />
            <ExampleStaff notes={notes} startBar={1} endBar={3} width={380} soundingAt={soundingAt} />
          </div>
        </div>

        <fieldset className="level-choices">
          <legend className="visually-hidden">Level of the example and of your song</legend>
          {LEVELS.map((option) => (
            <label key={option.number} className="level-choice">
              <input
                type="radio"
                className="visually-hidden"
                name="example-level"
                value={option.number}
                checked={option.number === level}
                onChange={() => onLevelChange(option.number)}
              />
              <span className="level-number">{option.number}</span>
              <span className="level-name">{option.name}</span>
              <span className="level-rhythm">{option.shortestNotes}{option.triplets && ' and triplets'}</span>
            </label>
          ))}
        </fieldset>

        <div className="level-example-foot">
          <div>
            <p>The opening of Pachelbel's Canon, in C. We wrote this example by hand; it was not made from a recording.</p>
            <SoundCredit />
          </div>
          <a href="#start" className="secondary">Arrange a song at level {level}</a>
        </div>
      </div>
    </section>
  )
}
