"""Report-card metrics: how well the pipeline's output matches a Truth.

None of them compare note for note against a human arrangement: an arrangement may voice the same music
differently. They check what must survive any arrangement: the melody, the beat, the harmony, and that notes
are written where the score writes them.
"""
from collections import Counter
from pathlib import Path

import mir_eval
import numpy as np

from eval.truth import Truth, midi_notes

ONSET_TOLERANCE_SECONDS = 0.05  # mir_eval's standard onset window
NOTATION_WINDOW_QUARTERS = 8  # two bars of 4/4
CHORD_ONSET_SECONDS = 0.03  # one hand's notes starting this close together are struck as one chord
MAX_HAND_NOTES = 5
MAX_HAND_SPAN = 16  # semitones: a major 10th, a large hand's reach
PITCH_CLASSES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAJOR, MINOR = np.zeros(12), np.zeros(12)
MAJOR[[0, 4, 7]] = 1
MINOR[[0, 3, 7]] = 1


class Output:
    """The pipeline's MIDI read back: its notes, which hand plays each, its beats and the right hand's top line."""

    def __init__(self, midi_path: Path):
        import pretty_midi

        midi = pretty_midi.PrettyMIDI(str(midi_path))
        self.intervals, self.pitches, self.quarters, self.melody = midi_notes(midi)  # first part is the right hand
        pitched = [inst for inst in midi.instruments if not inst.is_drum]
        self.right_hand = np.array([inst is pitched[0] for inst in pitched for _ in inst.notes], dtype=bool)
        self.beats = _beats(midi_path, midi)
        self.downbeats = _downbeats(midi_path.with_suffix(".musicxml"), midi, self.quarters)


def _beats(midi_path: Path, midi) -> np.ndarray:
    """Beat times of a pipeline MIDI: every quarter tick in phase with its tempo changes (one per beat, see
    pipeline.write_tempo_map). get_beats counts quarters from tick 0, which is partway into beat 0 when the grid was
    extended back before 0 s; get_tempo_changes drops a change that repeats the tempo, i.e. beats of equal length."""
    import mido

    tempo_ticks = [tick for tick, message in _absolute(mido.MidiFile(str(midi_path)).tracks[0]) if message.type == "set_tempo"]
    phase = tempo_ticks[-1] % midi.resolution if tempo_ticks else 0
    last_tick = midi.time_to_tick(midi.get_end_time())
    return np.array([midi.tick_to_time(tick) for tick in range(phase, last_tick + 1, midi.resolution)])


def _downbeats(musicxml_path: Path, midi, midi_quarters: np.ndarray) -> np.ndarray:
    """Our sheet's bar lines in seconds (a pickup bar's start is not a downbeat). The MIDI has no bars, so the
    MusicXML's are moved onto the MIDI's quarter grid by the offset between the last note struck in each: not the
    first, which write_tempo_map clamps to tick 0 when beat 0 is before 0 s."""
    from music21 import converter

    if not musicxml_path.is_file() or not len(midi_quarters):
        return np.array([])
    score = converter.parse(str(musicxml_path))
    notes = score.flatten().notes
    if not notes:
        return np.array([])
    struck = [n.offset for n in notes if not (n.tie and n.tie.type in ("stop", "continue"))]  # MIDI merges tied notes
    shift = midi_quarters.max() - float(max(struck))
    bars = [float(m.offset) for m in score.parts[0].getElementsByClass("Measure") if not m.paddingLeft]
    return np.array([midi.tick_to_time(round((bar + shift) * midi.resolution)) for bar in bars if bar + shift >= 0])


def _absolute(track):
    tick = 0
    for message in track:
        tick += message.time
        yield tick, message


def onset_f1(truth: Truth, output: Output) -> tuple[float, float, float]:
    """(precision, recall, F1) of notes with the right pitch starting within 50 ms."""
    precision, recall, f1, _ = mir_eval.transcription.precision_recall_f1_overlap(
        truth.intervals, _hz(truth.pitches), output.intervals, _hz(output.pitches),
        onset_tolerance=ONSET_TOLERANCE_SECONDS, offset_ratio=None,
    )
    return precision, recall, f1


def melody_f1(truth: Truth, output: Output) -> float | None:
    """Onset + pitch F1 of the truth melody against our right hand's top line, ignoring the octave: an arrangement
    may move the melody by octaves (a baritone line sung below middle C belongs in the right hand's treble)."""
    if not truth.melody.any():
        return None
    _, _, f1, _ = mir_eval.transcription.precision_recall_f1_overlap(
        truth.intervals[truth.melody], _hz(60 + truth.pitches[truth.melody] % 12),
        output.intervals[output.melody], _hz(60 + output.pitches[output.melody] % 12),
        onset_tolerance=ONSET_TOLERANCE_SECONDS, offset_ratio=None,
    )
    return f1


def beat_f(truth_beats: np.ndarray, our_beats: np.ndarray) -> float:
    """Best beat F-measure (70 ms window) against the truth's beats, half of them (either phase) or twice as many:
    cut time may be counted in halves or quarters."""
    doubled = np.sort(np.concatenate([truth_beats, (truth_beats[:-1] + truth_beats[1:]) / 2]))
    return max(mir_eval.beat.f_measure(levels, our_beats) for levels in (truth_beats, truth_beats[::2], truth_beats[1::2], doubled))


def notation(truth: Truth, output: Output) -> float | None:
    """Share of correctly found notes written at the score's position (see notation_accuracy); None without a score."""
    if truth.quarters is None:
        return None
    matches = mir_eval.transcription.match_notes(
        truth.intervals, _hz(truth.pitches), output.intervals, _hz(output.pitches),
        onset_tolerance=ONSET_TOLERANCE_SECONDS, offset_ratio=None,
    )
    if not matches:
        return 0.0
    truth_index, output_index = (np.array(index, dtype=int) for index in zip(*matches))
    return notation_accuracy(truth.quarters[truth_index], output.quarters[output_index])


def notation_accuracy(truth_quarters: np.ndarray, our_quarters: np.ndarray) -> float:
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


def chord_accuracy(truth: Truth, output: Output) -> float:
    """mir_eval major/minor chord accuracy (share of time with the right root and quality).

    Truth chords come from annotations when the song has them, otherwise from its notes beat by beat
    (chords_from_notes; on our beats when the truth has none); ours always come from our notes on our beats, until the
    pipeline outputs chords."""
    beats = truth.beats if len(truth.beats) > 1 else output.beats
    reference = truth.chords or chords_from_notes(truth.intervals, truth.pitches, beats)
    estimate = chords_from_notes(output.intervals, output.pitches, output.beats)
    if not reference or not estimate:
        return 0.0
    ref_intervals, ref_labels = np.array([c[:2] for c in reference]), [c[2] for c in reference]
    est_intervals, est_labels = np.array([c[:2] for c in estimate]), [c[2] for c in estimate]
    # only majmin, not mir_eval.chord.evaluate: its segmentation scores reject the zero-length pieces merging can leave
    start, end = ref_intervals.min(), ref_intervals.max()
    est_intervals, est_labels = mir_eval.util.adjust_intervals(est_intervals, est_labels, start, end, "N", "N")
    intervals, ref_labels, est_labels = mir_eval.util.merge_labeled_intervals(ref_intervals, ref_labels, est_intervals, est_labels)
    return float(mir_eval.chord.weighted_accuracy(mir_eval.chord.majmin(ref_labels, est_labels),
                                                  mir_eval.util.intervals_to_durations(intervals)))


def chords_from_notes(intervals: np.ndarray, pitches: np.ndarray, beats: np.ndarray) -> list[tuple[float, float, str]]:
    """One major/minor triad label per beat: the template that best matches the beat's pitch classes, weighted by how
    long each note sounds in the beat with the bass note (lowest sounding) counted double; "N" for a silent beat.

    shortcut: no smoothing across beats and no 7ths, so passing tones can flip a beat's chord; upgrade with Phase 6's
    chord recognizer."""
    if len(beats) < 2 or not len(pitches):
        return []
    chords = []
    for start, end in zip(beats[:-1], beats[1:]):
        overlap = np.clip(np.minimum(intervals[:, 1], end) - np.maximum(intervals[:, 0], start), 0, None)
        sounding = overlap > 0
        if not sounding.any():
            chords.append((float(start), float(end), "N"))
            continue
        profile = np.bincount(pitches[sounding] % 12, weights=overlap[sounding], minlength=12)
        profile[pitches[sounding].min() % 12] += overlap[sounding][pitches[sounding].argmin()]
        scores = [(np.roll(template, root) @ profile, root, quality)
                  for root in range(12) for template, quality in ((MAJOR, "maj"), (MINOR, "min"))]
        _, root, quality = max(scores)
        chords.append((float(start), float(end), f"{PITCH_CLASSES[root]}:{quality}"))
    return chords


def playable_pct(output: Output) -> float | None:
    """Share of bars with notes in which every hand chord has at most MAX_HAND_NOTES keys within MAX_HAND_SPAN.
    Bars are our sheet's (Output.downbeats), or every 4 quarters without a MusicXML next to the MIDI.

    shortcut: no speed, jump or fingering checks and no level; add them with the Part 7 playability checker."""
    if not len(output.pitches):
        return None
    starts = output.intervals[:, 0]
    bars = np.searchsorted(output.downbeats, starts + 1e-6) if len(output.downbeats) else (output.quarters // 4).astype(int)
    unplayable = set()
    for hand in (True, False):
        group: list[int] = []
        for index in [*(i for i in np.argsort(starts, kind="stable") if output.right_hand[i] == hand), None]:
            if group and (index is None or starts[index] - starts[group[0]] > CHORD_ONSET_SECONDS):
                keys = np.unique(output.pitches[group])
                if len(keys) > MAX_HAND_NOTES or keys[-1] - keys[0] > MAX_HAND_SPAN:
                    unplayable.add(bars[group[0]])
                group = []
            if index is not None:
                group.append(index)
    return 1 - len(unplayable) / len(np.unique(bars))


def score(truth: Truth, midi_path: Path) -> dict:
    output = Output(midi_path)
    # an arrangement made apart from the recording voices it its own way: only what it shares with the song is scored
    precision, recall, f1 = (None, None, None) if truth.meta.get("arrangement") else onset_f1(truth, output)
    return {
        "onset_f1": f1, "onset_precision": precision, "onset_recall": recall,
        "melody_f1": melody_f1(truth, output),
        "beat_f": beat_f(truth.beats, output.beats) if len(truth.beats) > 1 else None,
        "downbeat_f": beat_f(truth.downbeats, output.downbeats) if len(truth.downbeats) > 1 and len(output.downbeats) else None,
        "chord_acc": chord_accuracy(truth, output),
        "notation": notation(truth, output),
        "playable_pct": playable_pct(output),
        "rehits": rehits(output.intervals, output.pitches), "truth_rehits": rehits(truth.intervals, truth.pitches),
        "notes": len(output.pitches), "truth_notes": len(truth.pitches),
    }


def rehits(intervals: np.ndarray, pitches: np.ndarray) -> int:
    """Same-pitch notes that start within the onset window of the previous one ending: a held note split in two."""
    count = 0
    for pitch in np.unique(pitches):
        same = intervals[pitches == pitch]
        same = same[np.argsort(same[:, 0])]
        count += int(np.sum(same[1:, 0] - same[:-1, 1] < ONSET_TOLERANCE_SECONDS))
    return count


def _hz(pitches: np.ndarray) -> np.ndarray:
    return mir_eval.util.midi_to_hz(np.asarray(pitches, dtype=float))
