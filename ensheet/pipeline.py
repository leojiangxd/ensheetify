"""Audio to sheet music, one module per stage: ingest (decode) -> separate (optional Demucs stems) -> analyze
(transcribe, track beats) -> arrange (optional, inside render) -> render (quantize to beats, detect key, export
MusicXML, MIDI and PDF)."""
import tempfile
from pathlib import Path

from ensheet import analyze, ingest, render


def run(audio_path: Path, out_dir: Path, grid_subdivision: int = 16, tuplets: bool = True,
        title: str | None = None, separation: str | None = None, arrange: bool = False,
        cache_dir: Path | None = None) -> list[Path]:
    """separation: a model from SEPARATION_MODELS to transcribe each pitched stem on its own, None for the mix.
    arrange: write a melody-and-accompaniment piano part (arrange_for_piano) instead of every note heard."""
    # Windows can't delete a file a model library still holds open; that must not fail a finished song
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work_dir:
        wav_path = ingest.decode(audio_path, Path(work_dir))
        if cache_dir:
            analysis = analyze.cached_analyze(wav_path, cache_dir, separation, audio_path)
        else:
            analysis = analyze.analyze(wav_path, separation=separation, source_path=audio_path)
    return render.render(analysis, out_dir, audio_path.stem, grid_subdivision, tuplets, title, arrange)
