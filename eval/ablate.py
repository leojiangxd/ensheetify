"""Oracle ablations: swap a pipeline stage's output for the truth's (an "oracle", a perfect stage) and see how much
the report card improves. The stage whose oracle helps most is where the error comes from.

    uv run python -m eval.ablate [--songs NAME...] [--out tests/out/ablation.json] [--jobs N]
                                 [--separate htdemucs|htdemucs_6s] [--arrange]

Runs every song through {tracked, truth} beats and downbeats x {transcribed, truth} notes, plus truth downbeats
alone. Truth notes keep their pitches and times and get a fixed amplitude; truth beats are the score's beats.
"""
import argparse
import dataclasses
import functools
import json
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from ensheet.separate import SEPARATION_MODELS
from eval.report import COLUMNS, aggregate, print_table, rounded_scores, variant_name
from eval.truth import OUT, Truth, all_truths

ORACLE_AMPLITUDE = 0.6  # loudness (0-1) given to truth notes, which have none: a fixed mid-range value
CELLS = {  # cell of the ablation table -> (truth beats, truth downbeats, truth notes)
    "tracked beats, transcribed notes": (False, False, False),
    "truth downbeats only": (False, True, False),
    "truth beats, transcribed notes": (True, True, False),
    "tracked beats, truth notes": (False, False, True),
    "truth beats, truth notes": (True, True, True),
}


def ablate(truth: Truth, separation: str | None = None, arrange: bool = False) -> dict[str, dict]:
    from ensheet.analyze import analyze
    from ensheet.ingest import decode
    from ensheet.render import render

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work_dir:
        estimated = analyze(decode(truth.audio, Path(work_dir)), separation=separation, source_path=truth.audio)
    truth_notes = [(float(start), float(end), int(pitch), ORACLE_AMPLITUDE)
                   for (start, end), pitch in zip(truth.intervals, truth.pitches)]
    results = {}
    for cell, (oracle_beats, oracle_downbeats, oracle_notes) in CELLS.items():
        if (oracle_beats or oracle_downbeats) and len(truth.beats) < 2:
            continue  # a performance MIDI (eval.fetch_smd) has no beats to swap in
        analysis = dataclasses.replace(  # truth notes have no stems or sung line: an arrangement takes them as one mix
            estimated, notes=truth_notes if oracle_notes else estimated.notes,
            beats=truth.beats if oracle_beats else estimated.beats,
            downbeats=truth.downbeats if oracle_downbeats else estimated.downbeats,
            stems=None if oracle_notes else estimated.stems,
            melody=None if oracle_notes else estimated.melody)
        out_dir = (OUT / "ablation" / truth.name.replace("/", "_") / variant_name(separation, arrange)
                   / cell.replace(", ", "_").replace(" ", "-"))
        outputs = render(analysis, out_dir, truth.audio.stem, arrange=arrange)
        midi_path = next(path for path in outputs if path.suffix == ".mid")
        scores = rounded_scores(truth, midi_path)
        results[cell] = {column: scores[column] for column in COLUMNS} | {"category": truth.category}
    return results


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.ablate")
    parser.add_argument("--songs", nargs="*", help="only songs whose name contains one of these")
    parser.add_argument("--out", type=Path, default=OUT / "ablation.json")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--separate", choices=SEPARATION_MODELS, help="split instruments with this separation model first")
    parser.add_argument("--arrange", action="store_true", help="ablate the melody-and-chords arrangement")
    args = parser.parse_args()
    truths = {name: truth for name, truth in all_truths(args.songs) if not isinstance(truth, str)}
    songs: dict[str, dict[str, dict]] = {}
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        ablate_song = functools.partial(ablate, separation=args.separate, arrange=args.arrange)
        for name, result in zip(truths, pool.map(ablate_song, truths.values())):
            songs[name] = result
            print(name, flush=True)
    by_cell = {cell: aggregate({name: result[cell] for name, result in songs.items() if cell in result}) for cell in CELLS}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"variant": variant_name(args.separate, args.arrange), "songs": songs,
                                    "aggregate": by_cell}, indent=1))
    for group in sorted({group for cells in by_cell.values() for group in cells}):
        print_table(group, {cell: by_cell[cell][group] for cell in CELLS if group in by_cell[cell]})
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
