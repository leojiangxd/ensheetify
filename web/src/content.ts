// Describes what the app does today (GRID_FOR_LEVEL and TUPLET_LEVELS in api/worker.py). README.md's difficulty table is
// the target: add its hand parts, playability check and audio preview here only once they are built.

type Level = {
  number: number
  name: string
  /** The shortest note length used: quarter notes are the slowest, sixteenths the fastest. */
  shortestNotes: string
  /** Whether beats may be split into unusual counts, such as triplets: three notes in the time of two. */
  triplets: boolean
}

export const LEVELS: Level[] = [
  { number: 1, name: 'Beginner', shortestNotes: 'Quarter notes', triplets: false },
  { number: 2, name: 'Easy', shortestNotes: 'Eighth notes', triplets: false },
  { number: 3, name: 'Intermediate', shortestNotes: 'Eighth notes', triplets: false },
  { number: 4, name: 'Upper intermediate', shortestNotes: 'Sixteenth notes', triplets: false },
  { number: 5, name: 'Advanced', shortestNotes: 'Sixteenth notes', triplets: true },
]

export const STEPS = [
  { title: 'Submit', body: 'Upload a file or paste a YouTube link, and pick a level from 1 to 5.' },
  { title: 'Listen', body: 'The notes in the recording are transcribed: which keys, when, and for how long.' },
  { title: 'Find the beat', body: 'Beats and bars are tracked, so the sheet follows a performance that speeds up or slows down.' },
  { title: 'Fit the rhythm', body: 'Each note moves to the nearest place in the beat that your level allows.' },
  { title: 'Write it for two hands', body: 'Notes from middle C up go to the right hand and the rest to the left, in the key of the song.' },
  { title: 'Engrave', body: 'The score is drawn as sheet music and exported as PDF, MIDI and MusicXML.' },
]

export const OUTPUTS = [
  { title: 'Play it in the browser', body: 'Listen to the piano version while the score scrolls along with it.', example: 'the in-browser player with a synced, scrolling score' },
  { title: 'MIDI file', body: 'Load it into a DAW, a keyboard, or a learning app.', example: 'a downloadable MIDI file' },
  { title: 'PDF sheet music', body: 'Print it and put it on the stand. MusicXML is included for notation software.', example: 'downloadable PDF and MusicXML files' },
]
