"""Render: turn an Analysis into sheet music for one level: extend and align the beats, infer the meter (beats per
bar), optionally arrange (ensheet.arrange), quantize (snap each note's start and end to a grid of allowed positions
between beats), detect the key and export MusicXML, MIDI and PDF."""
import functools
import os
import re
import tempfile
from fractions import Fraction
from html import escape, unescape
from pathlib import Path

import numpy as np
from music21 import chord, clef, key, metadata, meter, note, stream, tempo

from ensheet.analyze import Analysis
from ensheet.arrange import arrange_for_piano

RIGHT_HAND_LOWEST_PITCH = 60  # middle C: >= goes to right hand
SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT_NAMES = ["C", "D-", "D", "E-", "E", "F", "G-", "G", "A-", "A", "B-", "B"]
# notes per beat the quantizer may pick -> (smallest --grid allowing it, is a tuplet, extra cost in nats per beat).
# A tuplet splits a beat into an unusual count (3 eighths in one beat); nats are natural-log probability units, so
# costs add up. Finer divisions are already penalised by the likelihood (see _fit_divisions), tuplets a little more.
BEAT_DIVISIONS = {
    1: (4, False, 0.0),   # quarter
    2: (8, False, 0.0),   # eighths
    3: (8, True, 0.5),    # eighth triplets
    4: (16, False, 0.0),  # sixteenths
    6: (16, True, 1.0),   # sixteenth sextuplets
    5: (16, True, 2.0),   # quintuplets
    8: (32, False, 0.0),  # thirty-seconds
}
TIMING_NOISE_BEATS = 0.04  # std dev of a played onset (a note's start time) around its grid point
STRAY_NOTE_SHARE = 0.25  # share of onsets that fit no grid (late bass detections, ornaments, false notes)
DIVISION_CHANGE_COST = 5.0  # nats; changing division between neighbouring beats
# largest constant beat-tracker offset searched, in beats; under half a sixteenth so the search can't shift notes
# onto the neighbouring grid point
MAX_BEAT_OFFSET = 0.12
# beat_this without its DBN post-processing (needs the madmom package) reports noisy downbeats (the first beat of each
# bar): on Winterreise song 5 (3/4) only 40% of bars are 3 beats long. So each meter is scored by how many downbeats
# sit on one bar phase (the same position within the bar) within windows of
# METER_WINDOW_BEATS (a dropped or added beat shifts the phase only locally): 20 of 24 Winterreise songs get a
# right meter and no duple song comes out triple, against 17 for always-4/4. Under MIN_DOWNBEATS: 4/4.
MIN_DOWNBEATS = 4
METER_WINDOW_BEATS = 12
MAX_BEAT_SECONDS = 16.0  # a MIDI tempo holds at most ~16.7 s per beat
PRINTED_TEXT_WIDTH = 19000  # an A4 page between its margins (see engrave_pdf), in Verovio's SVG units
# The PDF's built-in Times has only Western European letters; this font covers most other scripts.
# shortcut: one font without shaping, so Arabic, Hebrew, Thai or some Vietnamese letters may print wrong; upgrade with a
# text-shaping renderer when songs in those scripts matter.
FALLBACK_FONT = "DroidSansFallback"
FALLBACK_FONT_PATH = Path(__file__).parent / "fonts" / "DroidSansFallbackFull.ttf"
MUSIC_TEXT_PATTERN = r'<text ([^>]*)>((?:(?!</text>).)*?font-family="Leipzig"(?:(?!</text>).)*)</text>'


def render(analysis: Analysis, out_dir: Path, output_name: str, grid_subdivision: int = 16, tuplets: bool = True,
           title: str | None = None, arrange: bool = False) -> list[Path]:
    notes = analysis.notes
    beat_times = extend_beats_back(fill_long_beat_gaps(analysis.beats), min((start for start, _, _, _ in notes), default=0.0))
    beat_times = align_beats(notes, beat_times, grid_subdivision, tuplets)
    bar_beats, pickup_beats = infer_meter(analysis.downbeats, beat_times)
    right_hand = None
    if arrange:
        melody, accompaniment = arrange_for_piano(analysis.stems or {"mix": notes}, beat_times, bar_beats, pickup_beats,
                                                 analysis.melody)
        notes, right_hand = melody + accompaniment, [True] * len(melody) + [False] * len(accompaniment)
    score = quantize(notes, beat_times, grid_subdivision, tuplets, bar_beats, pickup_beats, right_hand)
    apply_key(score)
    return export(score, out_dir, output_name, beat_times, title)


def fill_long_beat_gaps(beat_times: np.ndarray) -> np.ndarray:
    """Put evenly spaced beats, about the median beat apart, into gaps longer than MAX_BEAT_SECONDS: the tracker finds
    none in a long silence, and the MIDI can't hold a beat that long."""
    gaps = np.diff(beat_times)
    if gaps.max() <= MAX_BEAT_SECONDS:
        return beat_times
    median_gap = float(np.median(gaps))
    filled = [beat_times[:1]]
    for start, end, gap in zip(beat_times[:-1], beat_times[1:], gaps):
        beat_count = max(round(gap / median_gap), int(np.ceil(gap / MAX_BEAT_SECONDS))) if gap > MAX_BEAT_SECONDS else 1
        filled.append(np.linspace(start, end, beat_count + 1)[1:])
    return np.concatenate(filled)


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
    downbeat_indices = np.unique(np.round(_seconds_to_beats(downbeats, beat_times)).astype(int)) if len(downbeats) else np.array([], int)
    downbeat_indices = downbeat_indices[downbeat_indices >= 0]
    if len(downbeat_indices) < MIN_DOWNBEATS:
        return 4, 0
    windows = [window for window in np.split(downbeat_indices, np.searchsorted(downbeat_indices, np.arange(0, downbeat_indices[-1] + 1, METER_WINDOW_BEATS)))
               if len(window)]

    def agreement(bar_beats: int) -> float:  # F-measure (mean of precision and recall) of downbeats vs bar lines
        hits = sum(max(np.sum(window % bar_beats == phase) for phase in range(bar_beats)) for window in windows)
        precision, recall = hits / len(downbeat_indices), hits * bar_beats / len(beat_times)
        return 2 * precision * recall / (precision + recall)

    bar_beats = max((4, 3, 2), key=agreement)  # a tie goes to the commoner meter
    return bar_beats, max(range(bar_beats), key=lambda phase: np.sum(downbeat_indices % bar_beats == phase))


def quantize(notes, beat_times, grid_subdivision: int = 16, tuplets: bool = True, bar_beats: int = 4,
             pickup_beats: int = 0, right_hand=None) -> stream.Score:
    """Snap notes to the detected beats and split into a two-staff piano score in bar_beats/4, whose first full bar
    starts pickup_beats into the music (the beats before it form a pickup bar: a short opening bar, as in songs
    that start on an upbeat).

    Positions are measured between neighbouring beats, so the grid follows the performer's tempo as it speeds up and
    slows down (rubato).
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
    pickup_padding = Fraction((bar_beats - pickup_beats) % bar_beats)  # notes are built this far right so bar lines fall on downbeats
    score_end = pickup_padding + max((release for hand in onsets_by_hand.values() for chord_notes in hand.values()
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
            part.insert(onset + pickup_padding, element)
        part.makeRests(refStreamOrTimeRange=[0, score_end], fillGaps=True, inPlace=True)
        part.makeMeasures(inPlace=True)
        part.makeTies(inPlace=True)
        _make_pickup(part, pickup_padding)
        score.insert(0, part)
    return score


def _make_pickup(part: stream.Part, pickup_padding: Fraction) -> None:
    """Turn the first `pickup_padding` quarters of bar 1, rests that only padded the music out to a full bar, into a
    shorter pickup bar (number 0), and move every later bar back by `pickup_padding`, so notes keep the offsets the
    MIDI is timed by."""
    measures = list(part.getElementsByClass(stream.Measure))
    if not pickup_padding or not measures:
        return
    first = measures[0]
    for element in list(first.notesAndRests):
        if element.offset + element.quarterLength <= pickup_padding:
            first.remove(element)
        elif element.offset < pickup_padding:  # a rest running on into the pickup's music keeps that part only
            element.quarterLength = element.offset + element.quarterLength - pickup_padding
            first.setElementOffset(element, 0)
        else:
            first.setElementOffset(element, element.offset - pickup_padding)
    first.paddingLeft = float(pickup_padding)
    first.number = 0
    for measure in measures[1:]:
        part.setElementOffset(measure, measure.offset - pickup_padding)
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
    DIVISION_CHANGE_COST; the cheapest choice for all beats together is found by Viterbi, a dynamic programming
    search over one choice per beat.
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
            cost_via_previous = total[:, None] + change_cost
            came_from[beat] = cost_via_previous.argmin(axis=0)
            total = cost_via_previous.min(axis=0) + costs[:, beat]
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


def export(score: stream.Score, out_dir: Path, output_name: str, beat_times, title: str | None = None) -> list[Path]:
    """Write .musicxml, .mid and .pdf named after `output_name`; return their paths. `title` (default: output_name)
    heads the score.

    The MIDI gets a tempo change per beat (beat_times) so it follows the performance while holding
    exactly the sheet's notes; the sheet keeps its single tempo marking.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    score.metadata = metadata.Metadata(title=title or output_name, composer="")
    musicxml_path = Path(score.write("musicxml", fp=out_dir / f"{output_name}.musicxml"))
    midi_path = Path(score.write("midi", fp=out_dir / f"{output_name}.mid"))
    write_tempo_map(midi_path, beat_times, float(score.highestTime))
    pdf_path = out_dir / f"{output_name}.pdf"
    engrave_pdf(musicxml_path, pdf_path, title or output_name)
    return [midi_path, musicxml_path, pdf_path]


def retitle(out_dir: Path, output_name: str, title: str) -> None:
    """Give an exported song another title: in the MusicXML, and in a PDF engraved again from it. The MIDI has none."""
    musicxml_path = out_dir / f"{output_name}.musicxml"
    musicxml = re.sub(r"<(work-title|movement-title)>.*?</\1>", lambda match: f"<{match[1]}>{escape(title, quote=False)}</{match[1]}>",
                      musicxml_path.read_text(encoding="utf-8"), flags=re.S)
    # written aside and moved into place, so a failure or a download meanwhile never sees half a file
    with tempfile.TemporaryDirectory(dir=out_dir) as work_dir:
        new_musicxml_path, new_pdf_path = Path(work_dir) / musicxml_path.name, Path(work_dir) / f"{output_name}.pdf"
        new_musicxml_path.write_text(musicxml, encoding="utf-8")
        engrave_pdf(new_musicxml_path, new_pdf_path, title)
        os.replace(new_pdf_path, out_dir / new_pdf_path.name)
        os.replace(new_musicxml_path, musicxml_path)


def engrave_pdf(musicxml_path: Path, pdf_path: Path, title: str) -> None:
    """Draw the MusicXML as sheet music; title only names the PDF document, the printed one is the MusicXML's."""
    import verovio
    from reportlab.graphics import renderPDF
    from reportlab.pdfgen import canvas
    from svglib.svglib import svg2rlg

    # Verovio keeps this path per thread and sets it only on the one that first imports it; without it no font loads
    verovio.setDefaultResourcePath(str(Path(verovio.__file__).parent / "data"))
    toolkit = verovio.toolkit()
    # 10 mm on every side of A4; Verovio's default is 5 mm
    toolkit.setOptions({f"pageMargin{side}": 100 for side in ("Top", "Bottom", "Left", "Right")})
    toolkit.setOptions({"footer": "none"})
    if not toolkit.loadFile(str(musicxml_path)):
        raise RuntimeError("verovio could not load the MusicXML")
    pdf_canvas = canvas.Canvas(str(pdf_path))
    pdf_canvas.setTitle(title)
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
        lead_in_quarters = int(np.ceil(beat_times[0] / MAX_BEAT_SECONDS))
        lead_in = [(quarter * ticks_per_beat, mido.MetaMessage("set_tempo", tempo=round(beat_times[0] / lead_in_quarters * 1e6)))
                   for quarter in range(lead_in_quarters)]
        tick_shift = lead_in_quarters * ticks_per_beat
    else:
        tick_shift = -round(-beat_times[0] / (beat_times[1] - beat_times[0]) * ticks_per_beat)
    for track_number, track in enumerate(midi.tracks):
        events, absolute_tick = [], 0
        for message in track:
            absolute_tick += message.time
            if message.type not in ("set_tempo", "end_of_track"):
                events.append((max(absolute_tick + tick_shift, 0), message))
        if track_number == 0:  # conductor track
            events += lead_in + [(max(beat * ticks_per_beat + tick_shift, 0), mido.MetaMessage("set_tempo", tempo=round(length * 1e6)))
                                 for beat, length in enumerate(beat_lengths)]
        events.sort(key=lambda event: (event[0], event[1].type != "set_tempo"))
        track[:] = []
        previous_tick = 0
        for tick, message in events:
            track.append(message.copy(time=tick - previous_tick))
            previous_tick = tick
        track.append(mido.MetaMessage("end_of_track", time=max(absolute_tick + tick_shift - previous_tick, 0)))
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
    font_size = tspans[0][0]
    text = unescape("".join(content for _, content in tspans)).strip()
    font_name = _font_for(text)
    if font_name == FALLBACK_FONT:
        attribute_str += f' font-family="{FALLBACK_FONT}"'
    text = _shorten(text, font_name, float(font_size.removesuffix("px")))
    return f'<text {attribute_str} font-size="{font_size}">{escape(text, quote=False)}</text>'


def _font_for(text: str) -> str:
    try:
        text.encode("cp1252")  # the characters the PDF's built-in fonts can show
        return "Times-Roman"
    except UnicodeEncodeError:
        _register_fallback_font()
        return FALLBACK_FONT


@functools.cache
def _register_fallback_font() -> None:
    from svglib.svglib import register_font

    register_font(FALLBACK_FONT, str(FALLBACK_FONT_PATH))


def _shorten(text: str, font_name: str, font_size: float) -> str:
    """The text, cut to end in "..." when it is wider than the page."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    if stringWidth(text, font_name, font_size) <= PRINTED_TEXT_WIDTH:
        return text
    while stringWidth(f"{text}...", font_name, font_size) > PRINTED_TEXT_WIDTH:
        text = text[:-1]
    return f"{text.rstrip()}..."


def _draw_music_text(match: re.Match) -> str:
    """Draw a <text> that mixes music-font (SMuFL, Leipzig) glyphs with words, e.g. the tempo mark "♩ = 158".

    svglib has no SMuFL font, so the glyphs came out as empty boxes, and it drew every <tspan> at the text's x,
    so the pieces sat on top of each other. Each glyph becomes its outline from Verovio's own Leipzig data (as
    the noteheads already are) and each run of words its own <text>, laid out left to right.
    """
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
