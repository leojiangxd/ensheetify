# Evaluation findings

Oracle ablation (`uv run python -m eval.ablate`, 2026-12-08) on 28 songs: 24 real voice-and-piano recordings
(Schubert Winterreise Dataset, `real`), 2 rendered scores and their rubato variants (`piano`, `band`). The pipeline
is the one in `eval/baseline.json`. Each row swaps a stage's output for the truth's.

**Real recordings** (where users are):

| | onset F1 | melody F1 | beat F | chords | notation |
|---|---|---|---|---|---|
| tracked beats, transcribed notes (baseline) | 0.420 | 0.132 | 0.697 | 0.435 | 0.316 |
| truth beats, transcribed notes | 0.378 | 0.114 | 0.991 | 0.481 | 0.437 |
| tracked beats, truth notes | 0.749 | 0.227 | 0.693 | 0.602 | 0.267 |
| truth beats, truth notes | 0.655 | 0.201 | 0.991 | 0.633 | 0.388 |

Rendered piano: onset F1 0.81 → 0.95 with truth notes, notation 0.95 → 1.00 with truth beats. Rendered band:
onset and melody F1 0.51/0.58 → 1.00 with truth notes.

## Ranked error sources

1. **Transcription (notes).** The biggest lever: truth notes raise onset F1 on real songs from 0.42 to 0.75 and
   chord accuracy from 0.44 to 0.60. basic-pitch on the full mix misses or invents about half the notes of a voice
   and piano recording. Phases 4 (separation) and 5 (melody) come first.
2. **Melody is not found at all.** Melody F1 stays at 0.20-0.23 even with truth notes and beats. The voice is sung
   mostly below middle C, so the middle-C hand split puts it in the left hand, and the right hand's top line is
   the piano. Nothing in the pipeline knows which line is the melody. Phase 5 has to extract it explicitly; the
   Phase 7 arranger then places it in the right hand.
3. **Beats and meter (notation).** Truth beats raise notation on real songs from 0.32 to 0.44; beat F is 0.70.
   Many Winterreise songs are in 6/8, 3/8 or 2/4 and the sheet is always 4/4. Phase 3.1 (downbeats, meter) is
   the cheap fix; beat-tracker errors on soft, rubato passages remain.
4. **Quantizer on real performances.** With both truths, real-song notation is still only 0.39 and onset F1 drops
   from 0.75 to 0.66 against tracked beats. Sung onsets are loose, and the truth beats are interpolated linearly
   inside each annotated bar, so notes are snapped to a grid that is a little off. Fitting the quantizer
   constants on real songs (5.5) is worth doing after the melody path exists.

## Caveats

- The real set is one style (19th-century Lieder, one performance). Pop/rock with drums is covered only by the one
  synthetic band song. Add the user's own songs before trusting the aggregate for pop.
- Chord accuracy on the band song drops with truth notes (0.82 → 0.64): both sides derive chords from notes beat by
  beat, so this metric is noisy until Phase 6 outputs chords.
