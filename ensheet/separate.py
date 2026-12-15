"""Source separation: split a song into Demucs stems (one audio track per instrument group: vocals, bass, drums,
other) so each pitched instrument is transcribed on its own."""
import functools
import subprocess
import tempfile
from pathlib import Path

# same pitch starting this close in two stems is one note; the eval's window for counting a note start as found
STEM_DUPLICATE_SECONDS = 0.05
SEPARATION_MODELS = ("htdemucs", "htdemucs_6s")  # Demucs: 4 stems (drums, bass, other, vocals); 6 adds guitar, piano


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
