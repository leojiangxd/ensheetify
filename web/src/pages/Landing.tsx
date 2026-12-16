import { useState } from 'react'
import { Header } from '../components/Header'
import { SubmitForm } from '../components/SubmitForm'
import { LEVELS, OUTPUTS, STEPS } from '../content'
import { DEFAULT_LEVEL, savedSubmissionDraft } from '../uploads'

export function Landing() {
  const [level, setLevel] = useState(() => savedSubmissionDraft()?.level ?? DEFAULT_LEVEL)

  function chooseLevel(newLevel: number) {
    setLevel(newLevel)
    document.getElementById('start')?.scrollIntoView({
      behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
      block: 'start',
    })
  }

  return (
    <>
      <Header />

      <main id="top">
        <section className="hero wrap" id="start">
          <div className="hero-copy">
            <h1>Turn any song into a piano arrangement you can actually play.</h1>
            <p className="lede">
              Not a raw transcription. The melody stays, the harmony is re-voiced for piano, and every bar is checked
              to be playable by two hands at the level you choose.
            </p>
          </div>
          <SubmitForm level={level} onLevelChange={setLevel} />
        </section>

        <section className="section wrap" id="levels" aria-labelledby="levels-title">
          <h2 id="levels-title">Five levels, from first lessons to full voicings</h2>
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Level</th>
                <th scope="col">Right hand</th>
                <th scope="col">Left hand</th>
                <th scope="col">Rhythm</th>
                <th scope="col">Key</th>
                <th scope="col"><span className="visually-hidden">Choose</span></th>
              </tr>
            </thead>
            <tbody>
              {LEVELS.map((option) => (
                <tr key={option.number} className={option.number === level ? 'is-current' : undefined}>
                  <th scope="row"><span className="level-num">{option.number}</span>{option.name}</th>
                  <td data-label="Right hand">{option.rightHand}</td>
                  <td data-label="Left hand">{option.leftHand}</td>
                  <td data-label="Rhythm">{option.rhythm}</td>
                  <td data-label="Key">{option.key}</td>
                  <td className="level-action">
                    <button type="button" className="secondary" onClick={() => chooseLevel(option.number)} disabled={option.number === level}>
                      {option.number === level ? 'Selected' : `Use level ${option.number}`}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="section wrap" id="how" aria-labelledby="how-title">
          <h2 id="how-title">How it works</h2>
          <ol className="steps">
            {STEPS.map((step) => (
              <li key={step.title}>
                <h3>{step.title}</h3>
                <p>{step.body}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="section wrap" id="outputs" aria-labelledby="outputs-title">
          <h2 id="outputs-title">What you get</h2>
          <ul className="outputs">
            {OUTPUTS.map((output) => (
              <li key={output.title}>
                <h3>{output.title}</h3>
                <p>{output.body}</p>
                <button type="button" className="secondary" onClick={() => alert(`Coming soon: an example of ${output.example}.`)}>
                  See an example
                </button>
              </li>
            ))}
          </ul>
        </section>
      </main>
    </>
  )
}
