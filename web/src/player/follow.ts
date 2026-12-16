import type { Performance } from './performance'

/**
 * A note drawn on the sheet: the id of its SVG element and when it sounds, in quarter notes from the start of the score.
 * `struck` is false for the second half of a tie (a curve joining two notes of the same pitch into one held sound):
 * it is drawn but not played again, so the MIDI has no note for it.
 */
export type SheetNote = { id: string; start: number; end: number; struck: boolean }

/** A bar (measure) on the sheet: the id of its SVG element and the quarter notes it spans. */
export type SheetBar = { id: string; start: number; end: number }

/** What the player follows on the sheet. */
export type Sheet = { notes: SheetNote[]; bars: SheetBar[] }

/**
 * One moment of Verovio's timemap: the notes that start and stop there, and the bar that starts there.
 * `qstamp` is in quarter notes.
 */
export type TimemapMoment = { qstamp: number; on?: string[]; off?: string[]; measureOn?: string }

export function sheetFromTimemap(timemap: TimemapMoment[], tieEndIds: Set<string>): Sheet {
  const starts = new Map<string, number>()
  const notes: SheetNote[] = []
  for (const moment of timemap) {
    for (const id of moment.on ?? []) starts.set(id, moment.qstamp)
    for (const id of moment.off ?? []) {
      const start = starts.get(id)
      if (start !== undefined) notes.push({ id, start, end: moment.qstamp, struck: !tieEndIds.has(id) })
    }
  }
  // each bar lasts until the next one starts, and the last one until the final note stops
  const barStarts = timemap.filter((moment) => moment.measureOn)
  const sheetEnd = timemap.at(-1)?.qstamp ?? 0
  const bars = barStarts.map((moment, index) => ({
    id: moment.measureOn!,
    start: moment.qstamp,
    end: barStarts[index + 1]?.qstamp ?? sheetEnd,
  }))
  return { notes: notes.sort((first, second) => first.start - second.start), bars }
}

/**
 * Which sheet notes sound at a moment of the performance, and which bar is playing, by id. A bar stays current
 * through its rests, when no note sounds.
 *
 * The MIDI can open with a silent lead-in, or lose the start of a pickup bar (an incomplete first bar), so its beats
 * are offset from the sheet's. The offset is read from the last note struck in each, as eval/metrics.py does: the
 * first note can't be used because the MIDI clamps a cut-off pickup to time 0.
 */
export function scoreFollower(performance: Performance, sheet: Sheet) {
  const lastStruckOnSheet = sheet.notes.reduce((latest, note) => (note.struck ? Math.max(latest, note.start) : latest), 0)
  const midiAheadOfSheet = performance.lastStartQuarter - lastStruckOnSheet
  return (seconds: number) => {
    const quarter = performance.quartersAt(seconds) - midiAheadOfSheet
    const isCurrent = ({ start, end }: { start: number; end: number }) => start <= quarter && quarter < end
    return { noteIds: sheet.notes.filter(isCurrent).map((note) => note.id), barId: sheet.bars.find(isCurrent)?.id }
  }
}
