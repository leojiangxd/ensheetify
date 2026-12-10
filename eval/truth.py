"""Truth songs: audio plus what is known to be in it (notes, beats, downbeats, chords, where each note is written).

Four kinds, all loaded as a Truth:
- rendered: a score in tests/data/truth/piano/ or band/, played back by MuseScore and rendered with fluidsynth,
  so its timing is exact. Each also gets a rubato variant (eval.rubato): rendered audio is perfectly steady,
  which flatters the beat tracker and quantizer.
- annotated: a real recording in tests/data/truth/real/private/<song>/ (git-ignored) with audio.wav, meta.json,
  time-aligned notes.csv and chords.csv, and alignment.json mapping score quarters to seconds; see eval.fetch_swd.
- MIDI-aligned: tests/data/truth/<category>/private/<song>/ with audio.wav, meta.json and truth.mid, a MIDI file in
  time with the audio (eval.fetch_slakh: pop band songs rendered from MIDI; eval.fetch_smd: real piano recordings).
- arrangement: tests/data/truth/sung/private/<song>/ with audio.wav, meta.json, truth.mid, a human piano arrangement
  made apart from the recording, and alignment.json mapping its seconds onto the recording's (eval.align, by chroma
  DTW); beat_midi.txt and chord_midi.txt are its beats and chords. See eval.fetch_pop909.
"""
import csv
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ensheet.pipeline import MAX_DURATION_SECONDS

DATA = Path(__file__).parent.parent / "tests" / "data"
TRUTH = DATA / "truth"
OUT = Path(__file__).parent.parent / "tests" / "out"  # rendered audio and pipeline output, overwritten each run
PIANO_SOUNDFONT = Path(os.environ.get("ENSHEET_SOUNDFONT", DATA / "piano.sf2"))
SCORE_SUFFIXES = {".musicxml", ".mxl", ".xml", ".mscz"}
# notes starting within this of each other count as one onset when taking the top line (skyline) as melody
SKYLINE_ONSET_SECONDS = 0.03


class TruthUnavailable(Exception):
    """A tool or file the truth needs is missing; the song is skipped, not failed."""


@dataclass
class Truth:
    name: str  # e.g. "piano/prelude", "piano/prelude~rubato", "real/swd-SC06-05"
    category: str  # piano, band or real: floors and aggregates are per category
    audio: Path
    intervals: np.ndarray  # (n, 2) seconds, pitched notes only
    pitches: np.ndarray  # (n,) MIDI
    quarters: np.ndarray | None  # (n,) written onset in quarters from the score's start; None for a MIDI truth
    melody: np.ndarray  # (n,) bool, the notes of the melody line
    beats: np.ndarray  # seconds
    downbeats: np.ndarray  # seconds
    chords: list[tuple[float, float, str]] | None  # (start s, end s, Harte label); None: derive from the notes
    meta: dict = field(default_factory=dict)


def musescore() -> str | None:
    candidates = [*Path("/Applications").glob("MuseScore*.app/Contents/MacOS/mscore"),
                  *Path(os.environ.get("ProgramFiles", r"C:\Program Files")).glob("MuseScore*/bin/MuseScore*.exe")]
    return (os.environ.get("ENSHEET_MUSESCORE") or shutil.which("mscore")
            or next((str(path) for path in candidates), None))


def score_midi(score_path: Path, out_dir: Path) -> Path:
    """The score played back to MIDI by MuseScore: music21 writes every drum hit as one note (60), which leaves
    band songs without a kick/snare pattern to find the beat in. Notes past the pipeline's 10-minute limit are cut."""
    import pretty_midi

    if score_path.suffix == ".mid":
        return score_path
    if musescore() is None:
        raise TruthUnavailable("scores need MuseScore to play them (install MuseScore 4, or set ENSHEET_MUSESCORE)")
    midi_path = out_dir / f"{score_path.stem}.truth.mid"
    subprocess.run([musescore(), "-o", str(midi_path), str(score_path)], check=True, capture_output=True)
    midi = pretty_midi.PrettyMIDI(str(midi_path))
    if midi.get_end_time() > MAX_DURATION_SECONDS - 10:  # keep the start
        for instrument in midi.instruments:
            instrument.notes = [n for n in instrument.notes if n.end < MAX_DURATION_SECONDS - 10]
        midi.write(str(midi_path))
    return midi_path


def render(midi_path: Path, wav_path: Path, soundfont: Path) -> None:
    """Synthesize the MIDI with the SoundFont; fluidsynth keeps its timing exactly, starting at 0 s.
    Audio past the pipeline's 10-minute limit is cut (score_midi already dropped the notes there)."""
    import soundfile

    if shutil.which("fluidsynth") is None:
        raise TruthUnavailable("fluidsynth not on PATH")
    if not soundfont.is_file():
        raise TruthUnavailable(f"no SoundFont at {soundfont}")
    subprocess.run(
        ["fluidsynth", "-ni", "-q", "-g", "0.6", "-r", "44100", "-F", str(wav_path), str(soundfont), str(midi_path)],
        check=True, capture_output=True,
    )
    samples, sample_rate = soundfile.read(str(wav_path))
    if len(samples) > (MAX_DURATION_SECONDS - 5) * sample_rate:
        soundfile.write(str(wav_path), samples[: (MAX_DURATION_SECONDS - 5) * sample_rate], sample_rate)


def midi_notes(midi, melody_part: str | None = None):
    """(intervals s, pitches, onsets in quarters from the MIDI's grid, melody mask) of every non-drum note of a
    PrettyMIDI. The melody is the top line of the instrument whose name contains melody_part, or of the first one."""
    pitched = [inst for inst in midi.instruments if not inst.is_drum]
    melody_instrument = next((inst for inst in pitched if melody_part and melody_part.lower() in inst.name.lower()),
                             pitched[0] if pitched else None)
    notes = [(n, inst is melody_instrument) for inst in pitched for n in inst.notes]
    intervals = np.array([[n.start, n.end] for n, _ in notes]).reshape(-1, 2)
    pitches = np.array([n.pitch for n, _ in notes], dtype=int)
    quarters = np.array([midi.time_to_tick(n.start) / midi.resolution for n, _ in notes])
    in_melody_part = np.array([is_melody for _, is_melody in notes], dtype=bool)
    return intervals, pitches, quarters, skyline(intervals, pitches, in_melody_part)


def skyline(intervals: np.ndarray, pitches: np.ndarray, candidates: np.ndarray | None = None) -> np.ndarray:
    """Mask of the highest note at each onset (onsets within SKYLINE_ONSET_SECONDS are one) among candidates."""
    candidates = np.ones(len(pitches), dtype=bool) if candidates is None else candidates
    mask = np.zeros(len(pitches), dtype=bool)
    group: list[int] = []
    for index in [*(i for i in np.argsort(intervals[:, 0], kind="stable") if candidates[i]), None]:
        if group and (index is None or intervals[index, 0] - intervals[group[0], 0] > SKYLINE_ONSET_SECONDS):
            mask[max(group, key=lambda member: pitches[member])] = True
            group = []
        if index is not None:
            group.append(index)
    return mask


def rendered_truths() -> list[tuple[str, Path]]:
    """(category, score path) of every score in tests/data/truth/piano/ and band/, including their private/ dirs."""
    return sorted((category, path) for category in ("piano", "band") for path in (TRUTH / category).rglob("*")
                  if path.suffix in SCORE_SUFFIXES | {".mid"})


def load_rendered(category: str, score_path: Path, rubato: bool = False) -> Truth:
    import pretty_midi

    name = f"{category}/{score_path.stem}" + ("~rubato" if rubato else "")
    out_dir = OUT / "eval" / name.replace("/", "_")
    out_dir.mkdir(parents=True, exist_ok=True)
    meta_path = score_path.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
    midi_path = score_midi(score_path, out_dir)
    midi = pretty_midi.PrettyMIDI(str(midi_path))
    intervals, pitches, quarters, melody = midi_notes(midi, meta.get("melody_part"))
    beats, downbeats = midi.get_beats(), midi.get_downbeats()
    if rubato:  # written positions stay those of the score; times, beats and downbeats move
        from eval.rubato import add_rubato

        midi_path = out_dir / f"{score_path.stem}.rubato.mid"
        warp = add_rubato(midi, midi_path)
        intervals = midi_notes(midi)[0]
        beats, downbeats = warp(beats), warp(downbeats)
    if category == "piano":
        soundfont = PIANO_SOUNDFONT
    else:  # General MIDI, so each part plays with its instrument
        soundfont = Path(os.environ.get("ENSHEET_BAND_SOUNDFONT") or Path(pretty_midi.__file__).parent / "TimGM6mb.sf2")
    audio = out_dir / f"{score_path.stem}.wav"
    render(midi_path, audio, soundfont)
    return Truth(name, category, audio, intervals, pitches, None if score_path.suffix == ".mid" else quarters, melody,
                 beats, downbeats, None, meta)


def load_real(song_dir: Path) -> Truth:
    meta = json.loads((song_dir / "meta.json").read_text())
    rows = _read_csv(song_dir / "notes.csv")
    intervals = np.array([[float(row["start"]), float(row["end"])] for row in rows]).reshape(-1, 2)
    intervals[:, 1] = np.maximum(intervals[:, 1], intervals[:, 0] + 0.01)  # a few annotations end where they start
    pitches = np.array([int(row["pitch"]) for row in rows], dtype=int)
    melody = skyline(intervals, pitches, np.array([row["instrument"] == meta["melody_instrument"] for row in rows]))
    chords = [(float(row["start"]), float(row["end"]), row["majmin"]) for row in _read_csv(song_dir / "chords.csv")]

    alignment = json.loads((song_dir / "alignment.json").read_text())
    points = np.array(alignment["points"])  # (quarter, seconds) pairs, increasing in both

    def seconds(key: str) -> np.ndarray:
        """Positions inside the aligned stretch only: past its ends the map is a guess."""
        quarters = np.array(alignment[key])
        return np.interp(quarters[(quarters >= points[0, 0]) & (quarters <= points[-1, 0])], points[:, 0], points[:, 1])

    quarters = np.interp(intervals[:, 0], points[:, 1], points[:, 0])
    return Truth(f"real/{song_dir.name}", "real", song_dir / "audio.wav", intervals, pitches, quarters, melody,
                 seconds("beat_quarters"), seconds("downbeat_quarters"), chords, meta)


def load_midi(song_dir: Path) -> Truth:
    import pretty_midi

    meta = json.loads((song_dir / "meta.json").read_text())
    category = song_dir.parent.parent.name
    midi = pretty_midi.PrettyMIDI(str(song_dir / "truth.mid"))
    intervals, pitches, _, melody = midi_notes(midi)
    if not meta["has_melody"]:  # a band arrangement with no melody label: melody F1 is left out, not scored 0
        melody = np.zeros(len(pitches), dtype=bool)
    beats, downbeats = (midi.get_beats(), midi.get_downbeats()) if meta["has_beats"] else (np.array([]), np.array([]))
    return Truth(f"{category}/{song_dir.name}", category, song_dir / "audio.wav", intervals, pitches, None, melody,
                 beats, downbeats, None, meta)


def load_arrangement(song_dir: Path) -> Truth:
    """An arrangement's notes are not the recording's, so meta["arrangement"] makes eval.metrics leave note-for-note
    scores out; its melody, beats and chords are what any arrangement of the song shares."""
    import mir_eval
    import pretty_midi

    from eval.align import warp_midi

    meta = json.loads((song_dir / "meta.json").read_text())
    pairs = np.array(json.loads((song_dir / "alignment.json").read_text())["midi_to_audio_seconds"])
    midi = warp_midi(pretty_midi.PrettyMIDI(str(song_dir / "truth.mid")), pairs)
    intervals, pitches, _, melody = midi_notes(midi, meta["melody_part"])
    beat_rows = np.loadtxt(song_dir / "beat_midi.txt", ndmin=2)  # seconds, half-bar flag, downbeat flag
    beats = np.interp(beat_rows[:, 0], *pairs.T)
    chords = []
    for line in (song_dir / "chord_midi.txt").read_text().splitlines():
        start, end, label = line.split("\t")
        try:
            mir_eval.chord.split(label)
        except mir_eval.chord.InvalidChordException:
            label = "X"  # a label mir_eval can't read is left unscored, as "X" means in its majmin comparison
        chords.append((float(np.interp(float(start), *pairs.T)), float(np.interp(float(end), *pairs.T)), label))
    category = song_dir.parent.parent.name
    return Truth(f"{category}/{song_dir.name}", category, song_dir / "audio.wav", intervals, pitches, None, melody,
                 beats, beats[beat_rows[:, 2] == 1], chords, meta)


def all_truths(names: list[str] | None = None):
    """Yield (name, Truth or the reason it is unavailable) for every truth song, filtered by name substrings."""
    loaders = []
    for category, path in rendered_truths():
        loaders.append((f"{category}/{path.stem}", lambda c=category, p=path: load_rendered(c, p)))
        if path.suffix != ".mid":
            loaders.append((f"{category}/{path.stem}~rubato", lambda c=category, p=path: load_rendered(c, p, rubato=True)))
    for meta in sorted(TRUTH.glob("*/private/*/meta.json")):
        song = meta.parent
        if (song / "truth.mid").is_file():
            load = load_arrangement if (song / "alignment.json").is_file() else load_midi
        else:
            load = load_real
        loaders.append((f"{song.parent.parent.name}/{song.name}", lambda d=song, load=load: load(d)))
    for name, load in loaders:
        if names and not any(wanted in name for wanted in names):
            continue
        try:
            yield name, load()
        except TruthUnavailable as error:
            yield name, str(error)


def _read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file, delimiter=";"))
