"""Analyze: what the pipeline hears in the audio: notes per stem (an instrument group split out by ensheet.separate),
beats and downbeats (the first beat of each bar). Cached per song since it is most of a job's time and the same for
every level."""
import functools
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ensheet.separate import VOCALS_MODEL, heard_notes, separate

# a note is a re-trigger of a still-ringing note (basic-pitch splitting a decaying note) when the same pitch
# ended at most RETRIGGER_MAX_GAP_SECONDS before it and it is quieter than RETRIGGER_AMPLITUDE_RATIO x that note;
# real repeated keys come back about as loud (measured on a rendered Bach Prelude in C: median 1.09x vs 0.81x)
RETRIGGER_MAX_GAP_SECONDS = 0.05
RETRIGGER_AMPLITUDE_RATIO = 0.9
# beats closer than this x the median gap are checked for an extra beat (see drop_double_beats)
CLOSE_BEATS_GAP = 0.6
BEAT_CHECKPOINT = "final0"  # which of beat_this's trained weight files to load; part of the cache key
ANALYSIS_VERSION = 5  # bump when analyze's output changes for the same audio and models, so cached results are redone
# The sung melody comes from a pitch tracker on the vocals stem: the pitch heard in each short frame, or none where
# nobody sings. Range C2-C6 covers bass to soprano; a wider one lets breaths and hiss pass as very high or low notes.
MELODY_LOWEST_PITCH_NAME, MELODY_HIGHEST_PITCH_NAME = "C2", "C6"
MELODY_SAMPLE_RATE = 16000  # the rate torchcrepe's model was trained at
MELODY_HOP_SAMPLES = 160  # one pitch every 10 ms
# torchcrepe's "full" model took 298 s on a 200 s vocals stem on CPU, three times Demucs; "tiny" took 16 s
MELODY_MODEL = "tiny"
# Frames whose periodicity (how clearly one pitch repeats, 0-1) is below this are unvoiced; torchcrepe's README value
VOICED_PERIODICITY = 0.21
# a vocals-stem note counts as sung when the pitch tracker hears a voice in at least this share of its frames
MIN_SUNG_SHARE = 0.5


@dataclass
class Analysis:
    """What the pipeline hears in the audio, before any level-specific choice: notes and beats."""
    notes: list[tuple[float, float, int, float]]  # (start s, end s, MIDI pitch, amplitude 0-1)
    beats: np.ndarray  # seconds, as tracked (render extends and aligns them)
    downbeats: np.ndarray  # seconds, each one of the beats
    stems: dict[str, list] | None = None  # notes per separated stem, for arrange_for_piano; None: the mix only
    melody: list | None = None  # the sung line from the vocals stem's pitch track; None without separation


def cached_analyze(wav_path: Path, cache_dir: Path, separation: str | None = None,
                   source_path: Path | None = None) -> Analysis:
    """analyze, reusing the result for the same decoded audio and models: the same song at another level skips
    transcription and beat tracking, most of a job's time."""
    from importlib.metadata import version

    cache_key = f"v{ANALYSIS_VERSION}-basic-pitch-{version('basic-pitch')}-beat-this-{version('beat-this')}-{BEAT_CHECKPOINT}"
    if separation:
        cache_key += f"-demucs-{version('demucs')}-{separation}-torchcrepe-{version('torchcrepe')}-{MELODY_MODEL}"
    if separation == "htdemucs_roformer":
        cache_key += f"-audio-separator-{version('audio-separator')}-{VOCALS_MODEL}"
    cache_path = cache_dir / hashlib.sha256(wav_path.read_bytes()).hexdigest() / f"{cache_key}.json"
    if cache_path.is_file():
        cached = json.loads(cache_path.read_text())
        stems = {name: [tuple(note_event) for note_event in notes] for name, notes in cached["stems"].items()}
        melody = None if cached["melody"] is None else [tuple(note_event) for note_event in cached["melody"]]
        return Analysis(heard_notes(stems) if separation else next(iter(stems.values())), np.array(cached["beats"]),
                        np.array(cached["downbeats"]), stems, melody)
    analysis = analyze(wav_path, separation=separation, source_path=source_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    # Written aside and renamed into place: another worker may read this entry while it is written, and a write cut
    # short in place would fail that song at every level from then on.
    partial_path = cache_path.with_name(f"{cache_path.name}.{os.getpid()}.tmp")
    partial_path.write_text(json.dumps({"stems": analysis.stems, "beats": analysis.beats.tolist(),
                                        "downbeats": analysis.downbeats.tolist(), "melody": analysis.melody}))
    os.replace(partial_path, cache_path)
    return analysis


def analyze(wav_path: Path, notes=None, beats=None, downbeats=None, separation: str | None = None,
            source_path: Path | None = None) -> Analysis:
    """Transcribe and track beats. Passing notes, beats or downbeats skips that stage: eval.ablate feeds in the
    truth's, to see how much of the error each stage causes. Separation splits source_path (the original, stereo)
    when given, and writes the stems next to wav_path."""
    stems = melody = None
    if notes is None:
        stem_paths = separate(source_path or wav_path, separation, wav_path.parent) if separation else [wav_path]
        stems = {path.stem: merge_retriggers(transcribe(path)) for path in stem_paths}
        notes = heard_notes(stems) if separation else stems[wav_path.stem]
        vocals_path = next((path for path in stem_paths if path.stem == "vocals"), None)
        if separation and vocals_path:
            frame_times, pitches_midi = track_vocal_pitch(vocals_path)
            melody = correct_sung_pitches(stems["vocals"], frame_times, pitches_midi)
    if beats is None or downbeats is None:
        tracked_beats, tracked_downbeats = estimate_beats(wav_path)
        beats = tracked_beats if beats is None else beats
        downbeats = tracked_downbeats if downbeats is None else downbeats
    return Analysis(list(notes), np.asarray(beats, dtype=float), np.asarray(downbeats, dtype=float), stems, melody)


def track_vocal_pitch(vocals_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Return (frame start times s, MIDI pitch per frame or NaN where nobody sings).

    torchcrepe is a network trained on recorded voices. librosa's pyin, a hand-built tracker, scored worse as the
    melody's pitch source (melody F1 0.19 vs torchcrepe's 0.23 on sung pop): it took accompaniment that Demucs left in
    the vocals stem for singing.
    """
    import librosa
    import torch
    import torchcrepe

    samples, _ = librosa.load(str(vocals_path), sr=MELODY_SAMPLE_RATE, mono=True)
    frequencies, periodicity = torchcrepe.predict(
        torch.from_numpy(samples)[None], MELODY_SAMPLE_RATE, hop_length=MELODY_HOP_SAMPLES,
        fmin=librosa.note_to_hz(MELODY_LOWEST_PITCH_NAME), fmax=librosa.note_to_hz(MELODY_HIGHEST_PITCH_NAME),
        model=MELODY_MODEL, batch_size=1024, device="cuda" if torch.cuda.is_available() else "cpu", return_periodicity=True)
    frequencies, periodicity = frequencies[0].cpu().numpy(), periodicity[0].cpu().numpy()
    pitches_midi = np.where(periodicity >= VOICED_PERIODICITY, librosa.hz_to_midi(frequencies), np.nan)
    frame_times = np.arange(len(frequencies)) * MELODY_HOP_SAMPLES / MELODY_SAMPLE_RATE
    return frame_times, pitches_midi


def correct_sung_pitches(vocals_notes, frame_times, pitches_midi) -> list[tuple[float, float, int, float]]:
    """basic-pitch's vocals notes with each pitch replaced by the pitch tracker's median over the note.

    basic-pitch alone picks wrong pitches on the vocals stem: it is built for many notes at once. Cutting the pitch
    track into notes ourselves was worse (melody F1 0.23 vs 0.27 on 6 sung songs): its note starts scattered by
    110-160 ms, so basic-pitch, which has a model output for note starts (onsets), keeps deciding where notes start and
    end. Notes the tracker hears no voice in are accompaniment that leaked into the vocals stem, and are dropped.
    """
    corrected = []
    for start, end, _, amplitude in vocals_notes:
        note_pitches = pitches_midi[(frame_times >= start) & (frame_times < end)]
        voiced_pitches = note_pitches[~np.isnan(note_pitches)]
        if len(note_pitches) and len(voiced_pitches) >= MIN_SUNG_SHARE * len(note_pitches):
            corrected.append((start, end, int(np.round(np.median(voiced_pitches))), amplitude))
    return corrected


def transcribe(wav_path: Path) -> list[tuple[float, float, int, float]]:
    """Return (start_s, end_s, midi_pitch, amplitude 0-1) note events."""
    from basic_pitch.inference import predict

    _model_output, _midi_data, note_events = predict(str(wav_path))
    return [
        (start, end, int(pitch), float(amplitude))
        for start, end, pitch, amplitude, _pitch_bends in note_events
    ]


def merge_retriggers(notes):
    """Fold re-triggers of a still-ringing note into it (see RETRIGGER_*): the held note is extended instead."""
    kept, previous_by_pitch, kept_index_by_pitch = [], {}, {}
    for start, end, pitch, amplitude in sorted(notes):
        previous = previous_by_pitch.get(pitch)
        previous_by_pitch[pitch] = (start, end, pitch, amplitude)  # compare with the previous detection, so a decaying chain folds
        if (previous and start - previous[1] <= RETRIGGER_MAX_GAP_SECONDS
                and amplitude < RETRIGGER_AMPLITUDE_RATIO * previous[3]):
            index = kept_index_by_pitch[pitch]
            held_start, held_end, _, held_amplitude = kept[index]
            kept[index] = (held_start, max(held_end, end), pitch, held_amplitude)
            continue
        kept_index_by_pitch[pitch] = len(kept)
        kept.append((start, end, pitch, amplitude))
    return kept


def estimate_beats(wav_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Return the times in seconds of every detected beat (at least two) and of the downbeats among them.

    Uses beat_this, a neural beat tracker. librosa's tracker leaned towards ~120 bpm and took three
    sixteenths as the beat in steady sixteenth runs (Bach's Prelude in C at 108 instead of 80 bpm),
    which put the whole sheet in triplets.
    """
    import soundfile

    beat_times, downbeats = _beat_tracker()(str(wav_path))
    if len(beat_times) >= 2:
        beat_times = drop_double_beats(np.asarray(beat_times, dtype=float))
        if not len(downbeats):
            return beat_times, np.array([])
        # a downbeat whose beat was dropped as a double moves to the beat kept in its place
        return beat_times, beat_times[np.unique(np.abs(beat_times[:, None] - np.asarray(downbeats)[None]).argmin(axis=0))]
    beat_length = 0.5  # no usable beats (e.g. silence): steady 120 bpm grid from the start
    beat_times = np.arange(0.0, max(soundfile.info(str(wav_path)).duration, 2 * beat_length) + beat_length, beat_length)
    return beat_times, np.array([])


def drop_double_beats(beat_times: np.ndarray) -> np.ndarray:
    """Drop beats the tracker added: of two beats closer than CLOSE_BEATS_GAP x the median gap, one is extra when the
    beats around them (previous kept, next) span only about two beats; keep the one nearest to where the beat is
    expected (previous kept beat + median gap). When they span about three, both are real and one is just misplaced.

    beat_this without its DBN post-processing (a smoothing step that needs the madmom package) sometimes reports a
    beat twice (~80 ms apart) or adds one halfway between two beats (Bach's Prelude in C, ~99 s); each extra beat
    adds a quarter to the sheet and shifts every later note. At a rest it may instead put a beat on an off-beat note half a beat late
    (Für Elise, 65 s): dropping either of that pair would lose a beat instead.
    """
    if len(beat_times) < 3:
        return beat_times
    median_gap = float(np.median(np.diff(beat_times)))
    kept = [beat_times[0]]
    for index in range(1, len(beat_times)):
        beat = beat_times[index]
        close = beat - kept[-1] < CLOSE_BEATS_GAP * median_gap
        if not close or len(kept) < 2 or index + 1 == len(beat_times):
            kept.append(beat)
            continue
        if (beat_times[index + 1] - kept[-2]) / median_gap >= 2.5:  # room for both: a misplaced beat, not an extra one
            kept.append(beat)
            continue
        expected = kept[-2] + median_gap
        if abs(beat - expected) < abs(kept[-1] - expected):
            kept[-1] = beat
    return np.array(kept)


@functools.cache
def _beat_tracker():
    """Load beat_this once per process (the API worker runs many songs); downloads its checkpoint on first use."""
    import torch
    from beat_this.inference import File2Beats

    return File2Beats(checkpoint_path=BEAT_CHECKPOINT, device="cuda" if torch.cuda.is_available() else "cpu", dbn=False)
