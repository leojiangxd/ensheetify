import { fetchOrThrow } from '../api'
import type { Performance, PlayedNote } from './performance'

const SAMPLE_NAME_BY_PITCH_CLASS: Record<number, string> = { 0: 'C', 3: 'Ds', 6: 'Fs', 9: 'A' }

/**
 * The recording to play a MIDI pitch from, and how much to speed it up or slow it down to reach that pitch.
 * public/piano/ holds one note every minor third (3 semitones) from A0 (MIDI pitch 21) to C8 (108), so no note is
 * shifted by more than a semitone and a half, little enough that the tone colour barely changes.
 */
export function sampleFor(pitch: number) {
  const samplePitch = Math.min(Math.max(Math.round(pitch / 3) * 3, 21), 108)
  return {
    name: `${SAMPLE_NAME_BY_PITCH_CLASS[samplePitch % 12]}${Math.floor(samplePitch / 12) - 1}`,
    playbackRate: 2 ** ((pitch - samplePitch) / 12),
  }
}

/** Notes are scheduled this far ahead on the audio clock, so a late timer can't make them late. */
const LOOKAHEAD_SECONDS = 0.3
const TICK_MS = 50
/**
 * Playing starts this long after the button press or the last seek. It gives the first tick time to schedule the
 * opening notes, and while someone drags the seek bar each move pushes it back, so nothing sounds until they hold still.
 */
const START_DELAY_SECONDS = 0.12
/** How quickly a released key fades: the time constant of the exponential fade, in seconds. */
const RELEASE_SECONDS = 0.08
// Measured offline on the BWV 846 Prelude render: it peaks at -2.6 dBFS, and ten keys struck fortissimo at once at -0.7 dBFS.
const MASTER_GAIN = 0.8

/** The part of a performance that playing it needs. */
export type Playable = Pick<Performance, 'notes' | 'duration'>

type Voice = { source: AudioBufferSourceNode; gain: GainNode }

/** Stopped at a position, or playing: song time `from` sounds at `startedAt` on the audio clock. */
type Transport = { playing: false; position: number } | { playing: true; from: number; startedAt: number }

/** Plays a performance on sampled piano through Web Audio. Create it in a click handler so the browser allows sound. */
export class PianoPlayback {
  private readonly context = new AudioContext()
  private readonly output = new GainNode(this.context, { gain: MASTER_GAIN })
  // A thick fortissimo chord adds up past full scale and would distort; this catches the peaks above -6 dB.
  private readonly limiter = new DynamicsCompressorNode(this.context, { threshold: -6, knee: 6, ratio: 12, attack: 0.003, release: 0.25 })
  private readonly samples = new Map<string, AudioBuffer>()
  private readonly voices = new Set<Voice>()
  private performance: Playable
  private readonly onFinished: () => void
  private transport: Transport = { playing: false, position: 0 }
  /** True once loadSamples() has finished; playing before that would sound nothing. */
  loaded = false
  private nextNote = 0
  private timer: number | undefined

  constructor(performance: Playable, onFinished: () => void) {
    this.performance = performance
    this.onFinished = onFinished
    this.output.connect(this.limiter).connect(this.context.destination)
    // Safari on iPhone mutes Web Audio when the ringer switch is off unless the page says it plays media.
    const audioSession = (navigator as Navigator & { audioSession?: { type: string } }).audioSession
    if (audioSession) audioSession.type = 'playback'
    void this.context.resume()
  }

  /** Fetches and decodes only the recordings these notes need: the song's own, unless it will be swapped for others. */
  async loadSamples(notes = this.performance.notes) {
    const names = new Set(notes.map((note) => sampleFor(note.pitch).name))
    await Promise.all(
      [...names].map(async (name) => {
        const response = await fetchOrThrow(`/piano/${name}.mp3`)
        this.samples.set(name, await this.context.decodeAudioData(await response.arrayBuffer()))
      }),
    )
    this.loaded = true
  }

  get playing() {
    return this.transport.playing
  }

  /** Seconds into the song that the listener is hearing now. */
  position() {
    if (!this.transport.playing) return this.transport.position
    const { from, startedAt } = this.transport
    return Math.min(Math.max(from + this.audibleTime() - startedAt, from), this.performance.duration)
  }

  /** Plays from the current position, or from the beginning once the song has finished. */
  play() {
    if (this.transport.playing) return
    void this.context.resume()
    const { position } = this.transport
    this.start(position >= this.performance.duration ? 0 : position)
  }

  pause() {
    if (!this.transport.playing) return
    const position = this.position()
    this.silence()
    window.clearInterval(this.timer)
    this.transport = { playing: false, position }
  }

  seek(position: number) {
    if (!this.transport.playing) {
      this.transport = { playing: false, position }
      return
    }
    this.silence()
    this.start(position)
  }

  /** Changes to another version of the same music, timed alike, without a break if it is playing. */
  swap(performance: Playable) {
    // schedule the old version up to the lookahead first, so the new one takes over exactly where it stops
    this.tick()
    this.performance = performance
    if (!this.transport.playing) return
    const next = performance.notes.findIndex((note) => note.start >= this.scheduledUntil())
    this.nextNote = next === -1 ? performance.notes.length : next
  }

  close() {
    window.clearInterval(this.timer)
    void this.context.close()
  }

  private start(from: number) {
    this.transport = { playing: true, from, startedAt: this.context.currentTime + START_DELAY_SECONDS }
    const next = this.performance.notes.findIndex((note) => note.start >= from)
    this.nextNote = next === -1 ? this.performance.notes.length : next
    window.clearInterval(this.timer)
    this.timer = window.setInterval(() => this.tick(), TICK_MS)
    this.tick()
  }

  private tick() {
    if (!this.transport.playing) return
    const { from, startedAt } = this.transport
    const { notes, duration } = this.performance
    const scheduledUntil = this.scheduledUntil()
    while (this.nextNote < notes.length && notes[this.nextNote].start < scheduledUntil) {
      const note = notes[this.nextNote]
      this.sound(note, startedAt + note.start - from)
      this.nextNote += 1
    }
    if (this.position() >= duration) {
      // the last notes ring out on their own; only the transport stops, resting at the end
      window.clearInterval(this.timer)
      this.transport = { playing: false, position: duration }
      this.onFinished()
    }
  }

  /** The song time up to which notes have been handed to the audio clock. */
  private scheduledUntil() {
    if (!this.transport.playing) return this.transport.position
    return this.transport.from + this.context.currentTime + LOOKAHEAD_SECONDS - this.transport.startedAt
  }

  private sound(note: PlayedNote, when: number) {
    const { name, playbackRate } = sampleFor(note.pitch)
    const source = new AudioBufferSourceNode(this.context, { buffer: this.samples.get(name), playbackRate })
    // perceived loudness grows faster than linearly with MIDI velocity
    const gain = new GainNode(this.context, { gain: note.velocity ** 2 })
    source.connect(gain).connect(this.output)
    const release = when + note.end - note.start
    gain.gain.setTargetAtTime(0, release, RELEASE_SECONDS)
    source.start(when)
    source.stop(release + RELEASE_SECONDS * 8)
    const voice = { source, gain }
    this.voices.add(voice)
    source.onended = () => {
      gain.disconnect()
      this.voices.delete(voice)
    }
  }

  /** Fades out every sounding note quickly, so stopping doesn't click, and cancels those not started yet. */
  private silence() {
    const now = this.context.currentTime
    for (const { source, gain } of this.voices) {
      gain.gain.cancelScheduledValues(now)
      gain.gain.setTargetAtTime(0, now, 0.015)
      source.stop(now + 0.1)
    }
    this.voices.clear()
  }

  /**
   * The audio clock time reaching the speakers now. currentTime runs ahead of it by the output latency, which the
   * highlight would otherwise show early.
   */
  private audibleTime() {
    const { contextTime, performanceTime } = this.context.getOutputTimestamp()
    // both are 0 until the first sound reaches the speakers
    if (!contextTime || !performanceTime) return this.context.currentTime
    return contextTime + (window.performance.now() - performanceTime) / 1000
  }
}
