import { Link } from 'react-router'
import { DownloadIcon } from '../components/DownloadIcon'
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
        <div className="downloads" role="group" aria-label="Download">
          <a href={pdfUrl} download={`${name}.pdf`} className="secondary compact"><DownloadIcon />PDF</a>
          <a href={midiUrl} download={`${name}.mid`} className="secondary compact"><DownloadIcon />MIDI</a>
          <a href={musicxmlUrl} download={`${name}.musicxml`} className="secondary compact"><DownloadIcon />MusicXML</a>
        </div>
        <ScorePlayer songName={name} midiUrl={midiUrl} musicxmlUrl={musicxmlUrl} pdfUrl={pdfUrl} />
      </main>
    </>
  )
}
