"""End-to-end accuracy: render each tests/data/truth/<name>.mid to piano audio, run the pipeline on it and
compare the pipeline's MIDI with the truth MIDI.

Rendering from the truth keeps the audio exactly time-aligned with it (notes are matched by onset time).
Needs `fluidsynth` on PATH (`brew install fluid-synth`) and the piano SoundFont at tests/data/piano.sf2
or at $ENSHEET_SOUNDFONT. Run with `pytest tests/test_accuracy.py -s` to see the scores.
"""
import os
import shutil
import subprocess
from pathlib import Path

import mir_eval
import numpy as np
import pretty_midi
import pytest

from ensheet.pipeline import run

DATA = Path(__file__).parent / "data"
SOUNDFONT = Path(os.environ.get("ENSHEET_SOUNDFONT", DATA / "piano.sf2"))
ONSET_TOLERANCE_SECONDS = 0.05  # mir_eval's standard onset window
MIN_ONSET_F1 = 0.5  # regression floor; raise it as the pipeline improves

TRUTHS = sorted((DATA / "truth").glob("*.mid"))


def _render(midi_path: Path, wav_path: Path) -> None:
    """Synthesize the MIDI with the piano SoundFont; fluidsynth keeps its timing exactly, starting at 0 s."""
    subprocess.run(
        ["fluidsynth", "-ni", "-q", "-g", "0.6", "-r", "44100", "-F", str(wav_path), str(SOUNDFONT), str(midi_path)],
        check=True, capture_output=True,
    )


def _notes(midi_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(intervals in seconds, pitches in Hz) of every non-drum note."""
    notes = [n for inst in pretty_midi.PrettyMIDI(str(midi_path)).instruments if not inst.is_drum for n in inst.notes]
    intervals = np.array([[n.start, n.end] for n in notes]).reshape(-1, 2)
    return intervals, mir_eval.util.midi_to_hz(np.array([n.pitch for n in notes], dtype=float))


def _rehits(intervals: np.ndarray, pitches: np.ndarray) -> int:
    """Same-pitch notes that start within the onset window of the previous one ending: a held note split in two."""
    count = 0
    for pitch in np.unique(pitches):
        same = intervals[pitches == pitch]
        same = same[np.argsort(same[:, 0])]
        count += int(np.sum(same[1:, 0] - same[:-1, 1] < ONSET_TOLERANCE_SECONDS))
    return count


@pytest.mark.skipif(not TRUTHS, reason="no MIDI files in tests/data/truth")
@pytest.mark.skipif(shutil.which("fluidsynth") is None, reason="fluidsynth not on PATH (brew install fluid-synth)")
@pytest.mark.skipif(not SOUNDFONT.is_file(), reason=f"no piano SoundFont at {SOUNDFONT} (or set ENSHEET_SOUNDFONT)")
@pytest.mark.parametrize("truth_path", TRUTHS, ids=[truth.stem for truth in TRUTHS])
def test_matches_truth(truth_path, tmp_path):
    audio_path = tmp_path / f"{truth_path.stem}.wav"
    _render(truth_path, audio_path)
    output_midi = next(path for path in run(audio_path, tmp_path / "out") if path.suffix == ".mid")
    truth_intervals, truth_pitches = _notes(truth_path)
    output_intervals, output_pitches = _notes(output_midi)

    precision, recall, f1, _ = mir_eval.transcription.precision_recall_f1_overlap(
        truth_intervals, truth_pitches, output_intervals, output_pitches,
        onset_tolerance=ONSET_TOLERANCE_SECONDS, offset_ratio=None,  # onsets + pitch only
    )
    print(
        f"\n{truth_path.stem}: precision {precision:.2f}  recall {recall:.2f}  F1 {f1:.2f}  "
        f"notes {len(output_pitches)} vs {len(truth_pitches)} true  "
        f"re-hits {_rehits(output_intervals, output_pitches)} vs {_rehits(truth_intervals, truth_pitches)} true"
    )
    assert f1 >= MIN_ONSET_F1
