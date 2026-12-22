# Evaluation findings

Oracle ablation (`uv run python -m eval.ablate`, 2026-12-10) on 66 songs, with the pipeline after Phase 3 (meter
and pickup from beat_this's downbeats, voted in 12-beat windows). Each row swaps a stage's output for the truth's.

| Group | Songs | What |
|---|---|---|
| `real` | 24 | real voice-and-piano recordings (Schubert Winterreise Dataset) |
| `real-piano` | 12 | real piano recordings, one per composer (Saarland Music Data); no beats in the truth |
| `pop` | 20 | pop/rock band songs synthesized from MIDI (BabySlakh); no vocals, no melody label |
| `piano`, `band` | 2 + 8 | rendered scores (1 piano, 4 band) and their rubato variants (committed) |

**Real voice and piano** (where users are):

| | onset F1 | melody F1 | beat F | downbeat F | chords | notation |
|---|---|---|---|---|---|---|
| tracked beats, transcribed notes | 0.420 | 0.132 | 0.697 | 0.486 | 0.435 | 0.316 |
| truth downbeats only | 0.420 | 0.132 | 0.697 | 0.509 | 0.435 | 0.316 |
| truth beats, transcribed notes | 0.378 | 0.114 | 0.991 | 0.981 | 0.481 | 0.437 |
| tracked beats, truth notes | 0.749 | 0.227 | 0.693 | 0.483 | 0.602 | 0.267 |
| truth beats, truth notes | 0.655 | 0.201 | 0.991 | 0.981 | 0.633 | 0.388 |

**Pop band:** onset F1 0.377 → 0.807 with truth notes; beat F 0.839 → 0.993 and downbeat F 0.621 → 0.959 with truth
beats; truth downbeats alone 0.621 → 0.685. **Real piano:** onset F1 0.601 → 0.834 and melody F1 0.475 → 0.640 with
truth notes. Rendered piano: onset F1 0.81 → 0.95 with truth notes, notation 0.95 → 1.00 with truth beats.

## Ranked error sources

1. **Transcription (notes).** Still the biggest lever everywhere: truth notes raise onset F1 by 0.33 (voice and
   piano), 0.43 (pop band) and 0.23 (solo piano). basic-pitch does far better on solo piano than on a mix with voice
   or a band, so separating the stems first (Phase 4) is the step that helps most, then melody (Phase 5).
2. **Melody is not found at all.** Melody F1 on the Lieder stays at 0.20-0.23 even with truth notes and beats. The
   voice is sung mostly below middle C, so the middle-C hand split puts it in the left hand, and the right hand's top
   line is the piano. Phase 5 has to extract the melody explicitly; the Phase 7 arranger then places it.
3. **Beats.** Truth beats raise notation on real songs from 0.32 to 0.44 and downbeat F from 0.49 to 0.98; beat F is
   0.70 on the Lieder and 0.84 on pop. Given our beats, bars are close to their ceiling: true downbeats on top of
   them add only 0.02 (real) to 0.06 (pop), so most downbeat errors come from wrong beats, not wrong bar phase.
   Beat-tracker errors on soft, rubato passages are what remains.
4. **Quantizer on real performances.** With both truths, real-song notation is still only 0.39, and onset F1 drops
   from 0.75 to 0.66 against tracked beats. Sung onsets are loose, and the truth beats are interpolated linearly
   inside each annotated bar, so notes are snapped to a grid that is a little off. Fitting the quantizer constants
   on real songs (5.5) is worth doing after the melody path exists.

## Phase 3 results (`eval/baseline.json` is the pipeline before it)

Downbeat F: real 0.284 → 0.486, pop 0.295 → 0.621, rendered piano 0.562 → 0.690, rendered band (Synthetic_Pop)
0.000 → 0.889 (every bar line used to be a beat early). No other metric moved on any song. 20 of 24 Winterreise songs
get a right meter (17 with always-4/4) and no duple song comes out triple. An HMM over beat_this's downbeat
activation reached 0.699 on real songs but was dropped in favour of the simpler voting; the DBN in madmom is the
other route if downbeats become the bottleneck.

## Sung pop songs (2026-12-10)

25 POP909 songs (`eval.fetch_pop909`): original recordings against human piano arrangements aligned by chroma DTW
(quality 0.71-0.87; a wrong song scores 0.44-0.52). Only beat, downbeat, melody and chords are scored. Each version
was scored with `eval.report --songs sung/`; the counts are songs better/worse by more than 0.01.

| | melody F1 | beat F | downbeat F | chords | playable |
|---|---|---|---|---|---|
| plain pipeline | 0.185 | 0.740 | 0.484 | 0.466 | 0.369 |
| `--separate htdemucs --arrange` | 0.228 (16/5) | 0.736 (4/4) | 0.483 (4/3) | 0.456 (9/14) | 0.985 (25/0) |
| same, melody pitch from torchcrepe (Phase 5) | 0.254 (12/0) | 0.736 (0/0) | 0.484 (0/0) | 0.456 (1/1) | 0.999 (11/1) |

- Melody is the weakest score on the songs users care about. Taking it from the vocals stem helps (+0.04), but
  0.23 is still far from usable: Phase 5's vocal pitch tracking is the next lever, as on the Lieder.
- The arrangement makes nearly every bar playable (0.37 → 0.99) at almost no cost in chords.
- Arranging leaves beats and bars as they were (downbeat F 0.483 vs 0.484). An earlier run showed 0.352: the metric
  lined bars up by the first note, which `write_tempo_map` clamps to 0 s when beat 0 is before 0 s.
- Demucs now separates without its random time shift (`shifts=0`), so the separated variants score the same on
  every run; before, they moved by up to a few hundredths per song between runs.

## Phase 5: melody from the vocals stem (2026-12-15)

All with `--separate htdemucs --arrange`, against the same pipeline taking the melody from basic-pitch's vocals notes
(`eval.report --songs sung/ real/`, 49 songs; counts are songs better/worse by more than 0.01).

| melody source | sung melody F1 | Lieder melody F1 | cost per 200 s song (CPU) |
|---|---|---|---|
| basic-pitch's vocals notes (before) | 0.228 | 0.133 | - |
| pyin pitch track, cut into notes | 0.191 (4/18) | 0.137 (10/7) | 21 s |
| torchcrepe `tiny` pitch track, cut into notes (6 sung songs) | 0.231 vs 0.269 | - | 16 s |
| basic-pitch's vocals notes, pitch from torchcrepe (kept) | **0.254 (12/0)** | **0.177 (22/0)** | 16 s |

- Cutting a pitch track into notes ourselves loses: the pitches are mostly right, but note starts scatter by 110-160
  ms (median within 20 ms), and the score counts a note only within 50 ms. Tuning the cut (48 settings) and snapping
  starts to onsets in the audio did not help. basic-pitch has a model output for note starts, so it keeps the timing.
- The tracker also drops vocals-stem notes where it hears no voice (accompaniment that leaked into the stem).
- Chords, beats and downbeats are unchanged; Lieder chords rise 0.382 to 0.395 and every bar is playable. Notation on
  the Lieder is unchanged on average (2 songs better, 4 worse).
- A song's time on CPU (pop909-001, 200 s): Demucs 64 s (60%), pyin 21 s (torchcrepe `tiny` now: 16 s), basic-pitch on 3 stems 12 s, render 5 s,
  beats 4 s. Separation is what a GPU has to speed up.
- Melody is still the weakest score (0.25 sung). Next levers: the separation model (4.3) and fitting the quantizer
  to sung melodies (5.5).

## Phase 4.3: a better vocals separation model (2026-12-16)

The same pipeline (`--separate htdemucs --arrange`, `eval.report --songs sung/ real/`, 49 songs) with the Demucs
vocals stem replaced by MelBand RoFormer's (Kim's vocals checkpoint, SDR 12.6 against htdemucs's 9.9 on MUSDB18),
run through `audio-separator` 0.49.1. Counts are songs better/worse by more than 0.01.

| vocals stem | melody F1, all | sung | Lieder | cost per song (CPU) |
|---|---|---|---|---|
| htdemucs (now) | 0.216 | 0.254 | 0.177 | about 64 s for all stems |
| MelBand RoFormer | **0.238 (27/4)** | **0.268 (14/1)** | **0.206 (13/3)** | 355-560 s more, vocals only |

- Beats, downbeats, chords and notation move by under 0.005 on average. Onset F1 on the Lieder rises 0.122 to 0.127.
  Playable bars dip 0.9995 to 0.9987 (one Lieder song).
- The Lieder gain the most: Demucs leaves piano in their vocals stem, which the melody then follows.
- The cost is the catch: RoFormer takes 6 to 9 times as long as all of Demucs on CPU, so on a CPU-only worker it would
  dominate a song's time.
- `audio-separator` resolves only with TensorFlow kept out (`override-dependencies` in `pyproject.toml`), since onnx
  needs ml-dtypes 0.5 or newer and TensorFlow 2.14 pins 0.2. Nothing imports TensorFlow: basic-pitch runs its ONNX
  model. basic-pitch is pinned at 0.4.0, or the resolver drops it to 0.3.0.
- Wired in as `--separate htdemucs_roformer`, with Demucs kept as the default for its speed. Through the real pipeline
  on pop909-001 it gives bit-identical vocals and the same melody, beat and playable scores as this table's run; chord
  accuracy differs by 0.004 (0.413 vs 0.409), cause not found. Plain Demucs repeats exactly.
- The checkpoint is tagged MIT on Hugging Face, but its model card and code repo state no licence; confirm with the
  author before commercial use.

## Leaked notes in the accompaniment stems (2026-12-16)

`band/Synthetic_Shuffle` failed its onset F1 floor with both Demucs models (0.494 and 0.492 against 0.50): the stem
holding the accompaniment ("other" for htdemucs, "guitar" for htdemucs_6s) picked up quiet copies of the other
instruments, and basic-pitch transcribed them (640 notes in "other" against 480 true in the whole song).

- On all 5 rendered songs, those wrong notes are quieter than the right ones: median amplitude 0.37-0.45 against
  0.55-0.67. The bass stem's wrong notes are as loud as its right ones.
- Dropping accompaniment-stem notes below 0.40 from the transcription of every note heard (`separate.heard_notes`)
  raised onset F1 on all 10 song and model pairs: Shuffle 0.494 to 0.542 and 0.492 to 0.519, the Bach prelude 0.748
  to 0.800. Beat F and notation unchanged. Cuts from 0.35 to 0.42 all improved every pair; 0.40 sits mid-range.
- Dropping them from the arranger's stems as well cost chord accuracy on 31 of the 49 real and sung songs (0.426 to
  0.410): the quiet notes also carry harmony. So the arranger keeps them.
- As shipped, on the 49 songs with `--arrange`: chords, melody and beats unchanged; notation 0.449 to 0.445, 4 Lieder
  worse by 0.015-0.03, because beat alignment reads the filtered notes (3 of the 4 track beats better).

## Caveats

- Sung pop is Chinese pop from one dataset, and its answer keys are arrangements, so onset F1 and notation are not
  scored there. Add the user's own songs before trusting the aggregate for other styles.
- Chord accuracy compares chords derived from notes beat by beat on both sides (there are no annotations except for
  the Lieder), so it is noisy until Phase 6 outputs chords: on the band song it drops with truth notes (0.82 → 0.64).
- Slakh audio is 16 kHz.
