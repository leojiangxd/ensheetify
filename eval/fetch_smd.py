"""Add real piano recordings from Saarland Music Data (SMD) to the truth set: a Yamaha Disklavier recorded by
microphones while it logged the keys played, so the MIDI is in time with the audio (Müller et al. 2011,
https://zenodo.org/records/24585449). License: CC BY-NC-SA 3.0, kept in the git-ignored private/ folder.

The MIDI is a performance with no tempo map, so beats are not scored. The shortest piece of each composer is taken
(about 10) to keep the report quick.

    uv run python -m eval.fetch_smd
"""
import json
import zipfile
from pathlib import PurePosixPath

from eval.fetch import download
from eval.truth import TRUTH

URL = "https://zenodo.org/api/records/24585449/files/SMD-piano_v2-1.zip/content"
PRIVATE = TRUTH / "real-piano" / "private"


def main() -> None:
    # read straight from the 3.2 GB zip: only about a dozen of its files are needed
    with zipfile.ZipFile(download(URL, "smd.zip", "3.2 GB")) as zip_file:
        wav_by_piece = {PurePosixPath(info.filename).stem: info for info in zip_file.infolist()
                        if info.filename.startswith("wav_22050_mono/") and info.filename.endswith(".wav")}
        shortest: dict[str, str] = {}  # composer -> piece
        for piece, info in sorted(wav_by_piece.items()):
            composer = piece.split("_")[0]
            if composer not in shortest or info.file_size < wav_by_piece[shortest[composer]].file_size:
                shortest[composer] = piece
        for piece in sorted(shortest.values()):
            song = PRIVATE / f"smd-{piece.split('_')[0]}-{piece.split('_')[1]}"
            song.mkdir(parents=True, exist_ok=True)
            (song / "audio.wav").write_bytes(zip_file.read(wav_by_piece[piece]))
            (song / "truth.mid").write_bytes(zip_file.read(f"midi/{piece}.mid"))
            (song / "meta.json").write_text(json.dumps({
                "source": f"SMD {piece}", "license": "CC BY-NC-SA 3.0", "style": "classical piano (recorded)",
                "has_vocals": False, "has_melody": True, "has_beats": False,
            }, indent=2))
            print(song)


if __name__ == "__main__":
    main()
