import { Link } from 'react-router'
import { Downloads } from '../components/Downloads'
import { Header } from '../components/Header'
import { EXAMPLE_SONG } from '../content'
import { ScorePlayer } from '../player/ScorePlayer'
import './Song.css'

/** A finished song anyone can open, laid out like a song's own page. */
export function Example() {
  const { name, midiUrl, musicxmlUrl, pdfUrl } = EXAMPLE_SONG
  return (
    <>
      <title>{`Example: ${name} - Ensheetify`}</title>
      <Header />
      <main className="song wrap">
        <Link to="/" className="back">Back to the home page</Link>
        <div className="example-head">
          <h1 className="song-title">{name}</h1>
          <p>
            The opening of Bach's prelude, arranged by Ensheetify at level 4 from a piano recording played by a computer.
            Nothing was corrected by hand.
          </p>
        </div>
        <Downloads pdfUrl={pdfUrl} midiUrl={midiUrl} musicxmlUrl={musicxmlUrl} fileName={name} />
        <ScorePlayer songName={name} midiUrl={midiUrl} musicxmlUrl={musicxmlUrl} pdfUrl={pdfUrl} />
      </main>
    </>
  )
}
