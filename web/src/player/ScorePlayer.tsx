import { memo, useEffect, useEffectEvent, useMemo, useRef, useState, type CSSProperties } from 'react'
import { fetchOrThrow } from '../api'
import { NewTabLink } from '../components/NewTabLink'
import { displayName, fileUrl, type Upload } from '../uploads'
import { engrave, type Engraving } from './engraving'
import { scoreFollower, type Sheet } from './follow'
import { formatTime, performanceFromMidi, type Performance } from './performance'
import { PianoPlayback } from './piano'
import './ScorePlayer.css'

// Chrome and Firefox read these from the URL: fit the page to the frame's width and hide the page thumbnails.
const PDF_VIEW = '#view=FitH&navpanes=0'

/** After someone scrolls the page themselves, the score stops following the music for this long. */
const USER_SCROLL_PAUSE_MS = 4000

/** Elements that already do something with the space bar; everywhere else it plays and pauses. */
const USES_SPACE = 'input:not([type=range]), textarea, select, button, summary, [contenteditable], dialog'

type Score = { state: 'loading' } | { state: 'drawn'; sheet: Sheet; pages: string[] } | { state: 'failed' }

const NOTHING_PLAYING = { noteIds: [], barId: undefined }

/** Verovio's drawing, one SVG per page. Memoized so the position updates on every frame never touch it. */
const ScorePages = memo(function ScorePages({ pages }: { pages: string[] }) {
  return pages.map((svg, index) => <div key={index} className="score-page" dangerouslySetInnerHTML={{ __html: svg }} />)
})

function PlayIcon({ playing }: { playing: boolean }) {
  return (
    <svg className="play-icon" viewBox="0 0 16 16" aria-hidden="true">
      {playing ? <path d="M4 2.5h3v11H4zM9 2.5h3v11H9z" /> : <path d="M4.5 2.2v11.6L13.5 8z" />}
    </svg>
  )
}

/**
 * Lays a soft band behind a bar, over both staves, so the eye finds the bar being played at a glance. It goes first in
 * the bar's line of music, behind everything drawn there, so it can't cover the bar lines either side.
 */
function drawBarBand(bar: Element) {
  // a staff's five lines are the paths directly inside it, top to bottom
  const lines = bar.querySelectorAll<SVGGraphicsElement>(':scope > .staff > path')
  const top = lines[0].getBBox()
  const bottom = lines[lines.length - 1].getBBox()
  const staffSpace = (lines[4].getBBox().y - top.y) / 4
  const band = document.createElementNS('http://www.w3.org/2000/svg', 'rect')
  band.classList.add('bar-band')
  band.dataset.bar = bar.id
  const box = { x: top.x, y: top.y - 2 * staffSpace, width: top.width, height: bottom.y - top.y + 4 * staffSpace, rx: staffSpace / 2 }
  for (const [name, value] of Object.entries(box)) band.setAttribute(name, String(value))
  bar.closest('.system')!.prepend(band)
  return band
}

/**
 * Scrolls the page so the line of music being played sits just under the transport, unless it is already in the
 * upper three quarters of the window, which leaves the next line in view. Returns whether the page is scrolling.
 */
function bringIntoView(system: Element, transport: HTMLElement) {
  const { top, bottom } = system.getBoundingClientRect()
  if (top >= transport.getBoundingClientRect().bottom && bottom <= window.innerHeight * 0.75) return false
  // the transport's height, not its bottom: after the scroll it is stuck to the top of the window
  const wanted = window.scrollY + top - transport.offsetHeight - 16
  const target = Math.min(Math.max(wanted, 0), document.documentElement.scrollHeight - window.innerHeight)
  // a scroll that goes nowhere fires no scroll events, and so no scrollend to clear autoScrolling
  if (Math.abs(target - window.scrollY) < 1) return false
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  window.scrollTo({ top: target, behavior: reducedMotion ? 'instant' : 'smooth' })
  return true
}

/** The song's MIDI played on a sampled piano, with its score drawn in the page and the sounding notes lit. */
export function ScorePlayer({ upload }: { upload: Upload }) {
  const midiUrl = fileUrl(upload, 'midi')
  const musicxmlUrl = fileUrl(upload, 'musicxml')
  const pdfUrl = fileUrl(upload, 'pdf')
  const scoreLabel = `Sheet music for ${displayName(upload)}`
  const [performance, setPerformance] = useState<Performance>()
  const [score, setScore] = useState<Score>({ state: 'loading' })
  const [loadingSound, setLoadingSound] = useState(false)
  const [playing, setPlaying] = useState(false)
  // seconds into the song; while playing it follows the audio clock
  const [position, setPosition] = useState(0)
  // Screen readers read out each change to the focused seek bar's value text, so that text changes only when someone
  // seeks or playback starts or stops, never with the clock.
  const [spokenPosition, setSpokenPosition] = useState(0)
  const [error, setError] = useState('')
  const playback = useRef<PianoPlayback>(null)
  const transport = useRef<HTMLDivElement>(null)
  const pagesElement = useRef<HTMLDivElement>(null)
  const litNotes = useRef<Element[]>([])
  const barBand = useRef<SVGRectElement>(null)
  const followedSystem = useRef<Element>(null)
  const lastUserScroll = useRef(0)
  // true from when the player scrolls the page until that scroll ends, so it isn't taken for the reader's own
  const autoScrolling = useRef(false)
  const seekBar = useRef<HTMLInputElement>(null)
  // where the seek bar sits and how far its dot travels, in CSS pixels
  const [seekGeometry, setSeekGeometry] = useState({ left: 0, travel: 0, dotSize: 0 })

  useEffect(() => {
    let cancelled = false
    // the MIDI reader loads with the file, so pages without a player don't carry it
    Promise.all([fetchOrThrow(midiUrl).then((response) => response.arrayBuffer()), import('@tonejs/midi')])
      .then(([bytes, { Midi }]) => !cancelled && setPerformance(performanceFromMidi(new Midi(bytes))))
      .catch((failure) => !cancelled && setError((failure as Error).message))
    return () => {
      cancelled = true
    }
  }, [midiUrl])

  useEffect(() => {
    const element = pagesElement.current!
    let cancelled = false
    let engraving: Engraving | undefined
    let drawnWidth = 0
    let redrawTimer: number | undefined
    const draw = (scoreEngraving: Engraving) => {
      drawnWidth = element.clientWidth
      setScore({ state: 'drawn', sheet: scoreEngraving.sheet, pages: scoreEngraving.draw(drawnWidth) })
    }
    const resizeObserver = new ResizeObserver(() => {
      window.clearTimeout(redrawTimer)
      redrawTimer = window.setTimeout(() => engraving && element.clientWidth !== drawnWidth && draw(engraving), 200)
    })
    ;(async () => {
      try {
        engraving = await engrave(musicxmlUrl, element.clientWidth)
        if (cancelled) return engraving.close()
        draw(engraving)
        resizeObserver.observe(element)
      } catch {
        if (!cancelled) setScore({ state: 'failed' })
      }
    })()
    return () => {
      cancelled = true
      resizeObserver.disconnect()
      window.clearTimeout(redrawTimer)
      engraving?.close()
    }
  }, [musicxmlUrl])

  useEffect(() => {
    // A wheel or a finger counts even while the player is scrolling; dragging the seek bar on a touch screen doesn't.
    const noteGesture = (event: Event) => {
      if (!(event.target instanceof HTMLInputElement)) lastUserScroll.current = Date.now()
    }
    // keys, the scrollbar, and anything else that moves the page
    const noteScroll = () => {
      if (!autoScrolling.current) lastUserScroll.current = Date.now()
    }
    const endAutoScroll = () => {
      autoScrolling.current = false
    }
    window.addEventListener('wheel', noteGesture, { passive: true })
    window.addEventListener('touchmove', noteGesture, { passive: true })
    window.addEventListener('scroll', noteScroll, { passive: true })
    window.addEventListener('scrollend', endAutoScroll)
    return () => {
      window.removeEventListener('wheel', noteGesture)
      window.removeEventListener('touchmove', noteGesture)
      window.removeEventListener('scroll', noteScroll)
      window.removeEventListener('scrollend', endAutoScroll)
      playback.current?.close()
      playback.current = null
    }
  }, [])

  useEffect(() => {
    if (!playing) return
    let frame = requestAnimationFrame(function followAudio() {
      if (playback.current) setPosition(playback.current.position())
      frame = requestAnimationFrame(followAudio)
    })
    return () => cancelAnimationFrame(frame)
  }, [playing])

  const duration = performance?.duration ?? 0
  const sheet = score.state === 'drawn' ? score.sheet : undefined
  const pages = score.state === 'drawn' ? score.pages : undefined
  const followAt = useMemo(() => performance && sheet && scoreFollower(performance, sheet), [performance, sheet])

  // `pages` is a dependency because a redraw replaces every note and bar element
  useEffect(() => {
    // nothing is lit before the song starts or once it has finished
    const { noteIds, barId } = followAt && (playing || (position > 0 && position < duration)) ? followAt(position) : NOTHING_PLAYING
    const notes = noteIds.flatMap((id) => pagesElement.current?.querySelector(`#${CSS.escape(id)}`) ?? [])
    for (const note of litNotes.current) if (!notes.includes(note)) note.classList.remove('is-sounding')
    for (const note of notes) note.classList.add('is-sounding')
    litNotes.current = notes

    // the band only moves when the bar changes, not on every frame
    let band = barBand.current
    if (!band?.isConnected || band.dataset.bar !== barId) {
      band?.remove()
      const bar = barId ? pagesElement.current?.querySelector(`#${CSS.escape(barId)}`) : null
      band = barBand.current = bar ? drawBarBand(bar) : null
    }

    const system = band?.parentElement
    if (!playing || !system || system === followedSystem.current) return
    followedSystem.current = system
    if (Date.now() - lastUserScroll.current > USER_SCROLL_PAUSE_MS && bringIntoView(system, transport.current!)) {
      autoScrolling.current = true
    }
  }, [followAt, position, duration, playing, pages])

  async function togglePlay() {
    let current = playback.current
    if (!performance || (current && !current.loaded)) return
    if (current?.playing) {
      current.pause()
      setPlaying(false)
      jumpTo(current.position())
      return
    }
    if (!current) {
      current = new PianoPlayback(performance, () => {
        setPlaying(false)
        jumpTo(performance.duration)
      })
      current.seek(position)
      playback.current = current
      setError('')
      setLoadingSound(true)
      try {
        await current.loadSamples()
      } catch (failure) {
        current.close()
        playback.current = null
        setError((failure as Error).message)
        return
      } finally {
        setLoadingSound(false)
      }
      // the page was left while the piano loaded
      if (playback.current !== current) return
    }
    followAgain()
    current.play()
    setPlaying(true)
    // after the end, playing starts over from the beginning
    jumpTo(current.position())
  }

  function seek(seconds: number) {
    followAgain()
    jumpTo(seconds)
    playback.current?.seek(seconds)
  }

  function jumpTo(seconds: number) {
    setPosition(seconds)
    setSpokenPosition(seconds)
  }

  /** Playing or seeking asks to see the music, even right after scrolling away from it. */
  function followAgain() {
    followedSystem.current = null
    lastUserScroll.current = 0
  }

  const onKeyDown = useEffectEvent((event: KeyboardEvent) => {
    if (event.key !== ' ' || event.repeat || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return
    if (event.target instanceof Element && event.target.closest(USES_SPACE)) return
    event.preventDefault()
    void togglePlay()
  })

  useEffect(() => {
    const listener = (event: KeyboardEvent) => onKeyDown(event)
    document.addEventListener('keydown', listener)
    return () => document.removeEventListener('keydown', listener)
  }, [])

  useEffect(() => {
    const element = seekBar.current!
    const observer = new ResizeObserver(() => {
      const { left, width } = element.getBoundingClientRect()
      const dotSize = parseFloat(getComputedStyle(element).getPropertyValue('--dot-size'))
      setSeekGeometry({ left, travel: Math.max(width - dotSize, 0), dotSize })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // The dot is drawn over the range input rather than as its thumb: Chrome puts a thumb at whole CSS pixels, which at
  // 125% or 150% display scaling land between screen pixels, so its edge was redrawn differently as it moved and
  // seemed to pulse. Placing the dot on whole screen pixels, counted from the page's edge, draws it the same everywhere.
  const pixelRatio = window.devicePixelRatio
  const dotCssLeft = seekGeometry.left + (duration ? (position / duration) * seekGeometry.travel : 0)
  const dotOffset = Math.round(dotCssLeft * pixelRatio) / pixelRatio - seekGeometry.left
  return (
    <>
      <div className="score-sheet">
        <div ref={transport} className="transport">
          <button
            type="button"
            className="primary play-button"
            onClick={togglePlay}
            disabled={!performance}
            aria-busy={loadingSound}
            aria-keyshortcuts="Space"
            title={`${playing ? 'Pause' : 'Play'} (Space)`}
          >
            <PlayIcon playing={playing} />
            {loadingSound ? 'Loading...' : playing ? 'Pause' : 'Play'}
          </button>
          <span className="transport-time elapsed" aria-hidden="true">{formatTime(position)}</span>
          <div className="seek">
            <input
              type="range"
              ref={seekBar}
              className="seek-bar"
              min={0}
              max={duration}
              step="any"
              value={position}
              onChange={(event) => seek(event.currentTarget.valueAsNumber)}
              disabled={!performance}
              aria-label="Playback position"
              aria-valuetext={`${formatTime(spokenPosition)} of ${formatTime(duration)}`}
              style={{ '--progress': `${dotOffset + seekGeometry.dotSize / 2}px` } as CSSProperties}
            />
            <span className="seek-dot" style={{ translate: `${dotOffset}px` }} />
          </div>
          <span className="transport-time total" aria-hidden="true">{formatTime(duration)}</span>
          {error && <p className="error transport-error" role="alert">{error}</p>}
        </div>
        {score.state === 'failed' ? (
          <object className="score-pdf" data={pdfUrl + PDF_VIEW} type="application/pdf" aria-label={scoreLabel}>
            <p className="notice">
              Your browser can't show the PDF here. <a href={pdfUrl} download>Download the sheet music</a> instead.
            </p>
          </object>
        ) : (
          // an image role would hide the PDF link from screen readers, so the score takes it only once it is drawn
          <div ref={pagesElement} className="score-pages" role={pages ? 'img' : undefined} aria-label={pages ? scoreLabel : undefined}>
            {pages ? (
              <ScorePages pages={pages} />
            ) : (
              <div className="score-loading">
                <p>Loading...</p>
                <NewTabLink href={pdfUrl}>Open the PDF</NewTabLink>
              </div>
            )}
          </div>
        )}
      </div>
      <p className="sound-credit">
        Piano sound: <NewTabLink href="https://archive.org/details/SalamanderGrandPianoV3">Salamander Grand Piano</NewTabLink>{' '}
        by Alexander Holm, <NewTabLink href="https://creativecommons.org/licenses/by/3.0/">CC BY 3.0</NewTabLink>
      </p>
    </>
  )
}
