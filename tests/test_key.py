import numpy as np

from ensheet.pipeline import apply_key, quantize

STEADY_60_BPM = np.arange(0.0, 20.0)  # 1 second = 1 beat


def test_apply_key_detects_flat_key_and_respells():
    # E-flat major scale, one note per second at bpm 60, plus a long tonic triad
    scale = [63, 65, 67, 68, 70, 72, 74, 75]
    notes = [(index, index + 1, pitch, 0.8) for index, pitch in enumerate(scale)]
    notes += [(8, 12, pitch, 0.8) for pitch in (63, 67, 70)]
    score = quantize(notes, STEADY_60_BPM)
    detected = apply_key(score)

    assert detected.sharps == -3
    names = {pitch.name for pitch in score.flatten().pitches}
    assert "E-" in names and "A-" in names and "B-" in names
    assert not any("#" in name for name in names)
    assert [pitch.midi for pitch in score.parts[0].flatten().pitches][:8] == scale  # sounding pitches unchanged
    assert all(part.flatten().getElementsByClass("Key") for part in score.parts)


def test_apply_key_empty_score():
    assert apply_key(quantize([], STEADY_60_BPM)) is None


def test_apply_key_prefers_fewer_accidentals():
    # D-flat major (5 flats) must not come out as C# major (7 sharps)
    scale = [61, 63, 65, 66, 68, 70, 72, 73]
    notes = [(index, index + 1, pitch, 0.8) for index, pitch in enumerate(scale)]
    notes += [(8, 12, pitch, 0.8) for pitch in (61, 65, 68)]
    score = quantize(notes, STEADY_60_BPM)
    detected = apply_key(score)

    assert detected.sharps == -5 and detected.tonic.name == "D-"
    assert {pitch.name for pitch in score.flatten().pitches} <= {"D-", "E-", "F", "G-", "A-", "B-", "C"}
