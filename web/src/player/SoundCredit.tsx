import { NewTabLink } from '../components/NewTabLink'
import './SoundCredit.css'

/** The piano recordings' licence asks for this wherever they can be heard. */
export function SoundCredit() {
  return (
    <p className="sound-credit">
      Piano sound: <NewTabLink href="https://archive.org/details/SalamanderGrandPianoV3">Salamander Grand Piano</NewTabLink>{' '}
      by Alexander Holm, <NewTabLink href="https://creativecommons.org/licenses/by/3.0/">CC BY 3.0</NewTabLink>
    </p>
  )
}
