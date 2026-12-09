"""Oracle ablations: swap a pipeline stage's output for the truth's and see how much the report card improves.
The stage whose oracle helps most is where the error comes from.

    uv run python -m eval.ablate [--songs NAME...] [--out tests/out/ablation.json] [--jobs N]

Runs every song through {tracked, truth} beats and downbeats x {transcribed, truth} notes, plus truth downbeats
alone. Truth notes keep their pitches and times and get a fixed amplitude; truth beats are the score's beats.
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from eval import metrics
from eval.report import COLUMNS, aggregate, print_table
from eval.truth import OUT, Truth, all_truths

ORACLE_AMPLITUDE = 0.6
CELLS = {  # cell name -> (truth beats, truth downbeats, truth notes)
    "tracked beats, transcribed notes": (False, False, False),
    "truth downbeats only": (False, True, False),
    "truth beats, transcribed notes": (True, True, False),
    "tracked beats, truth notes": (False, False, True),
    "truth beats, truth notes": (True, True, True),
}


def ablate(truth: Truth) -> dict[str, dict]:
    from ensheet.pipeline import analyze, decode, render

    wav_path = decode(truth.audio)
    estimated = analyze(wav_path)
    truth_notes = [(float(start), float(end), int(pitch), ORACLE_AMPLITUDE)
                   for (start, end), pitch in zip(truth.intervals, truth.pitches)]
    results = {}
    for cell, (oracle_beats, oracle_downbeats, oracle_notes) in CELLS.items():
        if (oracle_beats or oracle_downbeats) and len(truth.beats) < 2:
            continue  # a performance MIDI (eval.fetch_smd) has no beats to swap in
        analysis = analyze(wav_path, notes=truth_notes if oracle_notes else estimated.notes,
                           beats=truth.beats if oracle_beats else estimated.beats,
                           downbeats=truth.downbeats if oracle_downbeats else estimated.downbeats)
        out_dir = OUT / "ablation" / truth.name.replace("/", "_") / cell.replace(", ", "_").replace(" ", "-")
        midi_path = next(path for path in render(analysis, out_dir, truth.audio.stem) if path.suffix == ".mid")
        scores = metrics.score(truth, midi_path)
        results[cell] = {column: None if scores[column] is None else round(float(scores[column]), 4) for column in COLUMNS}
        results[cell]["category"] = truth.category
    return results


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.ablate")
    parser.add_argument("--songs", nargs="*", help="only songs whose name contains one of these")
    parser.add_argument("--out", type=Path, default=OUT / "ablation.json")
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    truths = {name: truth for name, truth in all_truths(args.songs) if not isinstance(truth, str)}
    songs: dict[str, dict[str, dict]] = {}
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for name, result in zip(truths, pool.map(ablate, truths.values())):
            songs[name] = result
            print(name, flush=True)
    by_cell = {cell: aggregate({name: result[cell] for name, result in songs.items() if cell in result}) for cell in CELLS}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"songs": songs, "aggregate": by_cell}, indent=1))
    for group in sorted({group for cells in by_cell.values() for group in cells}):
        print_table(group, {cell: by_cell[cell][group] for cell in CELLS if group in by_cell[cell]})
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
