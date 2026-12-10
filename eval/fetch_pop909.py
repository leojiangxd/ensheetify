"""Add sung pop songs to the truth set: POP909's human piano arrangements (MELODY, BRIDGE and PIANO tracks, with
beats and chords; Wang et al. 2020, https://github.com/music-x-lab/POP909-Dataset, MIT license) against the original
recordings, which POP909 does not ship. Each recording is looked up on YouTube by title and artist and kept in the
git-ignored private/ folder; it is for private evaluation only.

A search can return a live version, a cover or another song, so each of the top candidates is aligned to the
arrangement (eval.align) and the best kept, if its alignment quality reaches MIN_ALIGNMENT_QUALITY. Listen to a few
overlay.wav files (recording left, arrangement right) before trusting a new batch.

The arrangement is not the recording's notes, so only beat, downbeat, melody and chords are scored (eval.metrics).

    uv run python -m eval.fetch_pop909 [--count 30]
"""
import argparse
import json
import shutil
import tempfile
import urllib.request
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path

import numpy as np

from eval import align
from eval.truth import TRUTH

URL = "https://github.com/music-x-lab/POP909-Dataset/archive/refs/heads/master.zip"
PRIVATE = TRUTH / "sung" / "private"
DOWNLOADS = TRUTH / "real" / "private" / "_downloads"
CANDIDATES = 3
MAX_LENGTH_DIFFERENCE = 0.15  # the arrangement covers the whole recording, give or take an intro or a fade
MIN_ALIGNMENT_QUALITY = 0.7  # the right recording scored 0.78-0.80, another POP909 song 0.44-0.52 (eval.align.quality)
SPREADSHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def songs(index_path: Path) -> list[dict]:
    """index.xlsx rows (song_id, name, artist, ...), read without a spreadsheet library: its strings are inline."""
    with zipfile.ZipFile(index_path) as workbook:
        rows = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml")).iter(f"{SPREADSHEET}row")
        header, *body = [["".join(cell.itertext()) for cell in row.iter(f"{SPREADSHEET}c")] for row in rows]
    return [dict(zip(header, row)) for row in body]


def main() -> None:
    import pretty_midi
    import yt_dlp

    from ensheet.pipeline import decode

    parser = argparse.ArgumentParser(prog="python -m eval.fetch_pop909")
    parser.add_argument("--count", type=int, default=30, help="songs to try, spread evenly over the 909")
    args = parser.parse_args()

    archive = DOWNLOADS / "pop909.zip"
    if not archive.is_file():
        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        print(f"downloading {URL} (50 MB)")
        urllib.request.urlretrieve(URL, archive)
    dataset = DOWNLOADS / "POP909-Dataset-master" / "POP909"
    if not dataset.is_dir():
        with zipfile.ZipFile(archive) as zip_file:
            zip_file.extractall(DOWNLOADS)
    index = songs(dataset / "index.xlsx")
    for row in [index[i] for i in np.linspace(0, len(index) - 1, args.count).round().astype(int)]:
        song_dir = PRIVATE / f"pop909-{row['song_id']}"
        if (song_dir / "alignment.json").is_file():
            continue
        source = dataset / row["song_id"]
        midi_path = source / f"{row['song_id']}.mid"
        length = pretty_midi.PrettyMIDI(str(midi_path)).get_end_time()
        best = None
        work = Path(tempfile.mkdtemp())
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "format": "bestaudio/best",
                               "outtmpl": str(work / "%(id)s.%(ext)s")}) as downloader:
            search = downloader.extract_info(f"ytsearch{CANDIDATES}:{row['name']} {row['artist']}", download=False)
            for entry in search.get("entries") or []:
                if abs((entry.get("duration") or 0) - length) > MAX_LENGTH_DIFFERENCE * length:
                    continue
                try:
                    info = downloader.process_ie_result(entry, download=True)
                    wav_path = decode(Path(downloader.prepare_filename(info)))
                    pairs, quality = align.align(wav_path, midi_path, work)
                except Exception as error:  # noqa: BLE001 - one unavailable or unreadable video must not stop the batch
                    print(f"  {row['song_id']} {entry.get('id')}: {type(error).__name__}: {error}")
                    continue
                print(f"  {row['song_id']} {entry.get('id')}: alignment quality {quality:.3f}")
                if best is None or quality > best[0]:
                    best = (quality, pairs, wav_path, entry)
        if best is None or best[0] < MIN_ALIGNMENT_QUALITY:
            print(f"skipped pop909-{row['song_id']}: no recording aligns (best {best and round(best[0], 3)})")
            shutil.rmtree(work, ignore_errors=True)
            continue
        quality, pairs, wav_path, entry = best
        song_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(wav_path, song_dir / "audio.wav")
        shutil.copyfile(midi_path, song_dir / "truth.mid")
        for name in ("beat_midi.txt", "chord_midi.txt"):
            shutil.copyfile(source / name, song_dir / name)
        align.write_overlay(song_dir / "audio.wav", midi_path, pairs, song_dir / "overlay.wav")
        (song_dir / "meta.json").write_text(json.dumps({
            "source": f"POP909 {row['song_id']}: {row['name']} - {row['artist']}", "license": "MIT (arrangement)",
            "audio": f"https://youtu.be/{entry['id']}", "style": "Chinese pop (sung)", "has_vocals": True,
            "has_melody": True, "has_beats": True, "melody_part": "MELODY", "arrangement": True,
        }, indent=2))
        align.save(pairs, quality, song_dir / "alignment.json")  # last: its presence marks the song complete
        shutil.rmtree(work, ignore_errors=True)
        print(song_dir)


if __name__ == "__main__":
    main()
