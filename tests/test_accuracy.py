"""End-to-end accuracy: render each truth score in tests/data/truth/<category>/ to audio, run the pipeline on it
and compare the pipeline's output with the score.

Truth files are scores: MusicXML (.musicxml, .mxl, .xml) or MuseScore (.mscz). MuseScore plays them back to MIDI
(`brew install --cask musescore`). A score knows both when each note sounds and how it is written, so each song
is checked three ways:
- onset F1: right pitch starting within 50 ms of a score note (pitched notes only; drums are rendered, not scored)
- beat F-measure: our beats against the score's beats, at the score's level or half/double it (cut time may be
  counted in halves or quarters)
- notation: share of correctly found notes that sit at the same place in our sheet as in the score, judged two
  bars at a time up to a shift and that same factor of 2 (catches triplets written for sixteenths, notes off the beat)
A plain .mid truth only gets onset F1: MIDI says when notes sound, not how they are written.

Categories, each with its own floors so a change can't trade one for the other unnoticed:
- piano/: rendered with the piano SoundFont tests/data/piano.sf2 (or $ENSHEET_SOUNDFONT)
- band/: rendered with a General MIDI SoundFont, by default TimGM6mb.sf2 shipped with pretty-midi
  (or $ENSHEET_BAND_SOUNDFONT); each part plays with its instrument's MIDI program, percussion as drums

Each song runs once per pipeline variant in $ENSHEET_SEPARATIONS (comma-separated, default all): "none" is the
mix transcribed as one, "htdemucs" / "htdemucs_6s" split it with Demucs first (4 or 6 stems). Compare their
report lines; e.g. `ENSHEET_SEPARATIONS=none pytest` runs only the plain pipeline.

Needs `fluidsynth` on PATH (`brew install fluid-synth`). Run with `pytest tests/test_accuracy.py -s` to see the scores;
the rendered audio is kept in tests/out/<category>/ and the pipeline output per variant in tests/out/<category>/<variant>/.
"""
import os
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import mir_eval
import numpy as np
import pretty_midi
import pytest

from ensheet.pipeline import MAX_DURATION_SECONDS, SEPARATION_MODELS, run

DATA = Path(__file__).parent / "data"
OUT = Path(__file__).parent / "out"  # rendered audio + pipeline output per song, overwritten each run
SOUNDFONTS = {
    "piano": Path(os.environ.get("ENSHEET_SOUNDFONT", DATA / "piano.sf2")),
    "band": Path(os.environ.get("ENSHEET_BAND_SOUNDFONT", Path(pretty_midi.__file__).parent / "TimGM6mb.sf2")),
}
SCORE_SUFFIXES = {".musicxml", ".mxl", ".xml", ".mscz"}
MUSESCORE = (os.environ.get("ENSHEET_MUSESCORE") or shutil.which("mscore")
             or next((str(app) for app in Path("/Applications").glob("MuseScore*.app/Contents/MacOS/mscore")), None))
ONSET_TOLERANCE_SECONDS = 0.05  # mir_eval's standard onset window
# regression floors per category; raise them as the pipeline improves
MIN_ONSET_F1 = {"piano": 0.5, "band": 0.5}
MIN_BEAT_F = {"piano": 0.8, "band": 0.8}
MIN_NOTATION = {"piano": 0.8, "band": 0.8}
NOTATION_WINDOW_QUARTERS = 8  # two bars of 4/4
SEPARATIONS = os.environ.get("ENSHEET_SEPARATIONS", ",".join(("none",) + SEPARATION_MODELS)).split(",")

TRUTHS = sorted(
    (category, path) for category in SOUNDFONTS for path in (DATA / "truth" / category).rglob("*")  # includes private/ (git-ignored, for scores that can't be shared)
    if path.suffix in SCORE_SUFFIXES | {".mid"}
)


def _truth_midi(truth_path: Path, out_dir: Path) -> Path:
    """The truth as MIDI. Scores are played back by MuseScore: music21 writes every drum hit as one note (60),
    which leaves band songs without a kick/snare pattern to find the beat in."""
    if truth_path.suffix == ".mid":
        return truth_path
    if MUSESCORE is None:
        pytest.skip("scores need MuseScore to play them (brew install --cask musescore, or set ENSHEET_MUSESCORE)")
    midi_path = out_dir / f"{truth_path.stem}.truth.mid"
    subprocess.run([MUSESCORE, "-o", str(midi_path), str(truth_path)], check=True, capture_output=True)
    midi = pretty_midi.PrettyMIDI(str(midi_path))
    if midi.get_end_time() > MAX_DURATION_SECONDS - 10:  # the pipeline takes 10 minutes at most: keep the start
        for instrument in midi.instruments:
            instrument.notes = [n for n in instrument.notes if n.end < MAX_DURATION_SECONDS - 10]
        midi.write(str(midi_path))
    return midi_path


def _render(midi_path: Path, wav_path: Path, soundfont: Path) -> None:
    """Synthesize the MIDI with the SoundFont; fluidsynth keeps its timing exactly, starting at 0 s.
    Audio past the pipeline's 10-minute limit is cut (_truth_midi already dropped the notes there)."""
    import soundfile

    subprocess.run(
        ["fluidsynth", "-ni", "-q", "-g", "0.6", "-r", "44100", "-F", str(wav_path), str(soundfont), str(midi_path)],
        check=True, capture_output=True,
    )
    samples, sample_rate = soundfile.read(str(wav_path))
    if len(samples) > (MAX_DURATION_SECONDS - 5) * sample_rate:
        soundfile.write(str(wav_path), samples[: (MAX_DURATION_SECONDS - 5) * sample_rate], sample_rate)


def _notes(midi_path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(intervals in seconds, pitches in Hz, onsets in quarter notes from the MIDI's grid) of every non-drum note."""
    midi = pretty_midi.PrettyMIDI(str(midi_path))
    notes = [n for inst in midi.instruments if not inst.is_drum for n in inst.notes]
    intervals = np.array([[n.start, n.end] for n in notes]).reshape(-1, 2)
    quarters = np.array([midi.time_to_tick(n.start) / midi.resolution for n in notes])
    return intervals, mir_eval.util.midi_to_hz(np.array([n.pitch for n in notes], dtype=float)), quarters


def _rehits(intervals: np.ndarray, pitches: np.ndarray) -> int:
    """Same-pitch notes that start within the onset window of the previous one ending: a held note split in two."""
    count = 0
    for pitch in np.unique(pitches):
        same = intervals[pitches == pitch]
        same = same[np.argsort(same[:, 0])]
        count += int(np.sum(same[1:, 0] - same[:-1, 1] < ONSET_TOLERANCE_SECONDS))
    return count


def _beat_f_measure(truth_beats: np.ndarray, our_beats: np.ndarray) -> float:
    """Best beat F-measure (70 ms window) against the score's beats, half of them (either phase) or twice as many."""
    doubled = np.sort(np.concatenate([truth_beats, (truth_beats[:-1] + truth_beats[1:]) / 2]))
    return max(mir_eval.beat.f_measure(levels, our_beats) for levels in (truth_beats, truth_beats[::2], truth_beats[1::2], doubled))


def _notation_accuracy(truth_quarters: np.ndarray, our_quarters: np.ndarray) -> float:
    """Share of matched notes at the score's position. Judged per window of NOTATION_WINDOW_QUARTERS of the score:
    inside each, the best scale (1/2, 1 or 2: halves or quarters as the beat) and the most common shift are allowed,
    so one slipped beat costs one window instead of every later note, and a change of meter between movements
    doesn't count as wrong. Writing sixteenths as triplets still misplaces notes inside every window."""
    correct = 0
    for window in np.unique(truth_quarters // NOTATION_WINDOW_QUARTERS):
        inside = truth_quarters // NOTATION_WINDOW_QUARTERS == window
        best = 0
        for scale in (0.5, 1.0, 2.0):
            difference = np.round((our_quarters[inside] - scale * truth_quarters[inside]) * 48) / 48  # 48 per quarter holds 16ths and triplets
            best = max(best, Counter(difference).most_common(1)[0][1])
        correct += best
    return correct / len(truth_quarters)


@pytest.mark.skipif(not TRUTHS, reason="no truth scores in tests/data/truth/piano or tests/data/truth/band")
@pytest.mark.skipif(shutil.which("fluidsynth") is None, reason="fluidsynth not on PATH (brew install fluid-synth)")
@pytest.mark.parametrize("separation", SEPARATIONS)
@pytest.mark.parametrize("category, truth_path", TRUTHS, ids=[str(path.relative_to(DATA / "truth").with_suffix("")) for _, path in TRUTHS])
def test_matches_truth(category, truth_path, separation):
    soundfont = SOUNDFONTS[category]
    if not soundfont.is_file():
        pytest.skip(f"no {category} SoundFont at {soundfont}")
    out_dir = OUT / category  # kept between runs (git-ignored) so the rendered audio and results can be checked by ear
    out_dir.mkdir(parents=True, exist_ok=True)
    truth_midi = _truth_midi(truth_path, out_dir)
    audio_path = out_dir / f"{truth_path.stem}.wav"
    _render(truth_midi, audio_path, soundfont)
    result_dir = out_dir / separation
    result_dir.mkdir(exist_ok=True)
    outputs = run(audio_path, result_dir, separation=None if separation == "none" else separation)
    output_midi = next(path for path in outputs if path.suffix == ".mid")
    truth_intervals, truth_pitches, truth_quarters = _notes(truth_midi)
    output_intervals, output_pitches, output_quarters = _notes(output_midi)

    precision, recall, f1, _ = mir_eval.transcription.precision_recall_f1_overlap(
        truth_intervals, truth_pitches, output_intervals, output_pitches,
        onset_tolerance=ONSET_TOLERANCE_SECONDS, offset_ratio=None,  # onsets + pitch only
    )
    report = (
        f"\n{category}/{truth_path.stem} [{separation}]: precision {precision:.2f}  recall {recall:.2f}  F1 {f1:.2f}  "
        f"notes {len(output_pitches)} vs {len(truth_pitches)} true  "
        f"re-hits {_rehits(output_intervals, output_pitches)} vs {_rehits(truth_intervals, truth_pitches)} true"
    )
    if truth_path.suffix not in SCORE_SUFFIXES:
        print(report + "  (MIDI truth: beat and notation not checked)")
        assert f1 >= MIN_ONSET_F1[category]
        return

    # our MIDI has a tempo change per detected beat, so its beat grid is our beats
    beat_f = _beat_f_measure(pretty_midi.PrettyMIDI(str(truth_midi)).get_beats(), pretty_midi.PrettyMIDI(str(output_midi)).get_beats())
    matches = mir_eval.transcription.match_notes(
        truth_intervals, truth_pitches, output_intervals, output_pitches,
        onset_tolerance=ONSET_TOLERANCE_SECONDS, offset_ratio=None,
    )
    truth_index, output_index = (np.array(index, dtype=int) for index in zip(*matches)) if matches else ([], [])
    notation = _notation_accuracy(truth_quarters[truth_index], output_quarters[output_index]) if matches else 0.0
    print(report + f"  beat F {beat_f:.2f}  notation {notation:.2f}")
    assert f1 >= MIN_ONSET_F1[category]
    assert beat_f >= MIN_BEAT_F[category]
    assert notation >= MIN_NOTATION[category]
