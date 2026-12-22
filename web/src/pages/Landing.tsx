import { useState } from 'react'
import { Link } from 'react-router'
import { Header } from '../components/Header'
import { LevelExample } from '../components/LevelExample'
import { NewTabLink } from '../components/NewTabLink'
import { StepPicture } from '../components/StepPicture'
import { SubmitForm } from '../components/SubmitForm'
import { EXAMPLE_SONG, STEPS } from '../content'
import { DEFAULT_LEVEL, savedSubmissionDraft } from '../uploads'
import './Landing.css'

export function Landing() {
  const [level, setLevel] = useState(() => savedSubmissionDraft()?.level ?? DEFAULT_LEVEL)

  return (
    <>
      <Header />

      <main>
        <section className="hero wrap" id="start">
          <div className="hero-copy">
            <h1>Turn any song into piano sheet music.</h1>
            <p className="lede">
              Ensheetify listens to a recording and writes the notes it hears for two hands, with the rhythm kept as
              simple as the level you choose.
            </p>
          </div>
          <SubmitForm level={level} onLevelChange={setLevel} showExampleBar={false} />
        </section>

        <LevelExample level={level} onLevelChange={setLevel} />

        <section className="section wrap" id="how" aria-labelledby="how-title">
          <h2 id="how-title">How it works</h2>
          <ol className="steps">
            {STEPS.map((step) => (
              <li key={step.title}>
                <StepPicture stage={step.stage} />
                <h3>{step.title}</h3>
                <p>{step.body}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="section wrap" id="outputs" aria-labelledby="outputs-title">
          <h2 id="outputs-title">What you get</h2>
          <ul className="outputs">
            <li>
              <h3>Play it in the browser</h3>
              <p className="output-body">Listen to the piano version while the score scrolls along with it.</p>
              <Link to="/example" className="secondary compact">Play an example</Link>
            </li>
            <li>
              <h3>MIDI file</h3>
              <p className="output-body">Load it into a DAW, a keyboard, or a learning app.</p>
              <a href={EXAMPLE_SONG.midiUrl} download={`${EXAMPLE_SONG.name}.mid`} className="secondary compact">Download an example</a>
            </li>
            <li>
              <h3>PDF sheet music</h3>
              <p className="output-body">Print it and put it on the stand. MusicXML is included for notation software.</p>
              <NewTabLink href={EXAMPLE_SONG.pdfUrl} className="secondary compact">Open an example</NewTabLink>
            </li>
          </ul>
        </section>
      </main>
    </>
  )
}
