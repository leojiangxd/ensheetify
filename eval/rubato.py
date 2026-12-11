"""Rubato variants of rendered truths: a smooth random tempo curve plus onset jitter, applied to the truth MIDI.
Rubato is a player speeding up and slowing down freely within a piece.

Rendering a score gives perfectly steady audio, which flatters the beat tracker and quantizer; human players drift
in tempo (phrasing, ritardandos) and place single notes a little early or late.
"""
from collections.abc import Callable
from pathlib import Path

import numpy as np

TEMPO_SWING = 0.12  # largest tempo change either way (±12%): within the ±10-15% the plan asks for
TEMPO_CURVE_SECONDS = 4.0  # spacing of the random tempo points; smooth over a bar or two, like phrasing
ONSET_JITTER_SECONDS = 0.02  # std dev of a single note's timing error
MIN_NOTE_SECONDS = 0.03  # a jittered note never becomes shorter than this
SEED = 846  # fixed so the report is reproducible


def tempo_warp(end: float, rng: np.random.Generator) -> Callable[[np.ndarray], np.ndarray]:
    """Map original times to rubato times: the local tempo factor f(t) swings smoothly within ±TEMPO_SWING
    and the new time is the integral of 1/f, so a faster passage takes less time."""
    knots = np.arange(0.0, end + 2 * TEMPO_CURVE_SECONDS, TEMPO_CURVE_SECONDS)
    factors = 1 + TEMPO_SWING * np.clip(rng.normal(0, 0.6, len(knots)), -1, 1)  # clipped: never past TEMPO_SWING
    grid = np.linspace(0.0, knots[-1], int(knots[-1] * 100) + 1)
    tempo = np.interp(grid, knots, factors)  # piecewise linear, so the tempo never jumps
    elapsed = np.concatenate([[0.0], np.cumsum(np.diff(grid) / tempo[:-1])])
    return lambda seconds: np.interp(np.asarray(seconds, dtype=float), grid, elapsed)


def add_rubato(midi, out_path: Path, seed: int = SEED) -> Callable[[np.ndarray], np.ndarray]:
    """Move every note of the PrettyMIDI in place (tempo curve, then jitter on onsets), write it to out_path for
    rendering and return the tempo curve, to move beats and downbeats the same way.

    Notes are moved in place so a caller that read notes and written positions from `midi` before can read the new
    times from the same note objects, in the same order."""
    rng = np.random.default_rng(seed)
    warp = tempo_warp(midi.get_end_time(), rng)
    for instrument in midi.instruments:
        for midi_note in instrument.notes:
            start, end = warp([midi_note.start, midi_note.end])
            midi_note.start = max(0.0, start + rng.normal(0, ONSET_JITTER_SECONDS))
            midi_note.end = max(end, midi_note.start + MIN_NOTE_SECONDS)
    midi.write(str(out_path))
    return warp
