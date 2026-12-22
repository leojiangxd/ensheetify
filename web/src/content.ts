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

/** What a step leaves behind, for its picture. */
export type StepStage = 'sound' | 'notes' | 'beats' | 'rhythm' | 'hands' | 'sheet'

export const STEPS: { title: string; body: string; stage: StepStage }[] = [
  { title: 'Submit', stage: 'sound', body: 'Upload a file or paste a YouTube link, and pick a level from 1 to 5.' },
  { title: 'Listen', stage: 'notes', body: 'The notes in the recording are transcribed: which keys, when, and for how long.' },
  { title: 'Find the beat', stage: 'beats', body: 'Beats and bars are tracked, so the sheet follows a performance that speeds up or slows down.' },
  { title: 'Fit the rhythm', stage: 'rhythm', body: 'Each note moves to the nearest place in the beat that your level allows.' },
  { title: 'Write it for two hands', stage: 'hands', body: 'Notes from middle C up go to the right hand and the rest to the left, in the key of the song.' },
  { title: 'Engrave', stage: 'sheet', body: 'The score is drawn as sheet music and exported as PDF, MIDI and MusicXML.' },
]

/** Real output of the pipeline; public/example/README.md says how it was made. */
export const EXAMPLE_SONG = {
  name: 'Prelude in C major',
  midiUrl: '/example/prelude-in-c.mid',
  musicxmlUrl: '/example/prelude-in-c.musicxml',
  pdfUrl: '/example/prelude-in-c.pdf',
}
