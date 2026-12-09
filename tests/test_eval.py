import json
from pathlib import Path

import numpy as np
import pretty_midi
from music21 import meter, note, stream

from ensheet.pipeline import quantize, write_tempo_map
from eval.fetch_swd import measures_to_quarters
from eval.metrics import Output, chords_from_notes
from eval.rubato import TEMPO_SWING, tempo_warp
from eval.truth import load_midi, skyline


def test_skyline_keeps_top_note_per_onset():
    intervals = np.array([[0.0, 1.0], [0.01, 1.0], [0.5, 1.0], [1.0, 2.0]])
    pitches = np.array([60, 67, 55, 64])
    assert skyline(intervals, pitches).tolist() == [False, True, True, True]
    assert skyline(intervals, pitches, np.array([True, False, True, True])).tolist() == [True, False, True, True]


def test_chords_from_notes():
    beats = np.array([0.0, 1.0, 2.0, 3.0])
    intervals = np.array([[0, 1], [0, 1], [0, 1], [1, 2], [1, 2], [1, 2]], dtype=float)
    pitches = np.array([60, 64, 67, 57, 60, 64])  # C major, then A minor
    assert [label for _, _, label in chords_from_notes(intervals, pitches, beats)] == ["C:maj", "A:min", "N"]


def test_output_beats_when_grid_starts_before_zero(tmp_path):
    # extend_beats_back can put beat 0 before 0 s; tick 0 is then mid-beat, and the beats must still come out right
    beat_times = np.array([-0.4, 0.6, 1.6, 2.6, 3.6, 4.6])
    notes = [(start, start + 0.4, 72, 0.7) for start in beat_times[1:-1]]
    score = quantize(notes, beat_times)
    midi_path = Path(score.write("midi", fp=tmp_path / "t.mid"))
    write_tempo_map(midi_path, beat_times, float(score.highestTime))
    beats = Output(midi_path).beats
    assert np.allclose(beats[:4], beat_times[1:5], atol=0.005)


def test_rubato_warp_is_smooth_and_bounded():
    warp = tempo_warp(60.0, np.random.default_rng(0))
    grid = np.linspace(0, 60, 6001)
    speed = np.diff(grid) / np.diff(warp(grid))  # local tempo factor
    assert warp([0.0])[0] == 0 and np.all(np.diff(warp(grid)) > 0)
    assert np.all(np.abs(speed - 1) <= TEMPO_SWING + 1e-6) and np.abs(speed - 1).max() > TEMPO_SWING / 3


def test_swd_measure_positions_with_pickup():
    part = stream.Part()
    pickup = stream.Measure(number=0)
    pickup.timeSignature = meter.TimeSignature("2/4")
    pickup.append(note.Note(quarterLength=0.5))
    part.append(pickup)
    for number in (1, 2):
        full = stream.Measure(number=number)
        full.append(note.Note(quarterLength=2))
        part.append(full)
    measures = list(part.getElementsByClass("Measure"))
    # SWD: 0.75 in a 2/4 pickup bar is a quarter of a full bar (half a quarter) before bar 1; 1.5 is halfway through bar 1
    assert measures_to_quarters(np.array([0.75, 1.0, 1.5, 2.0]), measures).tolist() == [0.0, 0.5, 1.5, 2.5]


def test_output_downbeats_skip_pickup_and_follow_the_audio(tmp_path):
    beat_times = np.arange(0.5, 12.5)  # first beat 0.5 s in: the MIDI starts with a silent lead-in
    notes = [(start, start + 0.4, 72, 0.7) for start in beat_times[:-1]]
    score = quantize(notes, beat_times, bar_beats=3, pickup_beats=1)
    score.write("musicxml", fp=tmp_path / "t.musicxml")
    midi_path = Path(score.write("midi", fp=tmp_path / "t.mid"))
    write_tempo_map(midi_path, beat_times, float(score.highestTime))
    assert np.allclose(Output(midi_path).downbeats, beat_times[1:-1:3], atol=0.005)  # bars at beats 1, 4, 7, 10


def test_midi_truth_without_melody_or_beats_leaves_them_out(tmp_path):
    song = tmp_path / "real-piano" / "private" / "song"
    song.mkdir(parents=True)
    midi = pretty_midi.PrettyMIDI()
    piano = pretty_midi.Instrument(0)
    piano.notes = [pretty_midi.Note(80, pitch, start, start + 0.5) for start, pitch in [(0.0, 60), (0.0, 64), (1.0, 67)]]
    midi.instruments.append(piano)
    midi.write(str(song / "truth.mid"))
    (song / "meta.json").write_text(json.dumps({"has_melody": False, "has_beats": False}))
    truth = load_midi(song)
    assert truth.name == "real-piano/song" and sorted(truth.pitches) == [60, 64, 67]
    assert not truth.melody.any() and len(truth.beats) == 0
