import type { Midi } from '@tonejs/midi'

/** A note to sound, timed in seconds from the start of the song's MIDI. Velocity (how hard the key is struck) runs from 0 to 1. */
export type PlayedNote = { start: number; end: number; pitch: number; velocity: number }

/** The song as the player hears it, read from its MIDI. */
export type Performance = {
  /** Every note of both hands, in start order. */
  notes: PlayedNote[]
  /** Seconds until the last note ends. */
  duration: number
  /**
   * How many quarter notes into the MIDI a moment is. Our MIDI changes tempo on every beat to follow the recording,
   * so beats and seconds aren't proportional and this walks the tempo map.
   */
  quartersAt: (seconds: number) => number
  /** Where the last note starts, in quarter notes; lines the MIDI up with the sheet (see follow.ts). */
  lastStartQuarter: number
}

export function performanceFromMidi(midi: Midi): Performance {
  const midiNotes = midi.tracks.flatMap((track) => track.notes)
  const notes = midiNotes
    .map((note) => ({ start: note.time, end: note.time + note.duration, pitch: note.midi, velocity: note.velocity }))
    .sort((first, second) => first.start - second.start)
  return {
    notes,
    duration: notes.reduce((latest, note) => Math.max(latest, note.end), 0),
    quartersAt: (seconds) => midi.header.secondsToTicks(seconds) / midi.header.ppq,
    lastStartQuarter: midiNotes.reduce((latest, note) => Math.max(latest, note.ticks), 0) / midi.header.ppq,
  }
}

/** Minutes and seconds, as "1:05". */
export function formatTime(seconds: number) {
  const wholeSeconds = Math.floor(seconds)
  return `${Math.floor(wholeSeconds / 60)}:${String(wholeSeconds % 60).padStart(2, '0')}`
}
