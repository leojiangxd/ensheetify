"""Rule-based piano arrangement: the melody in the right hand, bass and chord tones in the left.

Notes come per stem, one instrument group that Demucs separated from the mix (vocals, bass, other), or as one
"mix" list without separation. A pitch class is a note name regardless of octave (every C is pitch class 0, every
C# 1, ... B 11), i.e. the MIDI pitch % 12.
"""
from bisect import bisect_right

import numpy as np

from ensheet.separate import STEM_DUPLICATE_SECONDS, drop_stem_duplicates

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


def arrange_for_piano(notes_by_stem, beat_times, bar_beats: int = 4, pickup_beats: int = 0, melody_notes=None):
    """Return (right-hand melody, left-hand accompaniment) note events for a playable piano part.

    Right hand: one melody line, from melody_notes (the vocals' pitch track) or else the vocals stem's notes when
    there are enough of them, else the top of everything heard. Left hand, per beat: the bass note (bass stem, else
    the low notes) and up to CHORD_TONES pitch classes (note names regardless of octave) that sound most in that
    beat, placed within a 10th above it; held while the beat's chord repeats, struck again each bar (bar_beats long,
    the first full one pickup_beats in). Drums are not in notes_by_stem (separate leaves them out).
    """
    beat_times = np.asarray(beat_times, dtype=float)
    all_notes = drop_stem_duplicates(list(notes_by_stem.values()))
    sung = melody_notes if melody_notes is not None else notes_by_stem.get("vocals", [])
    melody = _melody_line(sung if len(sung) >= MELODY_NOTES_PER_BEAT * len(beat_times) else all_notes)
    bass_notes = notes_by_stem.get("bass") or [n for n in all_notes if n[2] <= MIX_BASS_HIGHEST_PITCH]
    return melody, _left_hand(bass_notes, all_notes, beat_times, bar_beats, pickup_beats)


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
    return [(start, end, _fold_octaves(pitch, middle) + shift, amplitude) for start, end, pitch, amplitude in line]


def _fold_octaves(pitch: int, middle: float) -> int:
    """Move pitch by octaves until it is within MELODY_SPAN of middle."""
    while pitch > middle + MELODY_SPAN:
        pitch -= 12
    while pitch < middle - MELODY_SPAN:
        pitch += 12
    return pitch


def _weights_per_beat(notes, beat_times: list[float]) -> list[dict[int, float]]:
    """For each beat, pitch -> amplitude x seconds sounding in it."""
    weights_per_beat = [{} for _ in beat_times[:-1]]
    for note_start, note_end, pitch, amplitude in notes:
        first_beat = max(bisect_right(beat_times, note_start) - 1, 0)
        for beat in range(first_beat, len(weights_per_beat)):
            if beat_times[beat] >= note_end:
                break
            overlap = min(note_end, beat_times[beat + 1]) - max(note_start, beat_times[beat])
            if overlap > 0:
                weights = weights_per_beat[beat]
                weights[pitch] = weights.get(pitch, 0.0) + amplitude * overlap
    return weights_per_beat


def _left_hand(bass_notes, harmony_notes, beat_times: np.ndarray, bar_beats: int, pickup_beats: int):
    voicings = []
    beat_seconds = beat_times.tolist()
    for harmony, bass in zip(_weights_per_beat(harmony_notes, beat_seconds), _weights_per_beat(bass_notes, beat_seconds)):
        chroma = np.zeros(12)  # how much each pitch class sounds in this beat: the beat's harmony, octaves folded
        for pitch, weight in harmony.items():
            chroma[pitch % 12] += weight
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
        # each tone goes just above the bass, or an octave higher when that is only 1-2 semitones up, where a low
        # second sounds muddy; the chord stays within a 10th
        pitches = [bass] + sorted(bass + (pitch_class - bass) % 12 + (12 if (pitch_class - bass) % 12 < 3 else 0) for pitch_class in tones)
        start, end = beat_times[index], beat_times[index + 1]
        # the previous chord is held over this beat when it repeats, unless this beat starts a bar
        held = events and (index - pickup_beats) % bar_beats and abs(events[-1][0][1] - start) < 1e-9 and [e[2] for e in events[-1]] == pitches
        if held:
            events[-1] = [(held_start, end, pitch, amplitude) for held_start, _, pitch, amplitude in events[-1]]
        else:
            events.append([(start, end, pitch, ARRANGED_AMPLITUDE[False]) for pitch in pitches])
    return [event for chord_events in events for event in chord_events]
