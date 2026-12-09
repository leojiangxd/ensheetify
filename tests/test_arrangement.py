"""Real recordings, no score: does the arrangement sound like the original, and can it be played?

Recordings go in tests/data/audio/ (git-ignored: they are copyrighted). Each runs once per variant in
$ENSHEET_ARRANGEMENTS (comma-separated, default all): "none" writes every note heard, "arranged" arranges the mix
(melody on top, bass and chords below), "arranged+htdemucs" arranges from Demucs stems (melody from the vocals). Run with `pytest tests/test_arrangement.py -s` to see the report;
the output and our arrangement played on the piano SoundFont are kept in tests/out/recordings/<variant>/.

- sounds like: the original and our arrangement played on piano, as how strongly each of the 12 pitch classes
  sounds in each beat of our beat grid (chroma); mean correlation over beats where both sound. 1.0 means the same
  pitch classes stand out every beat, 0 no relation; rhythm inside a beat, octave and timbre don't count.
  Correlation, not cosine: drums and voices spread a band recording's energy over all 12 pitch classes, and cosine
  then scored "every note, every beat" as high as a real arrangement (0.93 vs 0.90 on Billie Jean); it scores 0 here.
  Control: the same arrangement a tritone off, the most wrong key. The arrangement has to beat it.
- playable: share of hand chords (one hand's notes starting together) with at most 5 notes spanning at most a 10th.
"""
import os
import shutil
from collections import defaultdict
from pathlib import Path

import numpy as np
import pretty_midi
import pytest

from ensheet.pipeline import run
from test_accuracy import OUT, SOUNDFONTS, _render

RECORDINGS = sorted(
    path for path in (Path(__file__).parent / "data" / "audio").glob("*")
    if path.suffix.lower() in {".mp3", ".wav", ".flac", ".m4a", ".ogg"}
)
VARIANTS = os.environ.get("ENSHEET_ARRANGEMENTS", "none,arranged,arranged+htdemucs").split(",")
MAX_HAND_NOTES = 5
MAX_HAND_SPAN = 16  # semitones: a major 10th, a large hand's reach
HOP = 512
SAMPLE_RATE = 22050


def _beat_chromas(original_path: Path, rendered_path: Path, beats: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """12 x beats pitch-class energy of each audio, averaged between consecutive beats."""
    import librosa

    chromas = []
    for path in (original_path, rendered_path):
        samples, _ = librosa.load(str(path), sr=SAMPLE_RATE, mono=True)
        chromas.append(librosa.feature.chroma_cqt(y=samples, sr=SAMPLE_RATE, hop_length=HOP, norm=None))  # unnormalised: silence stays quiet
    frame_count = min(chroma.shape[1] for chroma in chromas)
    frames = librosa.time_to_frames(beats, sr=SAMPLE_RATE, hop_length=HOP)
    frames = frames[frames < frame_count]
    return tuple(librosa.util.sync(chroma[:, :frame_count], frames, aggregate=np.mean) for chroma in chromas)


def _similarity(original: np.ndarray, ours: np.ndarray) -> float:
    """Mean correlation of the beats where both sound (above a tenth of their median energy)."""
    original_energy, our_energy = original.sum(0), ours.sum(0)
    sounding = (original_energy > 0.1 * np.median(original_energy)) & (our_energy > 0.1 * np.median(our_energy))
    a = original[:, sounding] - original[:, sounding].mean(0)
    b = ours[:, sounding] - ours[:, sounding].mean(0)
    return float(np.mean(np.sum(a * b, 0) / (np.linalg.norm(a, axis=0) * np.linalg.norm(b, axis=0) + 1e-12)))


def _playable_share(midi: pretty_midi.PrettyMIDI) -> float:
    """Share of hand chords within MAX_HAND_NOTES and MAX_HAND_SPAN (track 0 = right hand, 1 = left hand).
    shortcut: notes still held from earlier onsets don't count towards a chord; count them once arrangements hold notes."""
    chords = playable = 0
    for hand in midi.instruments:
        pitches_by_start = defaultdict(list)
        for played in hand.notes:
            pitches_by_start[round(played.start, 3)].append(played.pitch)
        for pitches in pitches_by_start.values():
            chords += 1
            playable += len(pitches) <= MAX_HAND_NOTES and max(pitches) - min(pitches) <= MAX_HAND_SPAN
    return playable / chords if chords else 1.0


@pytest.mark.skipif(not RECORDINGS, reason="no recordings in tests/data/audio")
@pytest.mark.skipif(shutil.which("fluidsynth") is None, reason="fluidsynth not on PATH (brew install fluid-synth)")
@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("recording", RECORDINGS, ids=[path.stem for path in RECORDINGS])
def test_arrangement(recording, variant):
    if not SOUNDFONTS["piano"].is_file():
        pytest.skip(f"no piano SoundFont at {SOUNDFONTS['piano']}")
    out_dir = OUT / "recordings" / variant
    out_dir.mkdir(parents=True, exist_ok=True)
    arrange, _, separation = variant.partition("+")
    outputs = run(recording, out_dir, separation=separation or None, arrange=arrange == "arranged")
    midi_path = next(path for path in outputs if path.suffix == ".mid")
    rendered_path = out_dir / f"{recording.stem}.piano.wav"
    _render(midi_path, rendered_path, SOUNDFONTS["piano"])

    midi = pretty_midi.PrettyMIDI(str(midi_path))
    original, ours = _beat_chromas(recording, rendered_path, midi.get_beats())  # our MIDI's beats are our beat grid
    similarity, wrong_key = _similarity(original, ours), _similarity(original, np.roll(ours, 6, axis=0))
    playable = _playable_share(midi)
    print(f"\n{recording.stem} [{variant}]: sounds like {similarity:.2f} (wrong-key control {wrong_key:.2f})  "
          f"playable {playable:.2f}  notes per second {sum(len(hand.notes) for hand in midi.instruments) / midi.get_end_time():.1f}")
    assert similarity > wrong_key
