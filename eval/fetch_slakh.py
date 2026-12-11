"""Add BabySlakh to the truth set: 20 pop and rock band songs (guitars, bass, keys, strings, drums; no vocals)
rendered from MIDI with professional sample libraries, so the MIDI is in time with the audio (Manilow et al. 2019,
https://zenodo.org/records/4603870). License: CC BY 4.0. Audio is 16 kHz.

    uv run python -m eval.fetch_slakh
"""
import json
import shutil
import tarfile
import urllib.request

from eval.truth import TRUTH

URL = "https://zenodo.org/api/records/4603870/files/babyslakh_16k.tar.gz/content"
PRIVATE = TRUTH / "pop" / "private"
DOWNLOADS = TRUTH / "real" / "private" / "_downloads"


def main() -> None:
    import pretty_midi

    archive = DOWNLOADS / "babyslakh.tar.gz"
    if not archive.is_file():
        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        print(f"downloading {URL} (880 MB)")
        urllib.request.urlretrieve(URL, archive)
    if not (DOWNLOADS / "babyslakh_16k").is_dir():
        with tarfile.open(archive) as tar:
            tar.extractall(DOWNLOADS, filter="data")
    for track in sorted((DOWNLOADS / "babyslakh_16k").glob("Track*")):
        song = PRIVATE / f"slakh-{track.name[-5:]}"
        song.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(track / "mix.wav", song / "audio.wav")
        # all_src.mid also holds parts that were not rendered into the mix; only the stems' MIDI files are heard
        midi = pretty_midi.PrettyMIDI(str(track / "all_src.mid"))
        midi.instruments = [inst for stem in sorted((track / "MIDI").glob("*.mid"))
                            for inst in pretty_midi.PrettyMIDI(str(stem)).instruments]
        midi.write(str(song / "truth.mid"))
        (song / "meta.json").write_text(json.dumps({
            "source": f"BabySlakh {track.name}", "license": "CC BY 4.0", "style": "pop/rock band (rendered)",
            "has_vocals": False, "has_melody": False, "has_beats": True,
        }, indent=2))
        print(song)


if __name__ == "__main__":
    main()
