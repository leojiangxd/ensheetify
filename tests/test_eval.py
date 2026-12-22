import json
from pathlib import Path

import numpy as np
import pytest
import pretty_midi
from music21 import meter, note, stream

from ensheet.render import quantize, write_tempo_map
from eval import ablate, fetch
from eval.fetch_swd import measures_to_quarters
from eval.align import HOP, SAMPLE_RATE, SMOOTH_SECONDS, quality, warp_pairs
from eval.metrics import PipelineOutput, chords_from_notes, playable_pct, score
from eval.report import song_changes
from eval.rubato import TEMPO_SWING, tempo_warp
from eval.truth import Truth, load_arrangement, load_midi, skyline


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
    beats = PipelineOutput(midi_path).beats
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
    assert np.allclose(PipelineOutput(midi_path).downbeats, beat_times[1:-1:3], atol=0.005)  # bars at beats 1, 4, 7, 10


@pytest.mark.parametrize("first_beat", [-0.3, -0.7, -0.98])
def test_output_downbeats_survive_a_first_note_clipped_at_zero(tmp_path, first_beat):
    beat_times = np.arange(first_beat, 12 + first_beat)  # beat 0 before 0 s: write_tempo_map clamps its note to tick 0
    notes = [(max(start, 0.0), start + 0.4, 72, 0.7) for start in beat_times[:9]]
    notes.append((beat_times[9], beat_times[11], 72, 0.7))  # tied over the bar at beat 10: one MIDI note, two in the score
    score = quantize(notes, beat_times, bar_beats=3, pickup_beats=1)
    score.write("musicxml", fp=tmp_path / "t.musicxml")
    midi_path = Path(score.write("midi", fp=tmp_path / "t.mid"))
    write_tempo_map(midi_path, beat_times, float(score.highestTime))
    assert np.allclose(PipelineOutput(midi_path).downbeats, beat_times[1:-1:3], atol=0.005)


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


def test_playable_counts_bars_with_a_chord_no_hand_can_play(tmp_path):
    midi = pretty_midi.PrettyMIDI()  # 120 bpm: a 4/4 bar is 2 s
    right, left = pretty_midi.Instrument(0), pretty_midi.Instrument(0)
    right.notes = [pretty_midi.Note(80, pitch, 0.0, 1.0) for pitch in (60, 64, 67)]  # bar 1: a triad
    right.notes += [pretty_midi.Note(80, pitch, 2.0, 3.0) for pitch in (60, 79)]  # bar 2: a 12th apart
    left.notes = [pretty_midi.Note(80, pitch, 2.0, 3.0) for pitch in (36, 43)] + [pretty_midi.Note(80, 40, 4.0, 5.0)]
    midi.instruments = [right, left]
    midi.write(str(tmp_path / "t.mid"))
    assert playable_pct(PipelineOutput(tmp_path / "t.mid")) == pytest.approx(2 / 3)


def test_song_changes_counts_songs_not_means():
    baseline = {"a": {"onset_f1": 0.5, "beat_f": None, "category": "real"}, "b": {"onset_f1": 0.5, "category": "pop"}}
    songs = {"a": {"onset_f1": 0.7, "beat_f": 0.9, "category": "real"}, "b": {"onset_f1": 0.495, "category": "pop"},
             "c": {"onset_f1": 0.1, "category": "pop"}}  # c is new: not compared
    changes = song_changes(songs, baseline)
    assert changes["all"]["onset_f1"] == (1, 0) and changes["pop"]["onset_f1"] == (0, 0)
    assert changes["real"]["beat_f"] == (0, 0)


def test_warp_pairs_recover_offset_and_tempo():
    rng = np.random.default_rng(0)
    midi_chroma = np.repeat(rng.random((12, 600)), 5, axis=1)  # 3000 frames (140 s) of 5-frame "chords"
    frames = np.arange(int(3000 * 1.02))
    audio_chroma = np.hstack([np.full((12, 20), 0.01), midi_chroma[:, np.minimum((frames / 1.02).astype(int), 2999)]])
    pairs = warp_pairs(midi_chroma, audio_chroma)
    frame_seconds = HOP / SAMPLE_RATE
    half_window = SMOOTH_SECONDS / 2  # near the ends the window is cut off and leans inwards
    middle = (pairs[:, 0] > half_window) & (pairs[:, 0] < 3000 * frame_seconds - half_window)
    assert middle.sum() >= 10
    assert np.allclose(pairs[middle, 1], 20 * frame_seconds + 1.02 * pairs[middle, 0], atol=2 * frame_seconds)
    assert quality(midi_chroma, audio_chroma, pairs) > 0.9


def test_arrangement_truth_scores_melody_beats_and_chords_but_not_every_note(tmp_path):
    song = tmp_path / "sung" / "private" / "song"
    song.mkdir(parents=True)
    midi = pretty_midi.PrettyMIDI()
    melody, piano = pretty_midi.Instrument(0, name="MELODY"), pretty_midi.Instrument(0, name="PIANO")
    melody.notes = [pretty_midi.Note(80, 72, beat, beat + 0.4) for beat in np.arange(0.0, 4.0, 0.5)]
    piano.notes = [pretty_midi.Note(80, 48, 0.0, 4.0)]
    midi.instruments = [melody, piano]
    midi.write(str(song / "truth.mid"))
    midi.write(str(tmp_path / "ours.mid"))
    (song / "beat_midi.txt").write_text("".join(f"{beat} {beat % 1 == 0:d} {beat % 2 == 0:d}\n" for beat in np.arange(0.0, 4.0, 0.5)))
    (song / "chord_midi.txt").write_text("0.0\t2.0\tC:maj\n2.0\t4.0\tC:weird\n")
    (song / "meta.json").write_text(json.dumps({"melody_part": "MELODY", "arrangement": True}))
    (song / "alignment.json").write_text(json.dumps({"quality": 0.9, "midi_to_audio_seconds": [[0.0, 1.0], [10.0, 11.0]]}))
    truth = load_arrangement(song)
    assert truth.name == "sung/song" and truth.intervals[0, 0] == 1.0 and truth.melody.sum() == 8
    assert truth.beats.tolist() == [1.0 + b for b in np.arange(0.0, 4.0, 0.5)] and truth.downbeats.tolist() == [1.0, 3.0]
    assert [label for _, _, label in truth.chords] == ["C:maj", "X"]
    result = score(truth, tmp_path / "ours.mid")
    assert result["onset_f1"] is None and result["melody_f1"] is not None


def test_ablation_with_truth_notes_drops_the_melody_we_heard(monkeypatch, tmp_path):
    from ensheet import analyze, ingest, render

    heard = analyze.Analysis([(0.0, 1.0, 60, 0.5)], np.arange(5.0), np.array([0.0]), {"vocals": []}, [(0.0, 1.0, 61, 0.5)])
    rendered = []
    monkeypatch.setattr(ingest, "decode", lambda audio, out_dir: audio)
    monkeypatch.setattr(analyze, "analyze", lambda *args, **kwargs: heard)
    monkeypatch.setattr(render, "render", lambda analysis, *args, **kwargs: rendered.append(analysis) or [tmp_path / "song.mid"])
    monkeypatch.setattr(ablate, "rounded_scores", lambda truth, midi_path: dict.fromkeys(ablate.COLUMNS))
    truth = Truth("pop/song", "pop", tmp_path / "audio.wav", np.array([[0.0, 1.0]]), np.array([72]), None, np.array([True]),
                  np.arange(5.0), np.array([0.0]), None)
    ablate.ablate(truth, "htdemucs", arrange=True)
    melodies = {cell: analysis.melody for cell, analysis in zip(ablate.CELLS, rendered)}
    assert {cell for cell, melody in melodies.items() if melody is None} == {cell for cell, oracles in ablate.CELLS.items() if oracles[2]}


def test_interrupted_download_is_not_taken_for_the_archive(monkeypatch, tmp_path):
    def interrupted(url, path):
        path.write_bytes(b"half")
        raise ConnectionError

    monkeypatch.setattr(fetch, "DOWNLOADS", tmp_path)
    monkeypatch.setattr(fetch.urllib.request, "urlretrieve", interrupted)
    with pytest.raises(ConnectionError):
        fetch.download("https://example.com/a.zip", "a.zip", "1 MB")
    assert not (tmp_path / "a.zip").exists()
