"""Report card: run the pipeline on every truth song and print the metrics, per song and per category.

    uv run python -m eval.report [--songs NAME...] [--out tests/out/report.json] [--compare eval/baseline.json] [--jobs N]
                                 [--separate htdemucs|htdemucs_6s] [--arrange] [--cache]

--songs keeps songs whose name contains any of the given strings (e.g. --songs swd-SC06-05 piano/).
--separate and --arrange score that version of the pipeline (see ensheet.pipeline.run): --separate splits the mix
into stems (vocals, bass, drums, other) with a Demucs model first, --arrange writes a playable melody-and-chords part.
Each song's audio is kept in tests/out/eval/<song>/ and the pipeline output in tests/out/eval/<song>/<variant>/.
--cache reuses each song's analysis (separation, transcription, beats, melody) from tests/out/cache/, so a run after a
change to arranging or rendering takes minutes instead of an hour. Leave it off after changing analyze or separate
without bumping ANALYSIS_VERSION: the cache would score the old analysis.
"""
import argparse
import functools
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from ensheet.separate import SEPARATION_MODELS
from eval import metrics
from eval.truth import OUT, Truth, all_truths

COLUMNS = {  # metric -> column header; metrics.score returns more (precision, recall, note counts) for the JSON
    "onset_f1": "onset F1", "melody_f1": "melody F1", "beat_f": "beat F", "downbeat_f": "downbeat F", "chord_acc": "chords",
    "notation": "notation", "playable_pct": "playable",
}
CHANGE_THRESHOLD = 0.01  # a song counts as better or worse on a metric when it moved more than this


def variant_name(separation: str | None, arrange: bool) -> str:
    """The pipeline version's name, e.g. "plain" or "htdemucs+arranged": its output folder and the report's "variant"."""
    return "+".join([*([separation] if separation else []), *(["arranged"] if arrange else [])]) or "plain"


def rounded_scores(truth: Truth, midi_path: Path) -> dict:
    """metrics.score with floats rounded to 4 places, so reports diff cleanly."""
    return {key: round(float(value), 4) if isinstance(value, float | np.floating) else value
            for key, value in metrics.score(truth, midi_path).items()}


def evaluate(truth: Truth, separation: str | None = None, arrange: bool = False, cache: bool = False) -> dict | str:
    """The song's metrics, or the error that stopped it: one broken song must not lose a long run's results."""
    try:
        from ensheet.pipeline import run

        out_dir = OUT / "eval" / truth.name.replace("/", "_") / variant_name(separation, arrange)
        outputs = run(truth.audio, out_dir, separation=separation, arrange=arrange, cache_dir=OUT / "cache" if cache else None)
        midi_path = next(path for path in outputs if path.suffix == ".mid")
        return {**rounded_scores(truth, midi_path), "category": truth.category}
    except Exception as error:  # noqa: BLE001
        return f"{type(error).__name__}: {error}"


def aggregate(songs: dict[str, dict]) -> dict[str, dict]:
    """Mean of each metric per category and over all songs; a metric that is None for a song is left out of its mean."""
    groups: dict[str, list[dict]] = {"all": list(songs.values())}
    for result in songs.values():
        groups.setdefault(result["category"], []).append(result)
    return {group: {column: _mean_of_scored([result[column] for result in results]) for column in COLUMNS}
            | {"songs": len(results)}
            for group, results in groups.items()}


def print_table(title: str, rows: dict[str, dict], baseline: dict[str, dict] | None = None) -> None:
    """One line per row, one column per metric; with a baseline each value is followed by its change."""
    width = max([len(title), *map(len, rows)])
    delta_width = 7 if baseline else 0  # " +0.123"
    print(f"\n{title:<{width}}  " + "  ".join(f"{header:>{len(header) + delta_width}}" for header in COLUMNS.values()))
    for name, row in rows.items():
        cells = []
        for column, header in COLUMNS.items():
            value = row.get(column)
            text = "-" if value is None else f"{value:.3f}"
            if baseline is not None:
                before = (baseline.get(name) or {}).get(column)
                text += f" {value - before:+.3f}" if value is not None and before is not None else "       "
            cells.append(f"{text:>{len(header) + delta_width}}")
        print(f"{name:<{width}}  " + "  ".join(cells))


def song_changes(songs: dict[str, dict], baseline: dict[str, dict]) -> dict[str, dict[str, tuple[int, int]]]:
    """Per category and over all songs: (songs better, songs worse) on each metric than in the baseline, counting only
    songs in both with the metric scored and a change over CHANGE_THRESHOLD. A mean that moves because of two songs
    shows here as 2 against 0."""
    changes: dict[str, dict[str, list[int]]] = {}
    for name, result in songs.items():
        before = baseline.get(name)
        if before is None:
            continue
        for group in ("all", result["category"]):
            for column in COLUMNS:
                counts = changes.setdefault(group, {}).setdefault(column, [0, 0])
                if result.get(column) is None or before.get(column) is None:
                    continue
                delta = result[column] - before[column]
                if abs(delta) > CHANGE_THRESHOLD:
                    counts[0 if delta > 0 else 1] += 1
    return {group: {column: tuple(counts) for column, counts in columns.items()} for group, columns in changes.items()}


def print_changes(changes: dict[str, dict[str, tuple[int, int]]]) -> None:
    title = f"songs better/worse (>{CHANGE_THRESHOLD})"
    width = max([len(title), *map(len, changes)])
    print(f"\n{title:<{width}}  " + "  ".join(f"{header:>{max(len(header), 7)}}" for header in COLUMNS.values()))
    for group, columns in changes.items():
        print(f"{group:<{width}}  " + "  ".join(f"{'%d/%d' % columns[column]:>{max(len(header), 7)}}"
                                                for column, header in COLUMNS.items()))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.report")
    parser.add_argument("--songs", nargs="*", help="only songs whose name contains one of these")
    parser.add_argument("--out", type=Path, default=OUT / "report.json")
    parser.add_argument("--compare", type=Path, help="an earlier report (e.g. eval/baseline.json) to print deltas against")
    parser.add_argument("--jobs", type=int, default=1, help="songs run in parallel (each loads its own models)")
    parser.add_argument("--separate", choices=SEPARATION_MODELS, help="split instruments with this separation model first")
    parser.add_argument("--arrange", action="store_true", help="score the melody-and-chords arrangement")
    parser.add_argument("--cache", action="store_true", help="reuse each song's analysis from tests/out/cache/")
    args = parser.parse_args()
    variant = variant_name(args.separate, args.arrange)

    truths, unavailable = {}, {}
    for name, truth in all_truths(args.songs):
        if isinstance(truth, str):
            unavailable[name] = truth
            print(f"skipped {name}: {truth}")
        else:
            truths[name] = truth
    songs = {}
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        score_song = functools.partial(evaluate, separation=args.separate, arrange=args.arrange, cache=args.cache)
        for name, result in zip(truths, pool.map(score_song, truths.values())):
            if isinstance(result, str):
                unavailable[name] = f"failed: {result}"
                print(f"FAILED {name}: {result}", flush=True)
                continue
            songs[name] = result
            print(f"{name}: " + "  ".join(f"{header} {'-' if result[column] is None else f'{result[column]:.3f}'}"
                                          for column, header in COLUMNS.items()), flush=True)

    report = {"variant": variant, "songs": songs, "aggregate": aggregate(songs), "unavailable": unavailable}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1))
    baseline = json.loads(args.compare.read_text()) if args.compare else None
    print_table("song", songs, baseline and baseline["songs"])
    print_table("aggregate", report["aggregate"], baseline and baseline["aggregate"])
    if baseline:
        print_changes(song_changes(songs, baseline["songs"]))
    if unavailable:
        print(f"\n{len(unavailable)} song(s) skipped; see 'unavailable' in {args.out}")
    print(f"\nwrote {args.out}")


def _mean_of_scored(values: list) -> float | None:
    present = [value for value in values if value is not None]
    return round(float(np.mean(present)), 4) if present else None


if __name__ == "__main__":
    main()
