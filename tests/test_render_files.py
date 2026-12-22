"""The files a song ends up as: exported, retitled, and the temporary ones cleaned up."""
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import mido
import numpy as np
import pytest

from ensheet import analyze, ingest, pipeline
from ensheet.analyze import Analysis
from ensheet.render import MAX_BEAT_SECONDS, fill_long_beat_gaps, render, retitle


def test_long_silence_between_beats_still_exports(tmp_path):
    beats = np.concatenate([np.arange(0.0, 5.0, 0.5), np.arange(25.0, 30.0, 0.5)])
    filled = fill_long_beat_gaps(beats)
    assert np.allclose(np.diff(filled), 0.5) and set(beats) <= set(filled)
    assert np.diff(fill_long_beat_gaps(np.array([0.0, 40.0]))).max() <= MAX_BEAT_SECONDS

    notes = [(float(beat), float(beat) + 0.4, 60, 0.7) for beat in beats]
    midi_path = render(Analysis(notes, beats, np.array([])), tmp_path, "song")[0]
    seconds, starts = 0.0, []
    for message in mido.MidiFile(str(midi_path)):
        seconds += message.time
        if message.type == "note_on" and message.velocity:
            starts.append(seconds)
    assert np.allclose(starts, beats, atol=0.01)


def test_a_song_can_be_retitled_from_any_thread(tmp_path):
    beats = np.arange(0.0, 5.0, 0.5)
    render(Analysis([(0.0, 0.4, 60, 0.7)], beats, np.array([])), tmp_path, "song")
    for title in ("First", "Second"):  # the API answers each request on whichever thread is free
        with ThreadPoolExecutor(1) as other_thread:
            other_thread.submit(retitle, tmp_path, "song", title).result()
    assert "Second" in (tmp_path / "song.musicxml").read_text(encoding="utf-8")


def test_retitle_changes_only_the_title(tmp_path):
    beats = np.arange(0.0, 5.0, 0.5)
    midi_path, musicxml_path, pdf_path = render(
        Analysis([(float(beat), float(beat) + 0.4, 60, 0.7) for beat in beats], beats, np.array([])), tmp_path, "song", title="Old & <1>")
    before, midi, pdf = musicxml_path.read_text(encoding="utf-8"), midi_path.read_bytes(), pdf_path.read_bytes()

    title = r"Rock & Roll \1 晴天"
    retitle(tmp_path, "song", title)

    after = musicxml_path.read_text(encoding="utf-8")
    assert after == before.replace("Old &amp; &lt;1&gt;", title.replace("&", "&amp;"))
    assert after.count("晴天") == 2 and midi_path.read_bytes() == midi and pdf_path.read_bytes() != pdf
    assert {path.name for path in tmp_path.iterdir()} == {"song.mid", "song.musicxml", "song.pdf"}


def test_run_leaves_no_temporary_audio(tmp_path, monkeypatch):
    work_root = tmp_path / "temp"
    work_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(work_root))
    seen = []
    monkeypatch.setattr(ingest, "decode", lambda audio, out_dir: seen.append(out_dir) or out_dir / "audio.wav")
    monkeypatch.setattr(analyze, "analyze", lambda wav_path, **kwargs: wav_path.write_bytes(b"x") and
                        Analysis([(0.0, 0.4, 60, 0.7)], np.arange(4.0), np.array([])))
    pipeline.run(tmp_path / "song.mp3", tmp_path / "out")
    assert seen[0].parent == work_root and not list(work_root.iterdir())


def test_long_file_is_refused_without_decoding_all_of_it(tmp_path):
    long_file = tmp_path / "long.opus"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "1800", "-b:a", "6k",
                    str(long_file)], check=True)
    with pytest.raises(ingest.AudioTooLongError):
        ingest.decode(long_file, tmp_path)
    assert (tmp_path / "audio.wav").stat().st_size < 1.01 * (ingest.MAX_DURATION_SECONDS + 1) * ingest.SAMPLE_RATE * 2
