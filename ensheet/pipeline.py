"""MVP pipeline: decode -> estimate beats -> transcribe -> quantize to beats -> detect key -> export."""
import functools
import hashlib
import json
import re
import subprocess
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np

from music21 import chord, clef, key, metadata, meter, note, stream, tempo

MAX_DURATION_SECONDS = 600  # README: 10-minute audio limit
SAMPLE_RATE = 22050
RIGHT_HAND_LOWEST_PITCH = 60  # middle C: >= goes to right hand
SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT_NAMES = ["C", "D-", "D", "E-", "E", "F", "G-", "G", "A-", "A", "B-", "B"]
# notes per beat the quantizer may pick -> (smallest --grid allowing it, is a tuplet, extra cost in nats per beat);
# finer divisions are already penalised by the likelihood (see _fit_divisions), tuplets a little more
BEAT_DIVISIONS = {
    1: (4, False, 0.0),   # quarter
    2: (8, False, 0.0),   # eighths
    3: (8, True, 0.5),    # eighth triplets
    4: (16, False, 0.0),  # sixteenths
    6: (16, True, 1.0),   # sixteenth sextuplets
    5: (16, True, 2.0),   # quintuplets
    8: (32, False, 0.0),  # thirty-seconds
}
TIMING_NOISE_BEATS = 0.04  # std dev of a played onset around its grid point
STRAY_NOTE_SHARE = 0.25  # share of onsets that fit no grid (late bass detections, ornaments, false notes)
DIVISION_CHANGE_COST = 5.0  # nats; changing division between neighbouring beats
MAX_BEAT_OFFSET = 0.12  # largest constant beat-tracker offset searched, in beats; under half a sixteenth so the search can't shift notes onto the neighbouring grid point
# a note is a re-trigger of a still-ringing note (basic-pitch splitting a decaying note) when the same pitch
# ended at most RETRIGGER_MAX_GAP_SECONDS before it and it is quieter than RETRIGGER_AMPLITUDE_RATIO x that note;
# real repeated keys come back about as loud (measured on a rendered Bach Prelude in C: median 1.09x vs 0.81x)
RETRIGGER_MAX_GAP_SECONDS = 0.05
RETRIGGER_AMPLITUDE_RATIO = 0.9
# beats closer than this x the median gap are checked for an extra beat (see drop_double_beats)
CLOSE_BEATS_GAP = 0.6
STEM_DUPLICATE_SECONDS = 0.05  # same pitch starting this close in two stems is one note (the onset test's window)
SEPARATION_MODELS = ("htdemucs", "htdemucs_6s")  # Demucs: 4 stems (drums, bass, other, vocals); 6 adds guitar, piano
# arranging (arrange_for_piano): right hand plays the melody, left hand a bass note and up to two chord tones per beat
MELODY_MEDIAN_PITCH = 72  # the melody moves by octaves so its middle sits near C5, clear of the left hand
MELODY_SPAN = 12  # semitones either side of the melody's middle; notes further out are octave errors, folded back in
MELODY_LOUDNESS_SHARE = 0.5  # of notes starting together, the melody is the highest at least this x the loudest
MELODY_NOTES_PER_BEAT = 0.25  # a vocals stem with fewer notes than this per beat is leakage: take the melody from the top of everything
MIX_BASS_HIGHEST_PITCH = 55  # without a bass stem, bass notes are looked for below G3
BASS_LOWEST_PITCH = 36  # left-hand bass notes are moved into C2-B2
BASS_LOUDNESS_SHARE = 0.5  # the bass note is the lowest sounding at least this x the strongest low note in the beat
CHORD_TONE_SHARE = 0.3  # a pitch class joins the left-hand chord when it sounds at least this x the beat's strongest
CHORD_TONES = 2  # besides the bass
QUIET_BEAT_SHARE = 0.1  # a beat with less sound than this x the median beat is a left-hand rest
ARRANGED_AMPLITUDE = {True: 0.8, False: 0.55}  # melody over accompaniment
BEAT_CHECKPOINT = "final0"
ANALYSIS_VERSION = 2  # bump when analyze's output changes for the same audio and models, so cached results are redone
# beat_this without its DBN (needs madmom) reports noisy downbeats: on Winterreise song 5 (3/4) only 40% of bars
# are 3 beats long. So each meter is scored by how many downbeats sit on one bar phase within windows of
# METER_WINDOW_BEATS (a dropped or added beat shifts the phase only locally): 20 of 24 Winterreise songs get a
# right meter and no duple song comes out triple, against 17 for always-4/4. Under MIN_DOWNBEATS: 4/4.
MIN_DOWNBEATS = 4
METER_WINDOW_BEATS = 12


@dataclass
class Analysis:
    """What the pipeline hears in the audio, before any level-specific choice: notes and beats."""
    notes: list[tuple[float, float, int, float]]  # (start s, end s, MIDI pitch, amplitude 0-1)
    beats: np.ndarray  # seconds, as tracked (render extends and aligns them)
    downbeats: np.ndarray  # seconds, each one of the beats
    stems: dict[str, list] | None = None  # notes per separated stem, for arrange_for_piano; None: the mix only


def run(audio_path: Path, out_dir: Path, grid_subdivision: int = 16, tuplets: bool = True,
        title: str | None = None, separation: str | None = None, arrange: bool = False,
        cache_dir: Path | None = None) -> list[Path]:
    """separation: a Demucs model from SEPARATION_MODELS to transcribe each pitched stem on its own, None for the mix.
    arrange: write a melody-and-accompaniment piano part (arrange_for_piano) instead of every note heard."""
    wav_path = decode(audio_path)
    if cache_dir:
        analysis = cached_analyze(wav_path, cache_dir, separation, audio_path)
    else:
        analysis = analyze(wav_path, separation=separation, source_path=audio_path)
    return render(analysis, out_dir, audio_path.stem, grid_subdivision, tuplets, title, arrange)


def cached_analyze(wav_path: Path, cache_dir: Path, separation: str | None = None,
                   source_path: Path | None = None) -> Analysis:
    """analyze, reusing the result for the same decoded audio and models: the same song at another level skips
    transcription and beat tracking, most of a job's time."""
    from importlib.metadata import version

    key = f"v{ANALYSIS_VERSION}-basic-pitch-{version('basic-pitch')}-beat-this-{version('beat-this')}-{BEAT_CHECKPOINT}"
    if separation:
        key += f"-demucs-{version('demucs')}-{separation}"
    path = cache_dir / hashlib.sha256(wav_path.read_bytes()).hexdigest() / f"{key}.json"
    if path.is_file():
        cached = json.loads(path.read_text())
        stems = {name: [tuple(note_event) for note_event in notes] for name, notes in cached["stems"].items()}
        return Analysis(drop_stem_duplicates(list(stems.values())), np.array(cached["beats"]),
                        np.array(cached["downbeats"]), stems)
    analysis = analyze(wav_path, separation=separation, source_path=source_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"stems": analysis.stems, "beats": analysis.beats.tolist(),
                                "downbeats": analysis.downbeats.tolist()}))
    return analysis


def analyze(wav_path: Path, notes=None, beats=None, downbeats=None, separation: str | None = None,
            source_path: Path | None = None) -> Analysis:
    """Transcribe and track beats. Passing notes, beats or downbeats skips that stage: eval.ablate feeds in the
    truth's, to see how much of the error each stage causes. Separation splits source_path (the original, stereo)
    when given."""
    stems = None
    if notes is None:
        stem_paths = separate(source_path or wav_path, separation) if separation else [wav_path]
        stems = {path.stem: merge_retriggers(transcribe(path)) for path in stem_paths}
        notes = drop_stem_duplicates(list(stems.values()))
    if beats is None or downbeats is None:
        tracked_beats, tracked_downbeats = estimate_beats(wav_path)
        beats = tracked_beats if beats is None else beats
        downbeats = tracked_downbeats if downbeats is None else downbeats
    return Analysis(list(notes), np.asarray(beats, dtype=float), np.asarray(downbeats, dtype=float), stems)


def render(analysis: Analysis, out_dir: Path, stem: str, grid_subdivision: int = 16, tuplets: bool = True,
           title: str | None = None, arrange: bool = False) -> list[Path]:
    notes = analysis.notes
    beat_times = extend_beats_back(analysis.beats, min((start for start, _, _, _ in notes), default=0.0))
    beat_times = align_beats(notes, beat_times, grid_subdivision, tuplets)
    bar_beats, pickup_beats = infer_meter(analysis.downbeats, beat_times)
    right_hand = None
    if arrange:
        melody, accompaniment = arrange_for_piano(analysis.stems or {"mix": notes}, beat_times, bar_beats, pickup_beats)
        notes, right_hand = melody + accompaniment, [True] * len(melody) + [False] * len(accompaniment)
    score = quantize(notes, beat_times, grid_subdivision, tuplets, bar_beats, pickup_beats, right_hand)
    apply_key(score)
    return export(score, out_dir, stem, beat_times, title)


def decode(audio_path: Path) -> Path:
    """Decode any ffmpeg-readable file to a mono WAV in a temp dir."""
    wav_path = Path(tempfile.mkdtemp()) / "audio.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(audio_path), "-ac", "1", "-ar", str(SAMPLE_RATE), str(wav_path)],
        check=True,
    )
    import soundfile

    if soundfile.info(str(wav_path)).duration > MAX_DURATION_SECONDS:
        raise ValueError(f"audio longer than {MAX_DURATION_SECONDS // 60} minutes")
    return wav_path


def separate(audio_path: Path, model_name: str) -> list[Path]:
    """Split the audio into Demucs stems and return a WAV per pitched stem (drums are left out).

    Beats are still tracked on the full mix: beat_this is trained on mixes and leans on the drums.
    """
    import soundfile
    import torch
    from demucs.apply import apply_model

    model = _separation_model(model_name)
    stereo_path = Path(tempfile.mkdtemp()) / "stereo.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(audio_path), "-ac", "2", "-ar", str(model.samplerate), str(stereo_path)],
        check=True,
    )
    samples, _ = soundfile.read(str(stereo_path), dtype="float32")
    mix = torch.from_numpy(samples.T)
    mean, std = mix.mean(), mix.std() + 1e-8  # Demucs expects normalised input (as its own separate command does)
    with torch.no_grad():
        sources = apply_model(model, ((mix - mean) / std)[None], device=_torch_device(), progress=False)[0] * std + mean
    stem_paths = []
    for name, source in zip(model.sources, sources):
        if name == "drums":
            continue
        stem_path = stereo_path.with_name(f"{name}.wav")
        soundfile.write(str(stem_path), source.mean(0).cpu().numpy(), model.samplerate)
        stem_paths.append(stem_path)
    return stem_paths


@functools.cache
def _separation_model(name: str):
    """Load a Demucs model once per process; downloads its weights on first use."""
    from demucs.pretrained import get_model

    if name not in SEPARATION_MODELS:
        raise ValueError(f"unknown separation model {name!r}, expected one of {SEPARATION_MODELS}")
    model = get_model(name)
    model.eval()
    return model


def _torch_device() -> str:
    import torch

    return "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"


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

    beat_this without its DBN post-processing (which needs madmom) sometimes reports a beat twice (~80 ms apart)
    or adds one halfway between two beats (Bach's Prelude in C, ~99 s); each extra beat adds a quarter to the
    sheet and shifts every later note. At a rest it may instead put a beat on an off-beat note half a beat late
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


def extend_beats_back(beat_times: np.ndarray, first_note_seconds: float) -> np.ndarray:
    """Prepend beats so the grid starts at or before the first note.

    The tracker often finds no beats in a soft intro (17 s in a Moonlight Sonata recording); without
    this, every note before the first beat would land on beat 0. Spacing: median of the first beats.
    """
    beat_length = float(np.median(np.diff(beat_times[:9])))
    missing = int(np.ceil((beat_times[0] - first_note_seconds) / beat_length - 1e-9))
    if missing <= 0:
        return beat_times
    return np.concatenate([beat_times[0] - beat_length * np.arange(missing, 0, -1), beat_times])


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


def drop_stem_duplicates(notes_per_stem):
    """Merge the stems' notes, keeping one of a pitch played at the same time in several stems: separation leaks
    some of each instrument into the others, and basic-pitch transcribes the leak too. The loudest is kept."""
    if len(notes_per_stem) == 1:
        return notes_per_stem[0]
    kept_starts_by_pitch = {}
    kept = []
    for start, end, pitch, amplitude in sorted((n for notes in notes_per_stem for n in notes), key=lambda n: -n[3]):
        starts = kept_starts_by_pitch.setdefault(pitch, [])
        if any(abs(start - other) < STEM_DUPLICATE_SECONDS for other in starts):
            continue
        starts.append(start)
        kept.append((start, end, pitch, amplitude))
    return sorted(kept)


def arrange_for_piano(notes_by_stem, beat_times, bar_beats: int = 4, pickup_beats: int = 0):
    """Return (right-hand melody, left-hand accompaniment) note events for a playable piano part.

    Right hand: one melody line, from the vocals stem when there is one with notes in it, else the top of
    everything heard. Left hand, per beat: the bass note (bass stem, else the low notes) and up to CHORD_TONES
    pitch classes that sound most in that beat, voiced within a 10th above it; held while the beat's chord
    repeats, struck again each bar (bar_beats long, the first full one pickup_beats in). Drums are not in
    notes_by_stem (separate leaves them out).
    """
    beat_times = np.asarray(beat_times, dtype=float)
    everything = drop_stem_duplicates(list(notes_by_stem.values()))
    vocals = notes_by_stem.get("vocals", [])
    melody = _melody_line(vocals if len(vocals) >= MELODY_NOTES_PER_BEAT * len(beat_times) else everything)
    bass_notes = notes_by_stem.get("bass") or [n for n in everything if n[2] <= MIX_BASS_HIGHEST_PITCH]
    return melody, _left_hand(bass_notes, everything, beat_times, bar_beats, pickup_beats)


def _melody_line(notes):
    """One note at a time: of notes starting together, the highest loud one, unless a higher melody note is
    still sounding (then it is accompaniment under the melody). Each note ends where the next starts."""
    groups = []
    for event in sorted(notes):
        if groups and event[0] - groups[-1][0][0] < STEM_DUPLICATE_SECONDS:
            groups[-1].append(event)
        else:
            groups.append([event])
    line = []
    for group in groups:
        loudest = max(amplitude for _, _, _, amplitude in group)
        start, end, pitch, _ = max((n for n in group if n[3] >= MELODY_LOUDNESS_SHARE * loudest), key=lambda n: n[2])
        if line and line[-1][1] > start and line[-1][2] > pitch:
            continue
        if line:
            line[-1] = (line[-1][0], min(line[-1][1], start), line[-1][2], line[-1][3])
        line.append((start, end, pitch, ARRANGED_AMPLITUDE[True]))
    if not line:
        return []
    middle = float(np.median([pitch for _, _, pitch, _ in line]))
    shift = 12 * round((MELODY_MEDIAN_PITCH - middle) / 12)
    return [(start, end, _fold(pitch, middle) + shift, amplitude) for start, end, pitch, amplitude in line]


def _fold(pitch: int, middle: float) -> int:
    """Move pitch by octaves until it is within MELODY_SPAN of middle."""
    while pitch > middle + MELODY_SPAN:
        pitch -= 12
    while pitch < middle - MELODY_SPAN:
        pitch += 12
    return pitch


def _beat_weights(notes, start: float, end: float) -> dict[int, float]:
    """pitch -> amplitude x seconds sounding between start and end."""
    weights = {}
    for note_start, note_end, pitch, amplitude in notes:
        overlap = min(note_end, end) - max(note_start, start)
        if overlap > 0:
            weights[pitch] = weights.get(pitch, 0.0) + amplitude * overlap
    return weights


def _left_hand(bass_notes, harmony_notes, beat_times: np.ndarray, bar_beats: int, pickup_beats: int):
    voicings = []
    for start, end in zip(beat_times[:-1], beat_times[1:]):
        chroma = np.zeros(12)
        for pitch, weight in _beat_weights(harmony_notes, start, end).items():
            chroma[pitch % 12] += weight
        bass = _beat_weights(bass_notes, start, end)
        if bass:
            strongest = max(bass.values())
            bass_class = min(pitch for pitch, weight in bass.items() if weight >= BASS_LOUDNESS_SHARE * strongest) % 12
        else:
            bass_class = int(np.argmax(chroma))
        voicings.append((chroma, bass_class))
    loudness = np.array([chroma.sum() for chroma, _ in voicings])
    quiet = loudness < QUIET_BEAT_SHARE * np.median(loudness) if len(loudness) else loudness
    events = []
    for index, ((chroma, bass_class), is_quiet) in enumerate(zip(voicings, quiet)):
        if is_quiet:
            continue
        bass = BASS_LOWEST_PITCH + (bass_class - BASS_LOWEST_PITCH) % 12
        tones = [int(pitch_class) for pitch_class in np.argsort(-chroma)
                 if pitch_class != bass_class and chroma[pitch_class] >= CHORD_TONE_SHARE * chroma.max()][:CHORD_TONES]
        pitches = [bass] + sorted(bass + (pitch_class - bass) % 12 + (12 if (pitch_class - bass) % 12 < 3 else 0) for pitch_class in tones)
        start, end = beat_times[index], beat_times[index + 1]
        held = events and (index - pickup_beats) % bar_beats and abs(events[-1][0][1] - start) < 1e-9 and [e[2] for e in events[-1]] == pitches
        if held:
            events[-1] = [(s, end, p, a) for s, _, p, a in events[-1]]
        else:
            events.append([(start, end, pitch, ARRANGED_AMPLITUDE[False]) for pitch in pitches])
    return [event for chord_events in events for event in chord_events]


def align_beats(notes, beat_times, grid_subdivision: int = 16, tuplets: bool = True) -> np.ndarray:
    """Shift the beats by the constant offset that best puts the note onsets on a grid.

    Beat trackers can place beats consistently early or late (librosa: ~50 ms on a rendered piano piece). Moving the beats themselves,
    not the notes, keeps the MIDI tempo map (built from these beats) in time with the audio.
    """
    beat_times = np.asarray(beat_times, dtype=float)
    starts = _seconds_to_beats([start for start, _, _, _ in notes], beat_times)
    offset, _divisions = _fit_divisions(starts, _allowed_divisions(grid_subdivision, tuplets),
                                        np.arange(-MAX_BEAT_OFFSET, MAX_BEAT_OFFSET + 1e-9, 0.01))
    # onsets sit at position p + offset on the new grid, so new beat k is where the old grid had k - offset
    return _beats_to_seconds(np.arange(len(beat_times)) - offset, beat_times)


def infer_meter(downbeats, beat_times) -> tuple[int, int]:
    """(beats per bar, beats before the first full bar) from the tracker's downbeats; see METER_WINDOW_BEATS.

    shortcut: only 2/4, 3/4 and 4/4; compound meters (6/8) come out as their dotted-quarter beat in 2/4 or 3/4,
    upgrade when the beat tracker can tell eighths in threes from quarters."""
    indices = np.unique(np.round(_seconds_to_beats(downbeats, beat_times)).astype(int)) if len(downbeats) else np.array([], int)
    indices = indices[indices >= 0]
    if len(indices) < MIN_DOWNBEATS:
        return 4, 0
    windows = [window for window in np.split(indices, np.searchsorted(indices, np.arange(0, indices[-1] + 1, METER_WINDOW_BEATS)))
               if len(window)]

    def agreement(bar_beats: int) -> float:  # F-measure of the downbeats against bar lines every bar_beats beats
        hits = sum(max(np.sum(window % bar_beats == phase) for phase in range(bar_beats)) for window in windows)
        precision, recall = hits / len(indices), hits * bar_beats / len(beat_times)
        return 2 * precision * recall / (precision + recall)

    bar_beats = max((4, 3, 2), key=agreement)  # a tie goes to the commoner meter
    return bar_beats, max(range(bar_beats), key=lambda phase: np.sum(indices % bar_beats == phase))


def quantize(notes, beat_times, grid_subdivision: int = 16, tuplets: bool = True, bar_beats: int = 4,
             pickup_beats: int = 0, right_hand=None) -> stream.Score:
    """Snap notes to the detected beats and split into a two-staff piano score in bar_beats/4, whose first full bar
    starts pickup_beats into the music (the beats before it form a pickup bar).

    Positions are measured between neighbouring beats, so the grid follows the performer's tempo (rubato).
    Each beat gets its own division (plain, triplet, ...; see BEAT_DIVISIONS), finest plain note value
    1/grid_subdivision. The sheet shows a single tempo: the median of the beats.
    Beats should already be aligned to the onsets (align_beats). right_hand: per note, whether the right hand
    plays it (from arrange_for_piano); by default notes from middle C up do.
    """
    beat_times = np.asarray(beat_times, dtype=float)
    starts = _seconds_to_beats([start for start, _, _, _ in notes], beat_times)
    ends = _seconds_to_beats([end for _, end, _, _ in notes], beat_times)
    _offset, divisions = _fit_divisions(starts, _allowed_divisions(grid_subdivision, tuplets), [0.0])
    starts, ends = np.maximum(starts, 0.0), np.maximum(ends, 0.0)

    def snap(position: float) -> Fraction:
        beat = int(np.floor(position))
        division = int(divisions[beat]) if beat < len(divisions) else 1
        return beat + Fraction(round((position - beat) * division), division)

    # is_right_hand -> {onset (quarters): [(release (quarters), pitch, velocity)]}
    onsets_by_hand = {True: {}, False: {}}
    for index, ((_, _, pitch, amplitude), start, end) in enumerate(zip(notes, starts, ends)):
        onset = snap(start)
        onset_beat = int(onset)
        shortest = Fraction(1, int(divisions[onset_beat]) if onset_beat < len(divisions) else 1)
        release = max(snap(end), onset + shortest)
        is_right_hand = right_hand[index] if right_hand is not None else pitch >= RIGHT_HAND_LOWEST_PITCH
        onsets_by_hand[is_right_hand].setdefault(onset, []).append((release, pitch, int(amplitude * 127)))

    score = stream.Score()
    sheet_bpm = round(60 / float(np.median(np.diff(beat_times))))
    lead = Fraction((bar_beats - pickup_beats) % bar_beats)  # notes are built this far right so bar lines fall on downbeats
    end = lead + max((release for hand in onsets_by_hand.values() for chord_notes in hand.values()
                      for release, _, _ in chord_notes), default=bar_beats)  # both hands span the same bars
    for is_right_hand in (True, False):
        part = stream.Part()
        part.insert(0, clef.TrebleClef() if is_right_hand else clef.BassClef())
        part.insert(0, meter.TimeSignature(f"{bar_beats}/4"))
        if is_right_hand:  # on a part, not the score: music21 drops score-level marks from MusicXML
            part.insert(0, tempo.MetronomeMark(number=sheet_bpm))
        hand_onsets = onsets_by_hand[is_right_hand]
        sorted_onsets = sorted(hand_onsets)
        for index, onset in enumerate(sorted_onsets):
            chord_notes = hand_onsets[onset]
            # shortcut: one voice per hand, so a chord is cut off at the next onset; upgrade with voices in step 2
            next_onset = sorted_onsets[index + 1] if index + 1 < len(sorted_onsets) else max(r for r, _, _ in chord_notes)
            duration = min(max(release for release, _, _ in chord_notes), next_onset) - onset
            pitches = sorted({pitch for _, pitch, _ in chord_notes})
            element = note.Note(pitches[0]) if len(pitches) == 1 else chord.Chord(pitches)
            element.quarterLength = duration
            element.volume.velocity = max(velocity for _, _, velocity in chord_notes)
            part.insert(onset + lead, element)
        part.makeRests(refStreamOrTimeRange=[0, end], fillGaps=True, inPlace=True)
        part.makeMeasures(inPlace=True)
        part.makeTies(inPlace=True)
        _make_pickup(part, lead)
        score.insert(0, part)
    return score


def _make_pickup(part: stream.Part, lead: Fraction) -> None:
    """Turn the first `lead` quarters of bar 1, rests that only padded the music out to a full bar, into a shorter
    pickup bar (number 0), and move every later bar back by `lead`, so notes keep the offsets the MIDI is timed by."""
    measures = list(part.getElementsByClass(stream.Measure))
    if not lead or not measures:
        return
    first = measures[0]
    for element in list(first.notesAndRests):
        if element.offset + element.quarterLength <= lead:
            first.remove(element)
        elif element.offset < lead:  # a rest running on into the pickup's music keeps that part only
            element.quarterLength = element.offset + element.quarterLength - lead
            first.setElementOffset(element, 0)
        else:
            first.setElementOffset(element, element.offset - lead)
    first.paddingLeft = float(lead)
    first.number = 0
    for measure in measures[1:]:
        part.setElementOffset(measure, measure.offset - lead)
        measure.number -= 1


def apply_key(score: stream.Score) -> key.Key | None:
    """Detect the key, add a key signature to each part and respell pitches to match it."""
    if not score.flatten().notes:
        return None
    # Krumhansl-Schmuckler: correlates the duration-weighted pitch-class histogram with each of the 24 key profiles
    detected = score.analyze("key")
    # the analysis only sees pitch classes, so its tonic spelling is arbitrary (C# major, 7 sharps, for D-flat major);
    # use the enharmonic key with fewer accidentals. At exactly 6 (F#/G-flat major, D#/E-flat minor) either is standard.
    if abs(detected.sharps) > 6:
        detected = key.Key(detected.tonic.getEnharmonic().name, detected.mode)
    spellings = {scale_pitch.pitchClass: scale_pitch.name for scale_pitch in detected.getScale().getPitches()}
    if detected.mode == "minor":  # raised 7th (leading tone) is spelled from the 7th letter, e.g. G# in A minor
        leading_tone = detected.tonic.transpose("-m2")
        spellings[leading_tone.pitchClass] = leading_tone.name
    chromatic_names = FLAT_NAMES if detected.sharps < 0 else SHARP_NAMES
    for part in score.parts:
        part.getElementsByClass(stream.Measure).first().insert(0, key.Key(detected.tonic.name, detected.mode))
        for played_pitch in part.flatten().pitches:
            midi = played_pitch.midi
            played_pitch.name = spellings.get(played_pitch.pitchClass, chromatic_names[played_pitch.pitchClass])
            played_pitch.octave += round((midi - played_pitch.midi) / 12)  # keep sounding pitch, e.g. B#3 vs C4
    return detected



def _seconds_to_beats(seconds, beat_times: np.ndarray) -> np.ndarray:
    """Map times to fractional beat positions (beat_times[k] -> k), extrapolating at the edges."""
    seconds = np.asarray(seconds, dtype=float)
    positions = np.interp(seconds, beat_times, np.arange(len(beat_times)))
    positions = np.where(seconds < beat_times[0], (seconds - beat_times[0]) / (beat_times[1] - beat_times[0]), positions)
    last_beat_length = beat_times[-1] - beat_times[-2]
    return np.where(seconds > beat_times[-1], len(beat_times) - 1 + (seconds - beat_times[-1]) / last_beat_length, positions)


def _beats_to_seconds(positions, beat_times: np.ndarray) -> np.ndarray:
    """Inverse of _seconds_to_beats."""
    positions = np.asarray(positions, dtype=float)
    seconds = np.interp(positions, np.arange(len(beat_times)), beat_times)
    seconds = np.where(positions < 0, beat_times[0] + positions * (beat_times[1] - beat_times[0]), seconds)
    last = len(beat_times) - 1
    return np.where(positions > last, beat_times[-1] + (positions - last) * (beat_times[-1] - beat_times[-2]), seconds)


def _allowed_divisions(grid_subdivision: int, tuplets: bool) -> list[int]:
    return [division for division, (finest_grid, is_tuplet, _cost) in BEAT_DIVISIONS.items()
            if grid_subdivision >= finest_grid and (tuplets or not is_tuplet)]


def _fit_divisions(onsets: np.ndarray, allowed: list[int], offsets) -> tuple[float, np.ndarray]:
    """Pick (offset, division per beat) that best explain the onsets, offset taken from `offsets`.

    Each onset is modelled as a grid point of its beat's division plus Gaussian timing noise
    (TIMING_NOISE_BEATS), or as a stray note (STRAY_NOTE_SHARE, uniform over the beat). A finer division
    spreads its probability over more grid points, so it only wins when onsets really sit on its extra
    points, and one stray note (basic-pitch often detects bass notes a little late) is absorbed as noise.
    Tuplets carry a small extra cost, and changing division between neighbouring beats costs
    DIVISION_CHANGE_COST; the cheapest path over all beats is found by dynamic programming.
    The offset (in beats, applied to every note) corrects beat times the tracker places consistently
    early or late. Releases don't vote: basic-pitch note ends are much less precise than onsets.
    """
    if not len(onsets):
        return 0.0, np.ones(1, dtype=int)
    division_cost = np.array([BEAT_DIVISIONS[division][2] for division in allowed])
    change_cost = DIVISION_CHANGE_COST * (1 - np.eye(len(allowed)))  # [from, to]
    best = (np.inf, 0.0, None)
    for offset in offsets:
        shifted = np.maximum(onsets + offset, 0.0)
        beat_index = np.floor(shifted).astype(int)
        fraction = shifted - beat_index
        beat_count = beat_index.max() + 1
        costs = np.stack([
            np.bincount(beat_index, weights=_onset_cost(fraction, division), minlength=beat_count)
            for division in allowed
        ]) + division_cost[:, None]  # [division, beat], in nats
        # Viterbi: total[d] = cheapest cost of beats 0..k ending in division d
        total, came_from = costs[:, 0].copy(), np.zeros((beat_count, len(allowed)), dtype=int)
        for beat in range(1, beat_count):
            via = total[:, None] + change_cost
            came_from[beat] = via.argmin(axis=0)
            total = via.min(axis=0) + costs[:, beat]
        if total.min() < best[0]:
            path = [int(total.argmin())]
            for beat in range(beat_count - 1, 0, -1):
                path.append(came_from[beat][path[-1]])
            best = (total.min(), float(offset), np.asarray(allowed)[path[::-1]])
    return best[1], best[2]


def _onset_cost(fraction: np.ndarray, division: int) -> np.ndarray:
    """Negative log-likelihood of onsets at these beat fractions under a grid of `division` points."""
    distance = np.abs(fraction * division - np.round(fraction * division)) / division
    on_grid = np.exp(-0.5 * (distance / TIMING_NOISE_BEATS) ** 2) / (TIMING_NOISE_BEATS * np.sqrt(2 * np.pi) * division)
    return -np.log((1 - STRAY_NOTE_SHARE) * on_grid + STRAY_NOTE_SHARE)


def export(score: stream.Score, out_dir: Path, stem: str, beat_times=None, title: str | None = None) -> list[Path]:
    """Write .musicxml, .mid and .pdf named after `stem`; return their paths. `title` (default: stem) heads the score.

    With beat_times, the MIDI gets a tempo change per beat so it follows the performance while holding
    exactly the sheet's notes; the sheet keeps its single tempo marking.
    """
    import verovio
    from reportlab.graphics import renderPDF
    from reportlab.pdfgen import canvas
    from svglib.svglib import svg2rlg

    out_dir.mkdir(parents=True, exist_ok=True)
    score.metadata = metadata.Metadata(title=title or stem, composer="")
    musicxml_path = Path(score.write("musicxml", fp=out_dir / f"{stem}.musicxml"))
    midi_path = Path(score.write("midi", fp=out_dir / f"{stem}.mid"))
    if beat_times is not None:
        write_tempo_map(midi_path, beat_times, float(score.highestTime))
    pdf_path = out_dir / f"{stem}.pdf"

    toolkit = verovio.toolkit()
    # 10 mm on every side of A4; Verovio's default is 5 mm
    toolkit.setOptions({f"pageMargin{side}": 100 for side in ("Top", "Bottom", "Left", "Right")})
    toolkit.setOptions({"footer": "none"})
    if not toolkit.loadFile(str(musicxml_path)):
        raise RuntimeError("verovio could not load the MusicXML")
    pdf_canvas = canvas.Canvas(str(pdf_path))
    pdf_canvas.setTitle(title or stem)
    with tempfile.TemporaryDirectory() as tmp_dir:
        for page_number in range(1, toolkit.getPageCount() + 1):
            svg_path = Path(tmp_dir) / f"{page_number}.svg"
            svg_text = re.sub(MUSIC_TEXT_PATTERN, _draw_music_text, toolkit.renderToSVG(page_number), flags=re.S)
            svg_text = re.sub(r"<text [^>]*>\s*<tspan [^>]*\bx=.*?</text>", _flatten_text, svg_text, flags=re.S)
            # svglib applies px->pt twice to a nested <svg>, shrinking the score to 75%; merge the inner viewBox into the outer svg
            svg_text = re.sub(r'(<svg [^>]*?)>(\s*<desc>.*?</desc>.*?)<svg class="definition-scale"([^>]*?) (viewBox="[^"]*")>',
                              r'\1 \4>\2<g\3>', svg_text, count=1, flags=re.S)
            svg_text = svg_text[: svg_text.rindex("</svg>", 0, svg_text.rindex("</svg>"))] + "</g></svg>"
            # shortcut: Verovio's Windows build emits its page-number dash "–" as mojibake "â€“"; fix that one string,
            # upgrade if other Verovio-generated text shows up garbled
            svg_text = svg_text.replace("â€“", "–")
            svg_path.write_text(svg_text, encoding="utf-8")
            drawing = svg2rlg(str(svg_path))
            pdf_canvas.setPageSize((drawing.width, drawing.height))
            renderPDF.draw(drawing, pdf_canvas, 0, 0)
            pdf_canvas.showPage()
    pdf_canvas.save()
    return [midi_path, musicxml_path, pdf_path]


def write_tempo_map(midi_path: Path, beat_times, quarter_count: float) -> None:
    """Replace the MIDI's tempo with one set_tempo per beat: beat k lasts beat_times[k+1] - beat_times[k].

    MIDI time 0 is audio time 0, so beat 0 sounds at beat_times[0] seconds: a silent lead-in when the
    first beat is after 0 s, and the part of beat 0 before 0 s cut off when it is before (extend_beats_back).
    """
    import mido

    midi = mido.MidiFile(str(midi_path))
    beat_times = np.asarray(beat_times, dtype=float)
    ticks_per_beat = midi.ticks_per_beat
    beat_lengths = np.diff(beat_times)[: int(np.ceil(quarter_count))]
    lead_in = []
    if beat_times[0] >= 0.001:  # not float dust like 2e-17 from align_beats, which would give a tempo of 0
        quarters = int(np.ceil(beat_times[0] / 16))  # a MIDI tempo holds at most ~16.7 s per quarter
        lead_in = [(quarter * ticks_per_beat, mido.MetaMessage("set_tempo", tempo=round(beat_times[0] / quarters * 1e6)))
                   for quarter in range(quarters)]
        shift = quarters * ticks_per_beat
    else:
        shift = -round(-beat_times[0] / (beat_times[1] - beat_times[0]) * ticks_per_beat)
    for track_number, track in enumerate(midi.tracks):
        events, absolute = [], 0
        for message in track:
            absolute += message.time
            if message.type not in ("set_tempo", "end_of_track"):
                events.append((max(absolute + shift, 0), message))
        if track_number == 0:  # conductor track
            events += lead_in + [(max(beat * ticks_per_beat + shift, 0), mido.MetaMessage("set_tempo", tempo=round(length * 1e6)))
                                 for beat, length in enumerate(beat_lengths)]
        events.sort(key=lambda event: (event[0], event[1].type != "set_tempo"))
        track[:] = []
        previous = 0
        for tick, message in events:
            track.append(message.copy(time=tick - previous))
            previous = tick
        track.append(mido.MetaMessage("end_of_track", time=max(absolute + shift - previous, 0)))
    midi.save(str(midi_path))


def _flatten_text(match: re.Match) -> str:
    """Collapse Verovio's positioned, nested <tspan>s into one <text>.

    svglib ignores x/y on <tspan> (title drawn at x=0, cut off) and centres each
    tspan on its own (page header "– 2 –" drawn on top of itself).
    """
    text_element = match.group(0)
    tspans = re.findall(  # [(font_size, content)]
        r'<tspan font-size="([^"]+)">([^<]*)</tspan>', re.sub(r"<title.*?</title>", "", text_element, flags=re.S)
    )
    if not tspans:
        return text_element
    attributes = {}
    for name, value in re.findall(r'\b(x|y|text-anchor)="([^"]*)"', text_element):
        attributes.setdefault(name, value)  # first occurrence wins
    attribute_str = " ".join(f'{name}="{value}"' for name, value in attributes.items())
    text = "".join(content for _, content in tspans).strip()  # already XML-escaped by Verovio
    return f'<text {attribute_str} font-size="{tspans[0][0]}">{text}</text>'


MUSIC_TEXT_PATTERN = r'<text ([^>]*)>((?:(?!</text>).)*?font-family="Leipzig"(?:(?!</text>).)*)</text>'


def _draw_music_text(match: re.Match) -> str:
    """Draw a <text> that mixes music-font (SMuFL, Leipzig) glyphs with words, e.g. the tempo mark "♩ = 158".

    svglib has no SMuFL font, so the glyphs came out as empty boxes, and it drew every <tspan> at the text's x,
    so the pieces sat on top of each other. Each glyph becomes its outline from Verovio's own Leipzig data (as
    the noteheads already are) and each run of words its own <text>, laid out left to right.
    """
    from html import unescape

    from reportlab.pdfbase.pdfmetrics import stringWidth

    x = float(re.search(r'\bx="([^"]+)"', match.group(1)).group(1))
    y = float(re.search(r'\by="([^"]+)"', match.group(1)).group(1))
    parts = []
    for attributes, content in re.findall(r'<tspan ([^>]*font-size="[^"]+"[^>]*)>([^<]*)</tspan>', match.group(2)):
        size = float(re.search(r'font-size="([\d.]+)px"', attributes).group(1))
        if 'font-family="Leipzig"' in attributes:
            for character in unescape(content):
                outline, advance = _leipzig_glyph(character)
                parts.append(f'<g transform="translate({x:.1f},{y:.1f}) scale({size / 1000})">{outline}</g>')
                x += advance * size / 1000
            continue
        words = unescape(content)
        x += stringWidth(" ", "Times-Roman", size) * (len(words) - len(words.lstrip()))  # svglib drops leading spaces
        if words.strip():
            parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="Times" font-size="{size}px">{words.strip()}</text>')
        x += stringWidth(words.lstrip(), "Times-Roman", size)
    return "".join(parts)


@functools.cache
def _leipzig_glyph(character: str) -> tuple[str, float]:
    """(SVG outline at 1000 units per em, advance width) of a Leipzig glyph, from the data Verovio ships."""
    import verovio

    data = Path(verovio.__file__).parent / "data"
    code = f"{ord(character):04X}"
    outline = (data / "Leipzig" / f"{code}.xml").read_text()
    advance = re.search(rf'<g c="{code}"[^>]*\bh-a-x="([\d.]+)"', (data / "Leipzig.xml").read_text()).group(1)
    return outline, float(advance)
