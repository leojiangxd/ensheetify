"""Source separation: split a song into Demucs stems (one audio track per instrument group: vocals, bass, drums,
other) so each pitched instrument is transcribed on its own. "htdemucs_roformer" takes its vocals from MelBand RoFormer
instead, which leaks less accompaniment into them (melody F1 0.216 to 0.238 on 49 songs, docs/eval-findings.md) at
6 to 9 times Demucs's CPU time."""
import functools
import subprocess
import tempfile
from pathlib import Path

# same pitch starting this close in two stems is one note; the eval's window for counting a note start as found
STEM_DUPLICATE_SECONDS = 0.05
# Stems that hold the accompanying instruments pick up quiet copies of the others, which basic-pitch transcribes as
# extra notes. On the rendered band and piano songs their wrong notes are quieter (median amplitude 0.37-0.45 against
# 0.55-0.67 for right ones), and dropping those below 0.40 raised onset F1 on all 10 song and model pairs, Shuffle
# from 0.49 to 0.54. The bass stem's wrong notes are as loud as its right ones, and the vocals stem carries the melody.
# Only the transcription of every note heard drops them: the arranger keeps them, since dropping them there cost chord
# accuracy on 31 of 49 real and sung songs (0.426 to 0.410) as they carry harmony too.
ACCOMPANIMENT_STEMS = ("other", "guitar", "piano")
LEAKED_NOTE_AMPLITUDE = 0.40
DEMUCS_MODELS = ("htdemucs", "htdemucs_6s")  # 4 stems (drums, bass, other, vocals); 6 adds guitar and piano
SEPARATION_MODELS = (*DEMUCS_MODELS, "htdemucs_roformer")
# Kim's MelBand RoFormer vocals checkpoint, as audio-separator names it; it downloads it on first use
VOCALS_MODEL = "vocals_mel_band_roformer.ckpt"
VOCALS_MODEL_DIR = Path.home() / ".cache" / "audio-separator-models"


def separate(audio_path: Path, model_name: str) -> list[Path]:
    """Split the audio into Demucs stems and return a WAV per pitched stem (drums are left out).

    Beats are still tracked on the full mix: beat_this is trained on mixes and leans on the drums.
    """
    if model_name == "htdemucs_roformer":
        stem_paths = separate(audio_path, "htdemucs")
        _separate_vocals(audio_path).replace(next(path for path in stem_paths if path.stem == "vocals"))
        return stem_paths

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
        # shifts=0: the default of 1 shifts the mix by a random offset, so stems (and every score) changed run to run
        sources = apply_model(model, ((mix - mean) / std)[None], shifts=0, device=_torch_device(), progress=False)[0] * std + mean
    stem_paths = []
    for name, source in zip(model.sources, sources):
        if name == "drums":
            continue
        stem_path = stereo_path.with_name(f"{name}.wav")
        soundfile.write(str(stem_path), source.mean(0).cpu().numpy(), model.samplerate)
        stem_paths.append(stem_path)
    return stem_paths


def _separate_vocals(audio_path: Path) -> Path:
    """Separate the vocals with MelBand RoFormer into a temporary WAV."""
    output_dir = Path(tempfile.mkdtemp())
    separator = _vocals_separator()
    # the loaded model keeps its own copy of the output folder, so both change (audio-separator does the same)
    separator.output_dir = separator.model_instance.output_dir = str(output_dir)
    return output_dir / separator.separate(str(audio_path))[0]


@functools.cache
def _vocals_separator():
    """Load MelBand RoFormer once per process."""
    import logging

    from audio_separator.separator import Separator

    VOCALS_MODEL_DIR.mkdir(parents=True, exist_ok=True)
    separator = Separator(log_level=logging.WARNING, model_file_dir=str(VOCALS_MODEL_DIR), output_single_stem="vocals")
    separator.load_model(VOCALS_MODEL)
    return separator


@functools.cache
def _separation_model(name: str):
    """Load a Demucs model once per process; downloads its weights on first use."""
    from demucs.pretrained import get_model

    if name not in DEMUCS_MODELS:
        raise ValueError(f"unknown separation model {name!r}, expected one of {SEPARATION_MODELS}")
    model = get_model(name)
    model.eval()
    return model


def _torch_device() -> str:
    import torch

    return "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"


def heard_notes(notes_by_stem: dict[str, list]) -> list:
    """Every note heard across the stems, one per sound: the accompaniment stems' notes quieter than
    LEAKED_NOTE_AMPLITUDE (amplitude is a note's 4th value) dropped, then the duplicates between stems merged."""
    return drop_stem_duplicates([
        [note for note in notes if stem not in ACCOMPANIMENT_STEMS or note[3] >= LEAKED_NOTE_AMPLITUDE]
        for stem, notes in notes_by_stem.items()
    ])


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
