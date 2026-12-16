from fractions import Fraction
from pathlib import Path

import mido
import numpy as np
import pytest
from music21 import meter, stream, tempo

from ensheet.arrange import arrange_for_piano
from ensheet.analyze import drop_double_beats, merge_retriggers
from ensheet.render import align_beats, extend_beats_back, infer_meter, quantize, write_tempo_map
from ensheet.separate import drop_stem_duplicates, heard_notes

STEADY_60_BPM = np.arange(0.0, 20.0)  # 1 second = 1 beat


def test_quantize_snaps_and_splits_hands():
    notes = [
        (0.02, 0.48, 72, 0.8),  # RH, snaps to 0.0-0.5
        (0.51, 0.53, 64, 0.5),  # RH, too short -> min one step of its beat's division (eighths)
        (0.0, 1.97, 48, 0.6),   # LH, 0.0-2.0
        (0.0, 1.0, 43, 0.6),    # LH, same onset -> chord
    ]
    score = quantize(notes, STEADY_60_BPM)
    right_hand, left_hand = score.parts
    right_hand_notes = list(right_hand.flatten().notes)
    left_hand_notes = list(left_hand.flatten().notes)

    assert [(played.offset, played.quarterLength, played.pitch.midi) for played in right_hand_notes] == [(0.0, 0.5, 72), (0.5, 0.5, 64)]
    assert len(left_hand_notes) == 1 and [pitch.midi for pitch in left_hand_notes[0].pitches] == [43, 48]
    assert left_hand_notes[0].quarterLength == 2.0
    assert all(pitch.midi >= 60 for played in right_hand_notes for pitch in played.pitches)


def _onsets(score):
    return [Fraction(played.offset) for played in score.parts[0].flatten().notes]


def test_quantize_follows_rubato_and_detects_triplets_per_beat():
    # beats speed up and slow down; beats 0-2 are triplets, beat 3 sixteenths, beat 4 a single note
    beat_times = np.array([0.0, 1.0, 1.7, 2.9, 3.8, 4.6, 5.5])
    beats = np.diff(beat_times)
    jitter = [0.01, -0.015, 0.012]
    notes = []
    for beat in range(3):
        for step in range(3):
            start = beat_times[beat] + beats[beat] * step / 3 + jitter[step] * beats[beat]
            notes.append((start, start + beats[beat] / 4, 72, 0.7))
    for step in range(4):
        start = beat_times[3] + beats[3] * step / 4 + 0.01
        notes.append((start, start + beats[3] / 5, 74, 0.7))
    notes.append((beat_times[4] + 0.02, beat_times[5], 76, 0.7))

    onsets = _onsets(quantize(notes, beat_times))

    triplets = [beat + Fraction(step, 3) for beat in range(3) for step in range(3)]
    sixteenths = [3 + Fraction(step, 4) for step in range(4)]
    assert onsets == triplets + sixteenths + [Fraction(4)]
    # a fixed grid at the average tempo would have drifted: the beat-4 note is 4.62 s in, 4.62 * 6/5.5 beats ≈ 5.0


def test_align_beats_corrects_late_beat_tracker():
    # every beat time is 0.06 s late, so triplets arrive "early" at ~0.27 and ~0.6 of each beat
    beat_times = STEADY_60_BPM + 0.06
    notes = [(beat + step / 3, beat + step / 3 + 0.2, 72, 0.7) for beat in range(1, 9) for step in range(3)]
    aligned = align_beats(notes, beat_times)
    assert np.allclose(aligned, STEADY_60_BPM, atol=0.011)  # the beats move back onto the notes, so the MIDI does too
    onsets = _onsets(quantize(notes, aligned))
    assert all(onset.denominator in (1, 3) for onset in onsets) and len(set(onsets)) == len(onsets)


def test_drop_double_beats():
    steady = np.round(np.arange(0.0, 9.0, 0.6), 2)
    beats = np.sort(np.concatenate([np.setdiff1d(steady, [1.8, 3.0]), [1.74, 1.82, 2.98, 3.06]]))  # 1.8 and 3.0 reported twice
    expected = np.sort(np.concatenate([np.setdiff1d(steady, [1.8, 3.0]), [1.82, 2.98]]))  # the one nearer the expected beat
    assert np.allclose(drop_double_beats(beats), expected)
    assert np.array_equal(drop_double_beats(STEADY_60_BPM), STEADY_60_BPM)
    # a beat misplaced onto an off-beat note (half a beat late) is not a double: both beats stay
    misplaced = np.round(np.concatenate([np.arange(0.0, 3.0, 0.6), [3.3, 3.6], np.arange(4.2, 9.0, 0.6)]), 2)
    assert np.array_equal(drop_double_beats(misplaced), misplaced)
    # a beat added halfway between two real ones is dropped
    added = np.sort(np.concatenate([steady, [4.5]]))
    assert np.allclose(drop_double_beats(added), steady)


def test_merge_retriggers():
    notes = [
        (0.0, 1.0, 60, 0.8),
        (1.02, 1.8, 60, 0.6),  # quieter while C still rings: re-trigger, folded into the held note
        (1.8, 2.4, 60, 0.5),   # decaying further: folded too
        (3.0, 3.5, 60, 0.4),   # long gap: a new key press, however quiet
        (3.5, 4.0, 60, 0.4),   # right after, as loud: a real repeated key
        (0.5, 1.0, 64, 0.7),   # other pitches untouched
    ]
    assert merge_retriggers(notes) == [
        (0.0, 2.4, 60, 0.8), (0.5, 1.0, 64, 0.7), (3.0, 3.5, 60, 0.4), (3.5, 4.0, 60, 0.4),
    ]


def test_heard_notes_drop_quiet_notes_only_from_accompaniment_stems():
    def quiet(start):
        return (start, start + 0.5, 60, 0.3)
    loud = (4.0, 5.0, 62, 0.6)
    heard = heard_notes({"other": [quiet(0.0), loud], "guitar": [quiet(1.0)], "bass": [quiet(2.0)], "vocals": [quiet(3.0)]})
    assert heard == [quiet(2.0), quiet(3.0), loud]


def test_drop_stem_duplicates():
    bass = [(0.0, 1.0, 40, 0.9), (1.0, 2.0, 43, 0.8)]
    other = [(0.02, 0.5, 40, 0.3), (1.0, 1.5, 64, 0.7), (1.5, 2.0, 40, 0.5)]  # leaked bass at 0.02, real notes after
    assert drop_stem_duplicates([bass, other]) == [(0.0, 1.0, 40, 0.9), (1.0, 1.5, 64, 0.7), (1.0, 2.0, 43, 0.8), (1.5, 2.0, 40, 0.5)]
    assert drop_stem_duplicates([other]) is other


def test_quantize_no_tuplets():
    notes = [(beat + step / 3, beat + step / 3 + 0.2, 72, 0.7) for beat in range(4) for step in range(3)]
    onsets = _onsets(quantize(notes, STEADY_60_BPM, tuplets=False))
    assert all(onset.denominator in (1, 2, 4) for onset in onsets)


def test_sheet_has_single_tempo_and_midi_follows_beats(tmp_path):
    beat_times = np.array([0.0, 1.0, 1.5, 2.5, 3.0])  # 60, 120, 60, 120 bpm
    notes = [(start, start + 0.4, 72, 0.7) for start in beat_times[:-1]]
    score = quantize(notes, beat_times)
    assert len(list(score.recurse().getElementsByClass(tempo.MetronomeMark))) == 1
    musicxml = Path(score.write("musicxml", fp=tmp_path / "t.musicxml")).read_text()
    assert "<per-minute>" in musicxml  # the sheet shows its tempo
    assert [Fraction(played.offset) for played in score.parts[0].flatten().notes] == [0, 1, 2, 3]

    midi_path = Path(score.write("midi", fp=tmp_path / "t.mid"))
    write_tempo_map(midi_path, beat_times, float(score.highestTime))
    midi = mido.MidiFile(str(midi_path))
    tempos = [message.tempo for track in midi.tracks for message in track if message.type == "set_tempo"]
    assert tempos == [1_000_000, 500_000, 1_000_000, 500_000]
    note_on_seconds, now = [], 0.0
    for message in midi:  # iterating a MidiFile yields delta times in seconds, tempo map applied
        now += message.time
        if message.type == "note_on" and message.velocity:
            note_on_seconds.append(round(now, 3))
    assert note_on_seconds == list(beat_times[:-1])


@pytest.mark.parametrize("first_beat", [0.7, -0.3, 20.0, 2.4e-17])  # after 0 s, before 0 s (extended back), past one MIDI tempo's max, ~0 float dust
def test_midi_starts_at_audio_time_zero(tmp_path, first_beat):
    beat_times = np.array([0.0, 1.0, 1.5, 2.5, 3.0]) + first_beat
    notes = [(start, start + 0.4, 72, 0.7) for start in beat_times[1:-1]]
    score = quantize(notes, beat_times)
    midi_path = Path(score.write("midi", fp=tmp_path / "t.mid"))
    write_tempo_map(midi_path, beat_times, float(score.highestTime))
    note_on_seconds, now = [], 0.0
    for message in mido.MidiFile(str(midi_path)):
        now += message.time
        if message.type == "note_on" and message.velocity:
            note_on_seconds.append(now)
    assert np.allclose(note_on_seconds, beat_times[1:-1], atol=0.005)


def test_extend_beats_back_covers_intro():
    beat_times = np.array([17.0, 18.0, 19.0, 20.1, 20.9])  # median spacing 1.0
    extended = extend_beats_back(beat_times, first_note_seconds=0.3)
    assert extended[0] <= 0.3 < extended[1] and np.allclose(np.diff(extended[:18]), 1.0)
    assert np.array_equal(extended[-5:], beat_times)
    assert extend_beats_back(beat_times, first_note_seconds=17.5) is beat_times


def test_arrange_for_piano():
    beats = np.arange(0.0, 9.0)  # 60 bpm, two bars
    vocals = [(0.0, 2.0, 52, 0.7), (0.02, 1.0, 64, 0.2), (2.0, 3.0, 55, 0.7), (3.0, 4.0, 91, 0.7), (4.0, 8.0, 57, 0.7)]  # 0.02: a quiet overtone; 91: two octaves too high
    bass = [(0.0, 4.0, 48, 0.8), (4.0, 8.0, 45, 0.8)]  # C, then A
    other = [(0.0, 4.0, pitch, 0.5) for pitch in (60, 64, 67)] + [(4.0, 8.0, pitch, 0.5) for pitch in (57, 60, 64)]
    stems = {"vocals": vocals, "bass": bass, "other": other}
    melody, left = arrange_for_piano(stems, beats)
    # one line, the loud notes, moved up an octave to sit near C5
    assert [(start, end, pitch) for start, end, pitch, _ in melody] == [(0.0, 2.0, 64), (2.0, 3.0, 67), (3.0, 4.0, 91 - 24 + 12), (4.0, 8.0, 69)]
    # C major held through bar 1 (bass in C2-B2, E and G above), A minor for bar 2; at most 3 notes within a 10th
    chords = {}
    for start, end, pitch, _ in left:
        chords.setdefault((start, end), []).append(pitch)
    assert chords == {(0.0, 4.0): [36, 40, 43], (4.0, 8.0): [45, 48, 52]}
    hands = [hand.flatten().notes for hand in quantize(melody + left, beats, right_hand=[True] * len(melody) + [False] * len(left)).parts]
    assert [[element.pitches[0].midi for element in hand] for hand in hands] == [[64, 67, 79, 69], [36, 45]]
    # without stems the melody is the top of everything and the bass the low notes
    melody, left = arrange_for_piano({"mix": sorted(bass + other + [(0.0, 4.0, 72, 0.7), (4.0, 8.0, 76, 0.7)])}, beats)
    assert [pitch for _, _, pitch, _ in melody] == [72, 76] and min(pitch for _, _, pitch, _ in left) == 36


def test_three_four_from_downbeats():
    downbeats = STEADY_60_BPM[::3]
    assert infer_meter(downbeats, STEADY_60_BPM) == (3, 0)
    notes = [(beat, beat + 0.9, 72, 0.7) for beat in range(9)]
    right_hand = quantize(notes, STEADY_60_BPM, bar_beats=3).parts[0]
    assert right_hand.recurse().getElementsByClass(meter.TimeSignature).first().ratioString == "3/4"
    bars = list(right_hand.getElementsByClass(stream.Measure))
    assert [len(bar.notes) for bar in bars] == [3, 3, 3] and [bar.offset for bar in bars] == [0, 3, 6]


def test_pickup_bar_before_first_downbeat(tmp_path):
    downbeats = STEADY_60_BPM[1::3]  # music starts one beat before the first downbeat
    assert infer_meter(downbeats, STEADY_60_BPM) == (3, 1)
    notes = [(beat, beat + 0.9, 72, 0.7) for beat in range(7)]
    score = quantize(notes, STEADY_60_BPM, bar_beats=3, pickup_beats=1)
    bars = list(score.parts[0].getElementsByClass(stream.Measure))
    assert [(bar.number, bar.offset, bar.quarterLength) for bar in bars] == [(0, 0, 1), (1, 1, 3), (2, 4, 3)]
    assert _onsets(score) == list(range(7))  # notes keep their place, so the MIDI stays in time with the audio
    left_hand_bars = list(score.parts[1].getElementsByClass(stream.Measure))  # empty hand: rests, same bar lines
    assert [bar.offset for bar in left_hand_bars[:2]] == [0, 1]


def test_meter_from_noisy_or_sparse_downbeats():
    assert infer_meter(STEADY_60_BPM[[2, 5]], STEADY_60_BPM) == (4, 0)  # too few downbeats
    noisy = np.array([1.0, 4.0, 7.0, 9.0, 10.0, 13.0, 15.0, 16.0, 19.0])  # 3/4 from beat 1, two stray downbeats
    assert infer_meter(noisy, STEADY_60_BPM) == (3, 1)
    assert infer_meter(np.array([]), STEADY_60_BPM) == (4, 0)
