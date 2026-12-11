"""Add the Schubert Winterreise Dataset (SWD) to the truth set: 24 songs for voice and piano, real recordings with
time-aligned note, measure and chord annotations (Weiß et al. 2021, https://zenodo.org/records/10839767).

License: CC BY 3.0. The recording used (SC06: Randall Scarlata, Jeremy Denk, 2006, published by the Isabella Stewart
Gardner Museum) must not be re-distributed in modified form; it stays in the git-ignored private/ folder and only
derived numbers are committed. SC06 is used over the dataset's other recording (HU33, 1933) because its modern
sound is closer to what users upload.

    uv run python -m eval.fetch_swd
"""
import csv
import json
import shutil
import urllib.request
import zipfile

import numpy as np

from eval.truth import TRUTH

URL = "https://zenodo.org/api/records/10839767/files/Schubert_Winterreise_Dataset_v2-1.zip/content"
PERFORMANCE = "SC06"
PRIVATE = TRUTH / "real" / "private"


def is_pickup(measure, measures) -> bool:
    return measure is measures[0] and measure.quarterLength < measure.barDuration.quarterLength


def measures_to_quarters(measure_positions: np.ndarray, measures) -> np.ndarray:
    """SWD writes positions as measure number + fraction of a full measure (12.5 = halfway through bar 12).
    A pickup bar (number 0) counts its fraction of a full bar ending at bar 1: 0.75 in 2/4 is an eighth before bar 1."""
    by_number = {m.number: m for m in measures}
    quarters = []
    for position in measure_positions:
        measure = by_number.get(int(np.floor(position))) or measures[-1]
        full = float(measure.barDuration.quarterLength)
        if is_pickup(measure, measures):
            quarters.append(float(measure.offset + measure.quarterLength) - (1 - (position - measure.number)) * full)
        else:
            quarters.append(float(measure.offset) + (position - measure.number) * full)
    return np.array(quarters)


def beat_quarters(measures) -> list[float]:
    """Beats per the time signature (dotted quarters in 6/8, halves in 2/2); a pickup's beats count back from bar 1."""
    beats, time_signature = [], None
    for measure in measures:
        time_signature = measure.timeSignature or time_signature
        beat = float(time_signature.beatDuration.quarterLength)
        count = int(np.ceil(float(measure.quarterLength) / beat - 1e-9))
        end = float(measure.offset + measure.quarterLength)
        beats += ([end - k * beat for k in range(count, 0, -1)] if is_pickup(measure, measures)
                  else [float(measure.offset) + k * beat for k in range(count)])
    return beats


def main() -> None:
    from music21 import converter

    downloads = PRIVATE / "_downloads"
    zip_path, extracted = downloads / "swd.zip", downloads / "swd"
    if not zip_path.is_file():
        downloads.mkdir(parents=True, exist_ok=True)
        print("downloading SWD (520 MB)...")
        urllib.request.urlretrieve(URL, zip_path)
    if not (extracted / "README.txt").is_file():
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(extracted)

    annotation = extracted / "02_Annotations"
    for score in sorted((extracted / "01_RawData" / "score_musicxml").glob("Schubert_D911-*.xml")):
        work = score.stem  # Schubert_D911-05
        song_dir = PRIVATE / f"swd-{PERFORMANCE}-{work.split('-')[1]}"
        song_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(extracted / "01_RawData" / "audio_wav" / f"{work}_{PERFORMANCE}.wav", song_dir / "audio.wav")
        shutil.copyfile(annotation / "ann_audio_note" / f"{work}_{PERFORMANCE}.csv", song_dir / "notes.csv")
        shutil.copyfile(annotation / "ann_audio_chord" / f"{work}_{PERFORMANCE}.csv", song_dir / "chords.csv")

        parsed = converter.parse(str(score))
        measures = list(parsed.parts[0].getElementsByClass("Measure"))
        with (annotation / "ann_audio_measure" / f"{work}_{PERFORMANCE}.csv").open(newline="") as file:
            rows = list(csv.DictReader(file, delimiter=";"))
        seconds = np.array([float(row["start"]) for row in rows])
        quarters = measures_to_quarters(np.array([float(row["measure"]) for row in rows]), measures)
        keep = np.r_[True, (np.diff(quarters) > 0) & (np.diff(seconds) > 0)]
        (song_dir / "alignment.json").write_text(json.dumps({
            "source": "SWD measure annotations",
            "points": np.round(np.stack([quarters[keep], seconds[keep]], axis=1), 4).tolist(),
            "downbeat_quarters": [float(m.offset) for m in measures if not is_pickup(m, measures)],
            "beat_quarters": beat_quarters(measures),
        }))
        time_signatures = sorted({ts.ratioString for ts in parsed.recurse().getElementsByClass("TimeSignature")})
        (song_dir / "meta.json").write_text(json.dumps({
            "source": f"Schubert Winterreise Dataset v2.1, {work}, performance {PERFORMANCE}",
            "license": "CC BY 3.0; recording must not be re-distributed in modified form",
            "style": "lied", "has_vocals": True, "time_signatures": time_signatures, "melody_instrument": "voice",
        }, indent=2))
        print(song_dir.name, time_signatures)


if __name__ == "__main__":
    main()
