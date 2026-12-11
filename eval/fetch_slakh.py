"""Add BabySlakh to the truth set: 20 pop and rock band songs (guitars, bass, keys, strings, drums; no vocals)
rendered from MIDI with professional sample libraries, so the MIDI is in time with the audio (Manilow et al. 2019,
https://zenodo.org/records/4603870). License: CC BY 4.0. Audio is 16 kHz.

    uv run python -m eval.fetch_slakh
"""
import json
import shutil

from eval.fetch import DOWNLOADS, download, extract
from eval.truth import TRUTH

URL = "https://zenodo.org/api/records/4603870/files/babyslakh_16k.tar.gz/content"
PRIVATE = TRUTH / "pop" / "private"


def main() -> None:
    import pretty_midi

    dataset = DOWNLOADS / "babyslakh_16k"
    extract(download(URL, "babyslakh.tar.gz", "880 MB"), DOWNLOADS, dataset)
    for track in sorted(dataset.glob("Track*")):
        song = PRIVATE / f"slakh-{track.name[-5:]}"
        song.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(track / "mix.wav", song / "audio.wav")
        # all_src.mid also holds parts that were not rendered into the mix; only the parts with their own MIDI file
        # in MIDI/ (one per stem, i.e. per instrument track of the mix) are heard
        midi = pretty_midi.PrettyMIDI(str(track / "all_src.mid"))
        midi.instruments = [instrument for stem in sorted((track / "MIDI").glob("*.mid"))
                            for instrument in pretty_midi.PrettyMIDI(str(stem)).instruments]
        midi.write(str(song / "truth.mid"))
        (song / "meta.json").write_text(json.dumps({
            "source": f"BabySlakh {track.name}", "license": "CC BY 4.0", "style": "pop/rock band (rendered)",
            "has_vocals": False, "has_melody": False, "has_beats": True,
        }, indent=2))
        print(song)


if __name__ == "__main__":
    main()
