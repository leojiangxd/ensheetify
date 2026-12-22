"""Ingest: decode any audio file to the mono WAV the later stages read."""
import subprocess
from pathlib import Path

MAX_DURATION_SECONDS = 600  # README: 10-minute audio limit
SAMPLE_RATE = 22050


class AudioTooLongError(ValueError):
    pass


def decode(audio_path: Path, out_dir: Path) -> Path:
    """Decode any ffmpeg-readable file to a mono WAV, out_dir/audio.wav."""
    import soundfile

    wav_path = out_dir / "audio.wav"
    subprocess.run(
        # one second past the limit is enough to refuse a longer file without unpacking hours of it
        ["ffmpeg", "-v", "error", "-y", "-i", str(audio_path), "-t", str(MAX_DURATION_SECONDS + 1),
         "-ac", "1", "-ar", str(SAMPLE_RATE), str(wav_path)],
        check=True,
    )
    if soundfile.info(str(wav_path)).duration > MAX_DURATION_SECONDS:
        raise AudioTooLongError(f"audio longer than {MAX_DURATION_SECONDS // 60} minutes")
    return wav_path
