import { Midi } from '@tonejs/midi'

/** A MIDI file at 480 ticks per quarter note, written to bytes and read back the way the player reads a download. */
export function midiFile(tempos: { quarter: number; bpm: number }[], hands: { quarter: number; quarters: number; pitch: number }[][]) {
  const midi = new Midi()
  const ticks = (quarters: number) => quarters * midi.header.ppq
  midi.header.tempos = tempos.map(({ quarter, bpm }) => ({ ticks: ticks(quarter), bpm }))
  midi.header.update()
  for (const notes of hands) {
    const track = midi.addTrack()
    for (const { quarter, quarters, pitch } of notes) {
      track.addNote({ midi: pitch, ticks: ticks(quarter), durationTicks: ticks(quarters), velocity: 0.8 })
    }
  }
  return new Midi(midi.toArray())
}
