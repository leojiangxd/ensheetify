import { fetchOrThrow } from '../api'
import { sheetFromTimemap, type Sheet, type TimemapMoment } from './follow'

/** A score loaded into Verovio, the engraver that also drew the PDF on the server. */
export type Engraving = {
  sheet: Sheet
  /** The score laid out to fill `width` CSS pixels, one SVG document per page. */
  draw: (width: number) => string[]
  close: () => void
}

// Verovio is WebAssembly, about 2.5 MB gzipped, so it loads only when a score is shown, and once per visit.
let verovioModule: ReturnType<typeof loadVerovio> | undefined

async function loadVerovio() {
  const [{ default: createVerovioModule }, { VerovioToolkit }] = await Promise.all([import('verovio/wasm'), import('verovio/esm')])
  const module = await createVerovioModule()
  return () => new VerovioToolkit(module)
}

/**
 * Verovio's `scale` is the notation size in percent. Its page width is in its own units, which come out as CSS pixels
 * at 100%, so this width makes the drawing exactly as wide as the column. Phones get slightly smaller notation: at 40 a
 * 360-390px screen shows one bar a line, two when they are sparse, with a 7.2px staff space against 8.3px on desktop,
 * and the densest bar we have (35 notes) still leaves 4px between noteheads.
 */
function layout(width: number) {
  const scale = width < 560 ? 40 : 46
  return { scale, pageWidth: Math.round((width * 100) / scale) }
}

/** Loads the MusicXML at `url` into Verovio and lays it out for `width` CSS pixels. */
export async function engrave(url: string, width: number): Promise<Engraving> {
  verovioModule ??= loadVerovio().catch((failure) => {
    // a dropped download shouldn't leave every later song page on the PDF fallback
    verovioModule = undefined
    throw failure
  })
  const [musicxml, createToolkit] = await Promise.all([fetchOrThrow(url).then((response) => response.text()), verovioModule])
  const toolkit = createToolkit()
  toolkit.setOptions({
    ...layout(width),
    // one tall page: the score scrolls as a single column; Verovio caps the height, so a long song may still get a second page
    pageHeight: 60000,
    adjustPageHeight: true,
    breaks: 'auto',
    // the song page shows the title, and the downloads keep the printed header and page numbers
    header: 'none',
    footer: 'none',
    // the same on both sides, so the staves sit centred; the bar numbers hang out into the sheet's own margin
    pageMarginLeft: 10,
    pageMarginRight: 10,
    pageMarginTop: 50,
    pageMarginBottom: 50,
    svgViewBox: true,
  })
  if (!toolkit.loadData(musicxml)) {
    toolkit.destroy()
    throw new Error("Verovio couldn't read the MusicXML.")
  }
  // The second note of a tie is drawn but not struck again; Verovio's timemap lists it like any other note.
  const tieEndIds = new Set(Array.from(toolkit.getMEI().matchAll(/<tie\b[^>]*\bendid="#([^"]+)"/g), (match) => match[1]))
  // qstamp is always set when renderToTimemap isn't asked for fractions
  const sheet = sheetFromTimemap(toolkit.renderToTimemap({ includeMeasures: true }) as TimemapMoment[], tieEndIds)
  let laidOutWidth = width
  return {
    sheet,
    draw(newWidth) {
      if (newWidth !== laidOutWidth) {
        toolkit.setOptions(layout(newWidth))
        toolkit.redoLayout()
        laidOutWidth = newWidth
      }
      return Array.from({ length: toolkit.getPageCount() }, (_, index) => toolkit.renderToSVG(index + 1))
    },
    close: () => toolkit.destroy(),
  }
}
