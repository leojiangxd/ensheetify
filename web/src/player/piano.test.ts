import { afterEach, expect, test, vi } from 'vitest'
import { performanceFromMidi } from './performance'
import { PianoPlayback, sampleFor } from './piano'
import { midiFile } from './testMidi'

test('each pitch plays from the nearest recorded note, shifted by at most a semitone and a half', () => {
  expect(sampleFor(60)).toEqual({ name: 'C4', playbackRate: 1 })
  expect(sampleFor(61)).toEqual({ name: 'C4', playbackRate: 2 ** (1 / 12) })
  expect(sampleFor(62)).toEqual({ name: 'Ds4', playbackRate: 2 ** (-1 / 12) })
  expect(sampleFor(69).name).toBe('A4')
  expect(sampleFor(78).name).toBe('Fs5')
  for (let pitch = 21; pitch <= 108; pitch += 1) {
    expect(Math.abs(Math.log2(sampleFor(pitch).playbackRate) * 12)).toBeLessThanOrEqual(1.5)
  }
})

test('pitches beyond the piano play from its lowest and highest recordings', () => {
  expect(sampleFor(21)).toEqual({ name: 'A0', playbackRate: 1 })
  expect(sampleFor(20)).toEqual({ name: 'A0', playbackRate: 2 ** (-1 / 12) })
  expect(sampleFor(108)).toEqual({ name: 'C8', playbackRate: 1 })
  expect(sampleFor(110).name).toBe('C8')
})

/** Just enough of Web Audio for PianoPlayback to keep time, with an audio clock the test moves by hand. */
function fakeWebAudio() {
  const clock = { currentTime: 0 }
  class FakeNode {
    gain = { setTargetAtTime() {}, cancelScheduledValues() {} }
    connect<Next>(next: Next) {
      return next
    }
    disconnect() {}
    start() {}
    stop() {}
  }
  class FakeAudioContext {
    destination = new FakeNode()
    get currentTime() {
      return clock.currentTime
    }
    resume = async () => {}
    close = async () => {}
    getOutputTimestamp = () => ({ contextTime: 0, performanceTime: 0 })
  }
  vi.stubGlobal('window', globalThis)
  vi.stubGlobal('AudioContext', FakeAudioContext)
  for (const name of ['GainNode', 'DynamicsCompressorNode', 'AudioBufferSourceNode']) vi.stubGlobal(name, FakeNode)
  vi.useFakeTimers()
  return clock
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

test('a song played to the end rests there, and playing it again starts from the beginning', () => {
  const clock = fakeWebAudio()
  // one note lasting one second
  const performance = performanceFromMidi(midiFile([{ quarter: 0, bpm: 60 }], [[{ quarter: 0, quarters: 1, pitch: 60 }]]))
  const onFinished = vi.fn()
  const playback = new PianoPlayback(performance, onFinished)

  playback.play()
  clock.currentTime = 2
  vi.advanceTimersByTime(100)
  expect(onFinished).toHaveBeenCalledOnce()
  expect(playback.playing).toBe(false)
  expect(playback.position()).toBe(1)

  playback.play()
  expect(playback.playing).toBe(true)
  expect(playback.position()).toBe(0)
})

test('a song paused before the end plays on from where it stopped', () => {
  const clock = fakeWebAudio()
  const performance = performanceFromMidi(midiFile([{ quarter: 0, bpm: 60 }], [[{ quarter: 0, quarters: 4, pitch: 60 }]]))
  const playback = new PianoPlayback(performance, () => {})

  playback.seek(1.5)
  playback.play()
  clock.currentTime = 1
  playback.pause()
  const pausedAt = playback.position()
  expect(pausedAt).toBeGreaterThan(1.5)
  playback.play()
  expect(playback.position()).toBe(pausedAt)
})

test('swapping versions while playing keeps the time and plays each moment from only one of them', () => {
  const clock = fakeWebAudio()
  const started: number[] = []
  vi.stubGlobal('AudioBufferSourceNode', class {
    playbackRate: number
    constructor(_context: unknown, options: { playbackRate: number }) {
      this.playbackRate = options.playbackRate
    }
    connect<Next>(next: Next) {
      return next
    }
    start() {
      started.push(this.playbackRate)
    }
    stop() {}
  })
  const version = (pitch: number) => (
    { duration: 2, notes: [0, 0.5, 1, 1.5].map((start) => ({ start, end: start + 0.5, pitch, velocity: 0.7 })) }
  )
  const [before, after] = [60, 61]
  const playback = new PianoPlayback(version(before), () => {})

  playback.play()
  clock.currentTime = 0.62
  const position = playback.position()
  playback.swap(version(after))
  expect(playback.position()).toBe(position)
  clock.currentTime = 1.6
  vi.advanceTimersByTime(50)

  expect(started).toEqual([before, before, after, after].map((pitch) => sampleFor(pitch).playbackRate))
})
