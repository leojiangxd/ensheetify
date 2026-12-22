import { useState } from 'react'
import { ComingSoon } from '../components/ComingSoon'
import { DataTable } from '../components/DataTable'
import { Header } from '../components/Header'
import { SubmitForm } from '../components/SubmitForm'
import { LEVELS, OUTPUTS, STEPS } from '../content'
import { DEFAULT_LEVEL, savedSubmissionDraft } from '../uploads'
import './Landing.css'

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

      <main>
        <section className="hero wrap" id="start">
          <div className="hero-copy">
            <h1>Turn any song into piano sheet music.</h1>
            <p className="lede">
              Ensheetify listens to a recording and writes the notes it hears for two hands, with the rhythm kept as
              simple as the level you choose.
            </p>
          </div>
          <SubmitForm level={level} onLevelChange={setLevel} />
        </section>

        <section className="section level-guide wrap" id="levels" aria-labelledby="levels-title">
          <h2 id="levels-title">Five levels, from quarter notes to triplets</h2>
          <DataTable columns={['Level', 'Shortest notes', 'Triplets', <span key="choose" className="visually-hidden">Choose</span>]}>
            {LEVELS.map((option) => (
              <tr key={option.number} className={option.number === level ? 'is-current' : undefined}>
                <th scope="row"><span className="level-number">{option.number}</span>{option.name}</th>
                <td data-label="Shortest notes">{option.shortestNotes}</td>
                <td data-label="Triplets">{option.triplets ? 'Yes' : 'No'}</td>
                <td className="level-action">
                  <button type="button" className="secondary compact" onClick={() => chooseLevel(option.number)} disabled={option.number === level}>
                    {option.number === level ? 'Selected' : `Use level ${option.number}`}
                  </button>
                </td>
              </tr>
            ))}
          </DataTable>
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
                <p className="output-body">{output.body}</p>
                <ComingSoon label="See an example" className="secondary compact" message={`Coming soon: an example of ${output.example}.`} />
              </li>
            ))}
          </ul>
        </section>
      </main>
    </>
  )
}
