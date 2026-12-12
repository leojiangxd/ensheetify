"""Put a MIDI arrangement on a recording's clock: chroma DTW between the recording and the MIDI played back, then a
smoothed map from MIDI seconds to recording seconds. Used for answer keys made separately from the audio
(eval.fetch_pop909), where the two can be offset by a lead-in or drift a little.

Chroma is how strongly each of the 12 pitch classes (C, C#, ... B, in any octave) sounds in each short frame of
audio, so a piano and a band playing the same harmony look alike. DTW (dynamic time warping) finds the cheapest
monotonic path that pairs each frame of one sequence with a frame of the other.
"""
import json
from pathlib import Path

import numpy as np

from ensheet.ingest import SAMPLE_RATE
from eval.truth import PIANO_SOUNDFONT, synthesize

HOP = 1024  # samples between chroma frames (46 ms); the smoothing below lands each pair well inside a frame
PAIR_SECONDS = 5.0
# each pair is the median offset of the DTW path within this window. The path wobbles by a few frames, which with a
# 4 s window still left warped beats 0.12 s apart from steady; with 60 s, 98% and 77% of two POP909 songs' beats sit
# within 70 ms of beat_this's (53% and 55% with 4 s). A tempo drift between versions still bends it.
SMOOTH_SECONDS = 60.0
MIN_STEP_SECONDS = 0.001


def chroma(samples: np.ndarray) -> np.ndarray:
    import librosa

    return librosa.feature.chroma_cqt(y=samples, sr=SAMPLE_RATE, hop_length=HOP)


def frame_cosines(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Cosine similarity of each column of a with the same column of b: 1 when two frames have the same shape."""
    return np.sum(a * b, 0) / (np.linalg.norm(a, axis=0) * np.linalg.norm(b, axis=0) + 1e-12)


def warp_pairs(midi_chroma: np.ndarray, audio_chroma: np.ndarray) -> np.ndarray:
    """(n, 2) increasing (MIDI seconds, audio seconds) pairs every PAIR_SECONDS of the MIDI."""
    import librosa

    # silent frames are all-zero chroma, whose cosine distance is NaN
    _, path = librosa.sequence.dtw(X=midi_chroma + 1e-6, Y=audio_chroma + 1e-6, metric="cosine")
    path = path[::-1] * HOP / SAMPLE_RATE  # (MIDI seconds, audio seconds) per step, from the start
    midi_seconds = np.arange(path[0, 0], path[-1, 0] + PAIR_SECONDS, PAIR_SECONDS)
    offsets = [np.median(np.diff(path[np.abs(path[:, 0] - time) <= SMOOTH_SECONDS / 2], axis=1)) for time in midi_seconds]
    audio_seconds = np.maximum(midi_seconds + np.array(offsets), 0.0)
    # strictly increasing and from 0 s: pretty_midi.adjust_times fails on flat stretches and negative times
    step = np.arange(len(midi_seconds)) * MIN_STEP_SECONDS
    return np.column_stack([midi_seconds, np.maximum.accumulate(audio_seconds - step) + step])


def quality(midi_chroma: np.ndarray, audio_chroma: np.ndarray, pairs: np.ndarray) -> float:
    """Mean cosine similarity of each MIDI frame with the audio frame it is mapped to, over frames where the MIDI
    sounds. Chroma is coarse, so a wrong song still scores well above 0 (see fetch_pop909.MIN_ALIGNMENT_QUALITY)."""
    midi_frames = np.arange(midi_chroma.shape[1])
    audio_frames = np.round(np.interp(midi_frames * HOP / SAMPLE_RATE, *pairs.T) * SAMPLE_RATE / HOP).astype(int)
    inside = (audio_frames < audio_chroma.shape[1]) & (midi_chroma.sum(0) > 0)
    return float(np.mean(frame_cosines(midi_chroma[:, midi_frames[inside]], audio_chroma[:, audio_frames[inside]])))


def align(audio_path: Path, midi_path: Path, work_dir: Path) -> tuple[np.ndarray, float]:
    """(pairs, quality) of the MIDI against the audio; work_dir keeps the MIDI's rendering."""
    import librosa

    rendered = work_dir / f"{midi_path.stem}.rendered.wav"
    synthesize(midi_path, rendered, PIANO_SOUNDFONT)
    midi_chroma = chroma(librosa.load(str(rendered), sr=SAMPLE_RATE, mono=True)[0])
    audio_chroma = chroma(librosa.load(str(audio_path), sr=SAMPLE_RATE, mono=True)[0])
    pairs = warp_pairs(midi_chroma, audio_chroma)
    return pairs, quality(midi_chroma, audio_chroma, pairs)


def warp_midi(midi, pairs: np.ndarray):
    """The PrettyMIDI moved onto the audio's clock, in place."""
    midi.adjust_times(pairs[:, 0], pairs[:, 1])
    return midi


def write_overlay(audio_path: Path, midi_path: Path, pairs: np.ndarray, overlay_path: Path) -> None:
    """Stereo WAV, the recording on the left and the warped arrangement on the right: listen before trusting it."""
    import librosa
    import pretty_midi
    import soundfile

    warped_path = overlay_path.with_suffix(".warped.mid")
    warp_midi(pretty_midi.PrettyMIDI(str(midi_path)), pairs).write(str(warped_path))
    rendered = overlay_path.with_suffix(".warped.wav")
    synthesize(warped_path, rendered, PIANO_SOUNDFONT)
    left = librosa.load(str(audio_path), sr=SAMPLE_RATE, mono=True)[0]
    right = librosa.load(str(rendered), sr=SAMPLE_RATE, mono=True)[0]
    length = max(len(left), len(right))
    stereo = np.column_stack([np.pad(left, (0, length - len(left))), np.pad(right, (0, length - len(right)))])
    soundfile.write(str(overlay_path), stereo / max(np.abs(stereo).max(), 1e-9), SAMPLE_RATE)
    warped_path.unlink()
    rendered.unlink()


def save(pairs: np.ndarray, quality_score: float, path: Path) -> None:
    path.write_text(json.dumps({"quality": round(quality_score, 4), "midi_to_audio_seconds": pairs.round(4).tolist()}))
