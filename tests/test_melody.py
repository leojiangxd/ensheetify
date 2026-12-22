import numpy as np

from ensheet.analyze import correct_sung_pitches
from ensheet.arrange import arrange_for_piano

HOP_SECONDS = 0.01
STEADY_60_BPM = np.arange(0.0, 20.0)  # 1 second = 1 beat


def pitch_track(segments):
    """Frame times and MIDI pitches from (seconds, pitch or None where nobody sings) segments."""
    pitches = np.concatenate([
        np.full(int(round(seconds / HOP_SECONDS)), np.nan if pitch is None else float(pitch)) for seconds, pitch in segments
    ])
    return np.arange(len(pitches)) * HOP_SECONDS, pitches


def test_sung_notes_keep_their_timing_and_take_the_tracked_pitch():
    # basic-pitch heard an octave-and-a-bit too high and a neighbouring semitone; the tracker hears 60 then 64 with vibrato
    frame_times, pitches = pitch_track([(0.5, 60), (0.5, 64)])
    pitches[50:] += 0.4 * np.sin(2 * np.pi * 5.5 * frame_times[50:])
    vocals_notes = [(0.02, 0.48, 73, 0.7), (0.51, 0.97, 65, 0.6)]

    assert correct_sung_pitches(vocals_notes, frame_times, pitches) == [(0.02, 0.48, 60, 0.7), (0.51, 0.97, 64, 0.6)]


def test_notes_where_nobody_sings_are_dropped():
    # the second note lies over silence in the vocals' pitch track: accompaniment leaked into the vocals stem
    frame_times, pitches = pitch_track([(0.5, 67), (0.5, None), (0.5, 69)])
    vocals_notes = [(0.0, 0.5, 67, 0.8), (0.55, 0.95, 48, 0.3), (1.0, 1.5, 69, 0.8)]

    assert [pitch for _, _, pitch, _ in correct_sung_pitches(vocals_notes, frame_times, pitches)] == [67, 69]


def test_no_vocals_notes_or_no_frames():
    frame_times, pitches = pitch_track([(1.0, 60)])
    assert correct_sung_pitches([], frame_times, pitches) == []
    assert correct_sung_pitches([(0.0, 0.5, 60, 0.8)], np.array([]), np.array([])) == []


def stems_with_vocals():
    vocals = [(beat, beat + 0.4, (60, 62, 64)[beat % 3], 0.8) for beat in range(20)]
    bass = [(beat, beat + 1.0, 36, 0.8) for beat in range(20)]
    return {"vocals": vocals, "bass": bass}


def test_arrangement_melody_follows_melody_notes():
    melody_notes = [(beat + 0.5, beat + 0.9, (65, 67, 69)[beat % 3], 0.8) for beat in range(20)]
    right_hand, left_hand = arrange_for_piano(stems_with_vocals(), STEADY_60_BPM, melody_notes=melody_notes)

    assert [pitch % 12 for _, _, pitch, _ in right_hand] == [pitch % 12 for _, _, pitch, _ in melody_notes]
    assert np.allclose([start for start, _, _, _ in right_hand], [start for start, _, _, _ in melody_notes])
    assert left_hand


def test_arrangement_without_melody_notes_uses_vocals():
    stems = stems_with_vocals()
    right_hand, _ = arrange_for_piano(stems, STEADY_60_BPM)

    assert [pitch % 12 for _, _, pitch, _ in right_hand] == [pitch % 12 for _, _, pitch, _ in stems["vocals"]]
    assert np.allclose([start for start, _, _, _ in right_hand], [start for start, _, _, _ in stems["vocals"]])


def test_cached_analysis_returns_the_same_melody_without_rerunning(monkeypatch, tmp_path):
    from ensheet import analyze

    wav_path = tmp_path / "decoded.wav"
    wav_path.write_bytes(b"same audio")
    stem_paths = [tmp_path / "vocals.wav", tmp_path / "bass.wav"]
    separated, pitch_tracked = [], []
    monkeypatch.setattr(analyze, "separate", lambda audio_path, model_name, out_dir: separated.append(model_name) or stem_paths)
    monkeypatch.setattr(analyze, "transcribe", lambda path: [(0.0, 0.5, 60 if path.stem == "vocals" else 36, 0.8)])
    monkeypatch.setattr(analyze, "estimate_beats", lambda path: (np.arange(0.0, 4.0), np.array([0.0])))
    monkeypatch.setattr(analyze, "track_vocal_pitch", lambda path: pitch_tracked.append(path) or pitch_track([(0.5, 62)]))

    first, second = (analyze.cached_analyze(wav_path, tmp_path / "cache", "htdemucs") for _ in range(2))

    assert len(separated) == len(pitch_tracked) == 1
    assert first.melody and second.melody == first.melody
    assert second.stems == first.stems and second.notes == first.notes
    assert np.array_equal(second.beats, first.beats) and np.array_equal(second.downbeats, first.downbeats)
