"""Report card: run the pipeline on every truth song and print the metrics, per song and per category.

    uv run python -m eval.report [--songs NAME...] [--out tests/out/report.json] [--compare eval/baseline.json] [--jobs N]

--songs keeps songs whose name contains any of the given strings (e.g. --songs swd-SC06-05 piano/).
Each song's audio and pipeline output are kept in tests/out/eval/<song>/ for listening and inspection.
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from eval import metrics
from eval.truth import OUT, Truth, all_truths

COLUMNS = {  # metric -> column header
    "onset_f1": "onset F1", "melody_f1": "melody F1", "beat_f": "beat F", "downbeat_f": "downbeat F", "chord_acc": "chords",
    "notation": "notation", "playable_pct": "playable",
}


def evaluate(truth: Truth) -> dict | str:
    """The song's metrics, or the error that stopped it: one broken song must not lose a long run's results."""
    try:
        return _evaluate(truth)
    except Exception as error:  # noqa: BLE001
        return f"{type(error).__name__}: {error}"


def _evaluate(truth: Truth) -> dict:
    from ensheet.pipeline import run

    out_dir = OUT / "eval" / truth.name.replace("/", "_")
    midi_path = next(path for path in run(truth.audio, out_dir) if path.suffix == ".mid")
    scores = {key: round(float(value), 4) if isinstance(value, float | np.floating) else value
              for key, value in metrics.score(truth, midi_path).items()}
    return {**scores, "category": truth.category}


def aggregate(songs: dict[str, dict]) -> dict[str, dict]:
    """Mean of each metric per category and over all songs; a metric that is None for a song is left out of its mean."""
    groups: dict[str, list[dict]] = {"all": list(songs.values())}
    for result in songs.values():
        groups.setdefault(result["category"], []).append(result)
    return {group: {column: _mean([r[column] for r in results]) for column in COLUMNS} | {"songs": len(results)}
            for group, results in groups.items()}


def print_table(title: str, rows: dict[str, dict], baseline: dict[str, dict] | None = None) -> None:
    width = max([len(title), *map(len, rows)])
    print(f"\n{title:<{width}}  " + "  ".join(f"{header:>{len(header) + (7 if baseline else 0)}}" for header in COLUMNS.values()))
    for name, row in rows.items():
        cells = []
        for column, header in COLUMNS.items():
            value = row.get(column)
            text = "-" if value is None else f"{value:.3f}"
            if baseline is not None:
                before = (baseline.get(name) or {}).get(column)
                text += f" {value - before:+.3f}" if value is not None and before is not None else "       "
            cells.append(f"{text:>{len(header) + (7 if baseline else 0)}}")
        print(f"{name:<{width}}  " + "  ".join(cells))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.report")
    parser.add_argument("--songs", nargs="*", help="only songs whose name contains one of these")
    parser.add_argument("--out", type=Path, default=OUT / "report.json")
    parser.add_argument("--compare", type=Path, help="an earlier report (e.g. eval/baseline.json) to print deltas against")
    parser.add_argument("--jobs", type=int, default=1, help="songs run in parallel (each loads its own models)")
    args = parser.parse_args()

    truths, unavailable = {}, {}
    for name, truth in all_truths(args.songs):
        if isinstance(truth, str):
            unavailable[name] = truth
            print(f"skipped {name}: {truth}")
        else:
            truths[name] = truth
    songs = {}
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for name, result in zip(truths, pool.map(evaluate, truths.values())):
            if isinstance(result, str):
                unavailable[name] = f"failed: {result}"
                print(f"FAILED {name}: {result}", flush=True)
                continue
            songs[name] = result
            print(f"{name}: " + "  ".join(f"{header} {'-' if result[column] is None else f'{result[column]:.3f}'}"
                                          for column, header in COLUMNS.items()), flush=True)

    report = {"songs": songs, "aggregate": aggregate(songs), "unavailable": unavailable}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1))
    baseline = json.loads(args.compare.read_text()) if args.compare else None
    print_table("song", songs, baseline and baseline["songs"])
    print_table("aggregate", report["aggregate"], baseline and baseline["aggregate"])
    if unavailable:
        print(f"\n{len(unavailable)} song(s) skipped; see 'unavailable' in {args.out}")
    print(f"\nwrote {args.out}")


def _mean(values: list) -> float | None:
    present = [value for value in values if value is not None]
    return round(float(np.mean(present)), 4) if present else None


if __name__ == "__main__":
    main()
