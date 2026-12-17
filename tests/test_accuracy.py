"""End-to-end accuracy: render each truth score in tests/data/truth/<category>/ to audio, run the pipeline on it
and compare the pipeline's output with the score.

Truth files are scores: MusicXML (.musicxml, .mxl, .xml) or MuseScore (.mscz). MuseScore plays them back to MIDI.
A score knows both when each note sounds and how it is written, so each song is checked three ways
(see eval/metrics.py): onset F1, beat F-measure and notation. A plain .mid truth only gets onset F1.

Categories, each with its own floors so a change can't trade one for the other unnoticed:
- piano/: rendered with the piano SoundFont tests/data/piano.sf2 (or $ENSHEET_SOUNDFONT)
- band/: rendered with a General MIDI SoundFont, by default TimGM6mb.sf2 shipped with pretty-midi
  (or $ENSHEET_BAND_SOUNDFONT); each part plays with its instrument's MIDI program, percussion as drums

Each song runs once per pipeline variant in $ENSHEET_SEPARATIONS (comma-separated, default every Demucs model): "none"
is the mix transcribed as one, "htdemucs" / "htdemucs_6s" split it with Demucs first (4 or 6 stems). "htdemucs_roformer"
only changes the vocals, which these songs mostly lack, at minutes per song, so it runs only when named. Compare their
report lines; e.g. `ENSHEET_SEPARATIONS=none pytest` runs only the plain pipeline.

Needs `fluidsynth` on PATH and MuseScore 4 (or $ENSHEET_MUSESCORE). Run with `pytest tests/test_accuracy.py -s` to
see the scores; the rendered audio is kept in tests/out/eval/<song>/ and the pipeline output per variant in
tests/out/eval/<song>/<variant>/. The full report card, with real recordings and rubato variants, is `python -m eval.report`.
"""
import os

import pytest

from eval import metrics
from eval.truth import OUT, TruthUnavailable, load_rendered, rendered_truths
from ensheet.pipeline import run
from ensheet.separate import DEMUCS_MODELS

# regression floors per category; raise them as the pipeline improves
MIN_ONSET_F1 = {"piano": 0.5, "band": 0.5}
MIN_BEAT_F = {"piano": 0.8, "band": 0.8}
MIN_NOTATION = {"piano": 0.8, "band": 0.8}
SEPARATIONS = os.environ.get("ENSHEET_SEPARATIONS", ",".join(("none",) + DEMUCS_MODELS)).split(",")

TRUTHS = rendered_truths()


@pytest.mark.skipif(not TRUTHS, reason="no truth scores in tests/data/truth/piano or tests/data/truth/band")
@pytest.mark.parametrize("separation", SEPARATIONS)
@pytest.mark.parametrize("category, truth_path", TRUTHS, ids=[f"{category}/{path.stem}" for category, path in TRUTHS])
def test_matches_truth(category, truth_path, separation):
    try:
        truth = load_rendered(category, truth_path)
    except TruthUnavailable as error:
        pytest.skip(str(error))
    outputs = run(truth.audio, OUT / "eval" / truth.name.replace("/", "_") / separation,
                  separation=None if separation == "none" else separation)
    output_midi = next(path for path in outputs if path.suffix == ".mid")
    result = metrics.score(truth, output_midi)
    report = (
        f"\n{truth.name} [{separation}]: precision {result['onset_precision']:.2f}  recall {result['onset_recall']:.2f}  "
        f"F1 {result['onset_f1']:.2f}  notes {result['notes']} vs {result['truth_notes']} true  "
        f"re-hits {result['rehits']} vs {result['truth_rehits']} true"
    )
    if result["notation"] is None:
        print(report + "  (MIDI truth: beat and notation not checked)")
        assert result["onset_f1"] >= MIN_ONSET_F1[category]
        return
    print(report + f"  beat F {result['beat_f']:.2f}  notation {result['notation']:.2f}")
    assert result["onset_f1"] >= MIN_ONSET_F1[category]
    assert result["beat_f"] >= MIN_BEAT_F[category]
    assert result["notation"] >= MIN_NOTATION[category]
