// Measurements shared by every drawn grand staff: treble (right hand) above bass (left hand), five lines each.
export const LINE_GAP = 10
export const TREBLE_BOTTOM = 70
export const BASS_BOTTOM = 150
export const STAFF_LEFT = 24
export const TREBLE_CLEF = '\u{1D11E}'
export const BASS_CLEF = '\u{1D122}'
// Drawn rather than taken from Noto Music so it spans both staves exactly: two tapered strokes meeting at a point.
export const BRACE_PATH =
  'M22 28C15 31 14.8 38 14.8 48L14.8 76C14.8 84 13.5 88 10 90C13.5 92 14.8 96 14.8 104L14.8 132C14.8 142 15 149 22 152' +
  'C18.2 148 18.6 142 18.6 132L18.6 104C18.6 96 16 92 10 90C16 88 18.6 84 18.6 76L18.6 48C18.6 38 18.2 32 22 28Z'
