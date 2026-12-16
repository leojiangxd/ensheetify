import type { Performance } from './performance'

/**
 * A note drawn on the sheet: the id of its SVG element and when it sounds, in quarter notes from the start of the score.
 * `struck` is false for the second half of a tie (a curve joining two notes of the same pitch into one held sound):
 * it is drawn but not played again, so the MIDI has no note for it.
 */
export type SheetNote = { id: string; start: number; end: number; struck: boolean }

/** One moment of Verovio's timemap: the notes that start and stop there. `qstamp` is in quarter notes. */
export type TimemapMoment = { qstamp: number; on?: string[]; off?: string[] }

export function sheetNotesFromTimemap(timemap: TimemapMoment[], tieEndIds: Set<string>): SheetNote[] {
  const starts = new Map<string, number>()
  const notes: SheetNote[] = []
  for (const moment of timemap) {
    for (const id of moment.on ?? []) starts.set(id, moment.qstamp)
    for (const id of moment.off ?? []) {
      const start = starts.get(id)
      if (start !== undefined) notes.push({ id, start, end: moment.qstamp, struck: !tieEndIds.has(id) })
    }
  }
  return notes.sort((first, second) => first.start - second.start)
}

/**
 * Which sheet notes sound at a moment of the performance, by id.
 *
 * The MIDI can open with a silent lead-in, or lose the start of a pickup bar (an incomplete first bar), so its beats
 * are offset from the sheet's. The offset is read from the last note struck in each, as eval/metrics.py does: the
 * first note can't be used because the MIDI clamps a cut-off pickup to time 0.
 */
export function scoreFollower(performance: Performance, sheetNotes: SheetNote[]) {
  const lastStruckOnSheet = sheetNotes.reduce((latest, note) => (note.struck ? Math.max(latest, note.start) : latest), 0)
  const midiAheadOfSheet = performance.lastStartQuarter - lastStruckOnSheet
  return (seconds: number) => {
    const quarter = performance.quartersAt(seconds) - midiAheadOfSheet
    return sheetNotes.filter((note) => note.start <= quarter && quarter < note.end).map((note) => note.id)
  }
}
