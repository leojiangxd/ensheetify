# Ensheetify implementation plan

Working spec for implementing Ensheetify's next stages. Work through it one task at a time. Each task lists its goal, the files involved, steps, acceptance criteria and how to verify.

Product goal: **any audio** (pop, rock, vocal + guitar, orchestral, solo piano) → a **two-hand piano arrangement** at level 1–5, as MIDI, MusicXML and PDF. Input is not limited to piano.

---

## 0. Rules for every task

1. **One phase per commit, one batch of phases per branch/PR.** Don't mix phases inside a commit.
2. **Run tests before and after:** `uv run pytest`. `tests/test_accuracy.py` skips without MuseScore + fluidsynth (Windows: fluidsynth from its GitHub releases on PATH, `winget install Musescore.Musescore`). Report skips explicitly; never call a skipped run passing.
3. **Measure every pipeline change** with `uv run python -m eval.report --jobs 3 --compare eval/baseline.json` (~6 min for 28 songs on a 16-core CPU; with `--separate`, about an hour for the ~49 Lieder and sung songs, since Demucs runs on the CPU here). While tuning, score a few songs with `--songs` and add `--cache` when only arranging or rendering changed; run the full set once, without `--cache`, for the PR's before/after numbers.
4. **Never lower the floors** in `tests/test_accuracy.py` (`MIN_ONSET_F1`, `MIN_BEAT_F`, `MIN_NOTATION`) to get green. Raise them when a change improves the scores.
5. **Never commit copyrighted audio or scores.** Use `tests/data/truth/*/private/`, which is already git-ignored. Commit only derived numbers (JSON).
6. **Follow the existing code style:**
   - Tunable constants are UPPER_CASE at module top, with a comment explaining why the value was chosen, citing measured evidence where possible (see the constants at the top of `analyze.py` and `render.py`).
   - Docstrings explain *why*, including the failure case that motivated the code.
   - Heavy libraries (torch, verovio, basic_pitch, mido) are imported **inside functions**.
   - Models are loaded once per process with `@functools.cache` (see `_beat_tracker` in `analyze.py`).
   - Known shortcuts are marked `# shortcut: …, upgrade …`.
7. **Hard musical constraints** (never violate):
   - The arranger never drops or re-pitches a melody note, with two exceptions: the level's global transposition (levels 1-2), and merging melody notes that collide on the level grid (a sixteenth run at level 1's quarter grid). Merges are counted and reported. Melody F1 is measured octave-agnostic and after undoing the transposition.
   - Each level's grid limits: `GRID_FOR_LEVEL = {1: 4, 2: 8, 3: 8, 4: 16, 5: 16}`, and tuplets only at level 5 (`TUPLET_LEVELS = {5}`, `api/worker.py:14-15`).
   - No unplayable bar reaches the user (from Phase 7 on).
8. "Quantization" in this doc means **rhythm quantization** (snapping onsets to the beat grid), not model weight quantization. Say "FP16/INT8" explicitly for the latter.

---

## 1. Current state (as of this plan, branch `main`)

> **Status 2026-12-15 (integration branch `source-separation`; Phase 5 work on `phase-5-melody`):** Phases 1-3 are done. Phase 4 has started: Demucs separation is in `ensheet/separate.py` behind `--separate`. Phase 5 has started: 5.1-5.2 are done (torchcrepe corrects the pitch of basic-pitch's vocals notes, which become the arranger's melody). Phase 7 has started: one rule-based level is in `ensheet/arrange.py` behind `--arrange`, and `playable_pct` exists. `eval/align.py` aligns arrangements to recordings, and 25 sung POP909 songs are in the truth set. The table below describes `main` when this plan was written.

### Roadmap mapping

The README's original 5-step roadmap is the backbone; each phase below sits under one step. Phase numbers stay as they are, since commits and docs cite them.

| Original step | Phases | Status |
|---|---|---|
| 1 MVP | (before this plan) | done |
| 2 Real arrangements | 4 separation, 5 melody, 6 chords and bass, 7 arranger + playability + browser player (7.8) | in progress |
| 3 Measure it | 1 harness, 2 ablations | done early, so every step-2 change is measured |
| 4 Learned arranger | 10 | planned |
| 5 Scale and speed | 3 quick wins (stage cache, worker), 8 GPU pipeline, 9 scale | started |

Next, in order: 5.4-5.5 (melody is still the weakest score, see `docs/eval-findings.md`), 6, 7. Then Phase 10 before Phases 8-9.

Function names, not line numbers: line numbers go stale with every edit.

### Pipeline: `ensheet/pipeline.py`

`run()` does: `decode` → `transcribe` → `merge_retriggers` → `estimate_beats` → `fill_long_beat_gaps` → `extend_beats_back` → `align_beats` → `quantize` → `apply_key` → `export`. The functions now live in one module per stage (`ingest.py`, `analyze.py`, `render.py`, see Open decision 4); `pipeline.py` keeps only `run`.

| Function | Module | Notes |
|---|---|---|
| `decode` | ingest | ffmpeg → mono 22.05 kHz WAV in the run's temporary folder, 10-minute limit |
| `estimate_beats` | analyze | beat_this (`final0`, `dbn=False`). **Downbeats discarded** |
| `drop_double_beats` | analyze | Heuristic removal of extra beats |
| `transcribe` | analyze | basic-pitch on the **full mix**, CPU/ONNX |
| `merge_retriggers` | analyze | Folds decaying re-detections |
| `align_beats` | render | Constant beat offset search |
| `quantize` | render | Per-beat division via Viterbi (`_fit_divisions`, `_onset_cost`). **Hardcoded 4/4.** Hand split at MIDI 60 (`RIGHT_HAND_LOWEST_PITCH`). One voice per hand: chords are cut off at the next onset |
| `apply_key` | render | Krumhansl-Schmuckler key detection plus respelling |
| `export` / `write_tempo_map` | render | MusicXML, MIDI with a per-beat tempo map, PDF via Verovio → svglib |
| `retitle` | render | Renaming a song: new title in the MusicXML, PDF engraved again from it |

Hand-tuned quantizer constants: `TIMING_NOISE_BEATS=0.04`, `STRAY_NOTE_SHARE=0.25`, `DIVISION_CHANGE_COST=5.0`, the tuplet costs in `BEAT_DIVISIONS`, and `MAX_BEAT_OFFSET=0.12`.

### API: `api/`

- `app.py`: FastAPI routes under `/api` (auth, `POST/GET/PATCH/DELETE /jobs`, `/jobs/{id}/retry`, `/jobs/{id}/files/{kind}`).
- `worker.py`: **one daemon thread inside the API process**, an in-memory `queue.Queue`, and `process()` calling `pipeline.run(...)`.
- `db.py`: SQLite at `data/app.db`, files under `data/jobs/<id>/`.
- `tests/test_api.py` monkeypatches `worker.enqueue` and `pipeline.run` and calls `worker.process(job_id)` directly. **Keep that interface working** or update the tests in the same PR.

### Tests

- `tests/test_accuracy.py` renders truth scores (MuseScore → MIDI → fluidsynth → WAV), runs the pipeline and checks onset F1, beat F-measure and notation accuracy.
- Truth set: 1 piano score (Bach BWV 846) and 1 synthetic band score.
- **Known weakness:** the rendered audio has perfect timing (no rubato), so the scores overestimate real-world accuracy.

### Target layout (from the original README)

Stages become separate workers so CPU and GPU work scale apart (Phases 8-9). Today they are functions in `ensheet/`.

```text
ensheetify/
├── web/            # Frontend: upload, level picker, score viewer, player
├── api/            # FastAPI service: jobs, auth, progress stream
├── workers/
│   ├── ingest/     # Download, decode, normalize, hash
│   ├── separate/   # Source separation (today ensheet/separate.py)
│   ├── analyze/    # Beats, key, chords, melody, transcription
│   ├── arrange/    # Runs the arrangement engine
│   └── render/     # Quantize, MusicXML, MIDI, PDF, MP3
├── arranger/       # Engine: planner, generator, playability, repair, difficulty (Phase 7; today ensheet/arrange.py)
├── eval/           # Golden set tooling, sandbox harness, metrics, Harbor env (Phase 10)
└── infra/          # Docker and Kubernetes manifests (Phase 9)
```

### Gap vs. README target

There is no source separation, no melody, chord or bass extraction, no levels beyond the grid choice, no arranger, no playability check, no Postgres, Redis or object store, and no GPU split.

---

## Phase 1: Evaluation harness

**Goal:** a reproducible report card with four metrics over real, varied songs.

### Tasks

- [x] **1.1 Truth set layout.** Add `tests/data/truth/real/private/<song>/` holding `audio.*`, `score.(musicxml|mxl|mscz)` and `meta.json` (source, style, has_vocals, license note). Aim for 20–50 songs across styles, at least 2 instrumentals, and include the 2 existing truths.
  - Openly licensed sources: the **Schubert Winterreise Dataset** (Zenodo 10839767, CC BY 3.0) has 24 voice + piano songs with real recordings and time-aligned note, measure and chord annotations, so no DTW is needed and it covers 2/4, 3/4, 4/4, 6/8, 3/8 and 12/8. ASAP (piano, CC BY-NC-SA, audio via MAESTRO) and Musopen public-domain recordings paired with PDMX scores are next for solo piano.
  - **Added (2026-12-08):** `eval.fetch_slakh` (20 BabySlakh pop/rock band songs synthesized from MIDI, CC BY 4.0, group `pop`) and `eval.fetch_smd` (12 real Saarland piano recordings with Disklavier MIDI, CC BY-NC-SA 3.0, group `real-piano`, no beats). Both come with MIDI already in time with the audio, so 1.2/1.3 stay unneeded. 60 songs total.
  - **Gap:** sung pop is still missing (no openly licensed set with audio plus aligned notes found; Bach10/URMP need a form and their licenses are unclear). Pop songs with vocals have to come from the user's own audio and arrangements.
- [ ] **1.2 Answer-key vetting.** *Deferred: the Winterreise songs come with peer-reviewed aligned annotations; build this with 1.3 when the first song with only a score is added.* Script that renders the score and mixes it with the original audio (left/right channels) for listening checks. Record pass/fail in `meta.json`. Prefer published or highly rated arrangements; where several exist, keep spots where they agree.
- [ ] **1.3 Alignment.** *Deferred, same reason. A chroma-DTW prototype (librosa) on the 24 Winterreise songs landed bar lines ~80 ms late on median, ~55 ms off after removing that bias, with a 90th percentile ~200 ms: too coarse for 50 ms onset metrics, so use `synctoolbox` (onset-aware features) when this is built.* New `eval/align.py`:
  - render the score (reuse `_truth_midi` + `_render` logic from `tests/test_accuracy.py`)
  - compute chroma features for both (`librosa.feature.chroma_cqt`)
  - DTW (`librosa.sequence.dtw`; consider `synctoolbox` for accuracy)
  - output a monotonic map from score position (quarters) to audio seconds, cached as `alignment.json` next to the song
- [x] **1.4 Metrics.** New `eval/metrics.py` (until Phase 6, our chords for `chord_acc` are derived from our notes per beat, the same way as truth chords for songs without chord annotations):
  - `beat_f`: reuse `_beat_f_measure`, with truth beats mapped through the alignment
  - `melody_f1`: `mir_eval.transcription` (onset + pitch) on the melody voice (truth: top voice of the RH staff, or a staff/part tagged in `meta.json`; ours: top voice of the RH)
  - `chord_acc`: `mir_eval.chord` against truth chords (from score harmony symbols if present, otherwise music21 chordify + root analysis; flag low-confidence songs)
  - `playable_pct`: stub returning `None` until Phase 7
  - `notation`: reuse `_notation_accuracy`
  - Do **not** score note-for-note equality against the human arrangement.
- [x] **1.5 Rubato augmentation.** (Rendered on demand with the other score truths by `eval.truth.load_rendered`, so it needs MuseScore and fluidsynth like them.) For score-rendered truths, add a variant with a smooth random tempo curve (±10–15%) and onset jitter (σ ≈ 20 ms) applied to the truth MIDI before rendering. Keep both variants.
- [x] **1.6 Report CLI.** `uv run python -m eval.report [--songs …] [--out tests/out/report.json]` prints a per-song and aggregate table. `--compare eval/baseline.json` prints deltas.
- [x] **1.7 Baseline.** Commit `eval/baseline.json` (numbers only) from the current pipeline. Aggregate over 28 songs: onset F1 0.454, melody F1 0.208, beat F 0.722, chords 0.474, notation 0.410 (real songs: 0.420 / 0.132 / 0.697 / 0.435 / 0.316).

**Acceptance:** one command produces the four metrics (playable is `None` for now) for every song in the truth set, and the baseline is committed.

**Out of scope:** blind human listening tests (planned later, for big decisions only).

---

## Phase 2: Oracle ablations

**Goal:** rank the error sources before spending model effort.

### Tasks

- [x] **2.1 Stage overrides.** Split `pipeline.run` into `analyze(wav, notes=None, beats=None) -> Analysis` and `render(analysis, ...)`. This is also 3.2's split; do it once, here.
- [x] **2.2 Oracle inputs.**
  - truth beats and downbeats from the truth MIDI (`pretty_midi.get_beats` / `get_downbeats`), mapped through the alignment for real audio
  - truth notes from the truth MIDI, mapped the same way
- [x] **2.3 Ablation matrix.** {estimated, oracle} beats × {estimated, oracle} notes, plus oracle downbeats only. Add `eval/ablate.py` that writes a table to `tests/out/ablation.json`.
- [x] **2.4 Write up the result** in `docs/eval-findings.md`: the ranked error sources and what Phases 3–6 should prioritize.

**Acceptance:** an ablation table exists for the full truth set, with a written ranking.

---

## Phase 3: Quick wins (no new models)

### 3.1 Use downbeats and meter

- [x] Make `estimate_beats` return `(beats, downbeats)`. Keep `drop_double_beats` and `extend_beats_back` consistent with downbeats: a dropped beat must not leave a dangling downbeat.
- [x] Infer beats per bar as the mode of beat counts between consecutive downbeats, limited to {2, 3, 4} at first (6/8 later). Fall back to 4 if the downbeats are sparse or inconsistent.
- [x] Infer the pickup: if the first note precedes the first downbeat, write the bar as an anacrusis instead of padding a full bar.
- [x] In `quantize`, use `meter.TimeSignature(f"{n}/4")` and place bar 1 at the first downbeat. Keep `write_tempo_map` in sync: MIDI time 0 must still equal audio time 0.
- [x] Unit tests in `tests/test_quantize.py`: synthetic 3/4 beats and downbeats → the score has a 3/4 time signature and notes in the correct bar positions; a pickup case; a sparse-downbeat fallback.
- [x] ~~Optional A/B: beat_this with `dbn=True`~~ Replaced without madmom: `track_bars` runs a numpy Viterbi over (meter, bar position) on beat_this's per-beat downbeat activation and repairs beats the tracker added or missed (slips gated by beat gaps). Real downbeat F 0.486 → 0.699, pop 0.741, other metrics within 0.006.

### 3.2 Stage cache (level-independent analysis)

- [x] (Done in 2.1.) `Analysis` gains downbeats in 3.1.
- [x] Persist `Analysis` as JSON under `DATA_DIR/cache/<sha256(decoded audio)>/<analysis-version>.json`. The key includes model identifiers and versions (basic-pitch version, beat_this checkpoint name).
- [x] The worker checks the cache before analyzing. A new job for the same audio at a different level skips analysis.
- [x] Test: two jobs, same audio, different levels → `transcribe` is called once (monkeypatch a counter).

### 3.3 Out-of-process worker

- [x] Add `python -m api.worker`, a loop that atomically claims queued jobs from the DB (SQLite ≥ 3.35: `UPDATE jobs SET status='arranging', worker_id=?, heartbeat_at=? WHERE id = (SELECT id FROM jobs WHERE status='queued' ORDER BY created_at LIMIT 1) RETURNING id`).
- [x] Add a heartbeat column. (No `worker_id` column: nothing reads it yet.) Stale `arranging` jobs (no heartbeat for N minutes) go back to `queued`. This replaces `requeue_unfinished` at startup.
- [x] Make the API's lifespan stop starting the thread. (No inline flag: a second terminal is simpler than two modes.)
- [x] Keep `worker.process(job_id)` callable so `tests/test_api.py` keeps working. (`enqueue` removed: workers poll the DB.)
- [x] Update README quick start (a third terminal: `uv run python -m api.worker`).

**Status (2026-12-08):** done. The report now has downbeat F (real 0.284 → 0.699 over Phase 3). 6 of 8 triple-meter Winterreise songs come out in 3/4, no duple song comes out triple. Truth downbeats on top of our beats add only 0.02-0.07, so the remaining bar errors come from beat tracking. Level-change cache verified end to end (API + worker: 9 s → 2 s, one cache entry).

**Acceptance:** 3/4 songs render in 3/4; a level change for cached audio skips analysis; the API stays responsive while a job runs; all tests pass.

---

## Phase 4: Source separation

**Goal:** stems for vocals, bass, drums and other, feeding later stages.

### Tasks

- [x] **4.1 Add a `separate(wav) -> dict[str, Path]` stage.** *Done as `separate(audio, model) -> list[Path]`, drums left out. Stem audio is not cached; the notes transcribed from each stem are, in the analysis cache, keyed by the Demucs version and model.* Cache stems by (audio hash, separator model and version). Pick the device the way `separate._torch_device` does (CUDA, then MPS, then CPU); beat_this (`_beat_tracker` in `analyze.py`) uses only CUDA or CPU.
- [ ] **4.2 Candidates:** *htdemucs and htdemucs_6s are wired in, but from the PyPI `demucs>=4.0.1` (the archived repo's release), not the fork. MelBand RoFormer's vocals are wired in as `htdemucs_roformer` (Demucs for the other stems); BS-RoFormer and RoFormer's other stems not tried.*
  - htdemucs via the **maintained fork** `adefossez/demucs`. The `facebookresearch/demucs` repo has been archived since January 2025.
  - Mel-Band RoFormer and BS-RoFormer checkpoints via `python-audio-separator`. These are reported better on vocals and "other", and weaker on bass.
  - Check each checkpoint's license before adopting it.
- [x] **4.3 Selection.** *Done for vocals: MelBand RoFormer raises melody F1 0.216 to 0.238 on 49 songs (27 better, 4 worse) but costs 6 to 9 times Demucs's CPU time, so it is an option (`--separate htdemucs_roformer`) and Demucs stays the default until the GPU worker (Phase 8). Numbers in `docs/eval-findings.md`.* Run both on the truth set, compare the melody F1 delta (after Phase 5's basic melody path, or with basic-pitch on the vocal stem as a proxy), and listen for leakage. Pick per stem if needed; for example, the bass stem could come from a different model.
- [ ] **4.4 Beat input A/B.** beat_this on the full mix vs. drums + bass. Keep the full mix unless the report card improves.

**Acceptance:** stems are produced and cached, the chosen model is justified with numbers in the PR, and melody F1 improves over full-mix transcription.

---

## Phase 5: Melody extraction and quantization

**Goal:** a clean, singable melody line on the grid. This is likely the biggest accuracy lever for non-piano input.

### Tasks

- [x] **5.1 Pitch tracking** on the vocal stem. Candidates: RMVPE, CREPE/torchcrepe; `librosa.pyin` as the zero-dependency baseline. The output is an f0 contour plus voicing confidence.
  - *Done: `track_vocal_pitch`, torchcrepe `tiny` (16 s for a 200 s stem on CPU; `full` took 298 s). pyin was worse than basic-pitch as the melody (sung 0.19 vs 0.23) and costs 21 s per song. RMVPE has no pip package; try it only if the melody needs more.*
- [x] **5.2 Note segmentation.** *Replaced:* cutting the pitch track into notes (gaps, held pitch changes, vibrato median, slide absorption) scattered note starts by 110-160 ms and lost to basic-pitch with either tracker (6 sung songs: 0.23 vs 0.27). Instead `correct_sung_pitches` keeps basic-pitch's vocals notes for timing, takes each note's pitch from the tracker and drops notes the tracker hears no voice in. Result: sung 0.228 to 0.254, Lieder 0.133 to 0.177, 34 songs better and none worse (`docs/eval-findings.md`).
- [ ] **5.3 Instrumental fallback.** If vocal energy is below a threshold, take the most salient monophonic line from the "other" stem (e.g. highest-energy contour from basic-pitch or a pitch tracker on that stem).
- [ ] **5.4 Quantize the melody** with the existing `_fit_divisions` / `snap` logic, keeping the level grid limits.
- [ ] **5.5 Learn the quantizer constants.** Fit `TIMING_NOISE_BEATS`, `STRAY_NOTE_SHARE`, `DIVISION_CHANGE_COST` and the tuplet costs by grid search, or maximum likelihood, against the truth set (melody F1 + notation). Possibly use separate values for vocals and instruments. Update the comments with the fitted evidence.
- [ ] **5.6 (Only if 5.5 plateaus) learned emissions.**
  - a small model (BiGRU or small transformer) over per-beat onset features outputs a probability for each allowed division
  - use `-log p` in place of `_onset_cost` inside the existing Viterbi
  - the masking from `_allowed_divisions` stays, so level limits still hold
  - train on ASAP (piano, real performances aligned to scores) plus the truth set; **check ASAP and MAESTRO's non-commercial license** before shipping a model trained on them
- [ ] **5.7 Reference models to benchmark, not adopt blindly:** Wachter et al. 2025 (T5 quantizer with beat input), PM2S (also predicts hand parts, key and time signature), Beyer & Dai 2024 (performance MIDI → MusicXML). All are piano-trained, so they're useful as baselines for the solo-piano path and as the note-value and voice step after arranging.

**Acceptance:** melody F1 and notation clearly above the Phase 1 baseline on vocal songs, with no regression on piano songs.

---

## Phase 6: Chords and bass

### Tasks

- [ ] **6.1 Chord recognition** on the "other" stem (optionally plus bass). Candidates are **not yet researched**: evaluate options such as madmom's chord recognizer (CPJKU fork), transformer chord models (e.g. BTC), and NNLS-Chroma/Chordino. Output: `[(start_s, end_s, label)]`.
- [ ] **6.2 Smoothing.** HMM or minimum-duration filter. Snap chord boundaries to beats, with a prior toward downbeats.
- [ ] **6.3 Bass line.** Monophonic lowest line from the bass stem (basic-pitch on the stem, keep the lowest active note, or a pitch tracker). Quantize it like the melody.
- [ ] **6.4 Cross-check.** Bass root agreement raises chord confidence. Log disagreements for review.

**Acceptance:** chord accuracy is reported and above a simple chroma-template baseline, and the bass line is quantized to the grid.

---

## Phase 7: Rule-based arranger + playability

**Goal:** replace the middle-C split with a real two-hand arrangement for levels 1–5.

### Suggested layout

New package `arranger/` with `plan.py`, `generate.py`, `playability.py`, `repair.py`, `difficulty.py` (the target layout's engine). It grows out of `ensheet/arrange.py`, the first rule-based level. Wire it into `render.render`.

### Level spec (from README)

| Level | RH | LH | Grid | Max notes/hand | Key |
|---|---|---|---|---|---|
| 1 | Melody, single notes | Chord roots, whole/half notes | Quarter | 1 | Transpose to C, G or F |
| 2 | Melody + occasional 3rd | Root + fifth | Eighth | 2 | ≤ 1 sharp/flat |
| 3 | Melody + 3rds/6ths | Block or broken triads | Eighth, syncopation | 3 | Original |
| 4 | Melody, octaves on peaks | Alberti, arpeggios, octave bass | Sixteenth | 4 | Original |
| 5 | Full voicings + fills | Stride, wide arpeggios | Sixteenth + tuplets | 5 | Original |

### Tasks

- [ ] **7.1 Plan:** level → limits (span, notes/hand, grid, LH pattern, transposition).
- [ ] **7.2 Generate:**
  - RH top voice is the melody (hard constraint)
  - fills are chord tones or stepwise passing tones
  - LH voicings from chords + bass, chosen by minimal voice-leading movement
- [ ] **7.3 Playability checks**, per hand per bar:
  - span ≤ a 9th (an octave at levels 1–3)
  - simultaneous notes ≤ the level limit
  - notes/second ≤ a per-level cap at the song tempo
  - jumps between consecutive chords reachable in the time available
  - fingering cost from a dynamic-programming fingering model
- [ ] **7.4 Repair, in this order:** drop inner voices → fold by an octave → simplify rhythm, then recheck. Cap the iterations.
- [ ] **7.5 Difficulty estimate** on a 1.0–5.0 scale (density, range, polyphony, leaps, fingering cost). If it is off by more than 0.5, re-plan with tighter or looser limits. Cap the iterations and fall back to the closest result.
- [ ] **7.6 Multiple voices per hand** in `quantize`/export. This removes the "chord cut at next onset" shortcut.
- [x] **7.7 Implement `playable_pct`** in `eval/metrics.py`. Done for hand chords (at most 5 notes within a 10th per bar); speed, jumps and fingering arrive with 7.3.
- [ ] **7.8 Browser player:** the in-browser player with a synced, scrolling score (OpenSheetMusicDisplay + Tone.js, per the README tech stack) in `web/src/pages/Song`. It plays the arranged MIDI and highlights the current bar. Part of original roadmap step 2.

**Acceptance:** `playable_pct == 100%` at every level on the truth set; level error ≤ 0.5; melody F1 after arranging equals melody F1 before arranging (the melody is untouched).

---

## Phase 8: GPU worker pipeline

Original roadmap order: Phase 10 (step 4) comes before Phases 8-9 (step 5).

The dev machine has an AMD GPU (no CUDA), so 8.3-8.4 must be measured on a CUDA box.

### Tasks

- [ ] **8.1 Profile.** Log wall time for each stage per job (decode, separate, transcribe, beats, melody, chords, arrange, music21, Verovio/PDF). Commit a profiling script and the findings.
- [ ] **8.2 Split queues:**
  - `cpu` queue: download, decode, quantize, arrange, render (the target layout's ingest, arrange and render workers)
  - `gpu` queue: separate, pitch track, transcribe, beats (its separate and analyze workers)
  - jobs move between them through the stage cache
- [ ] **8.3 GPU worker:**
  - one long-lived process per GPU with models loaded once (`functools.cache`)
  - no downloads or PDF rendering in GPU workers
  - consider CUDA MPS for several processes per GPU
- [ ] **8.4 Inference speedups:**
  - fp16/bf16 autocast for torch models; try `torch.compile`
  - basic-pitch via `onnxruntime-gpu` (CUDA or TensorRT execution provider)
  - verify that metrics don't regress
- [ ] **8.5 Chunking:** split audio on bar boundaries into ~30 s windows, batch windows across jobs, and stream the first chunk as an early preview.
- [ ] **8.6 Framework:**
  - plain queue workers with a dedicated GPU queue
  - defer Triton or Ray Serve until profiling shows low GPU utilization from per-job inference
  - **do not use TorchServe** (officially in limited maintenance, no planned fixes or security patches)

**Acceptance:** per-stage timings logged; GPU workers do only GPU work; typical-song latency is measured against the README targets.

---

## Phase 9: Scale (Postgres → object store → Redis → autoscaling)

### Tasks

- [ ] **9.1 Postgres:**
  - psycopg 3 and Alembic migrations
  - port the `users`, `sessions` and `jobs` schema
  - add `attempts`, `worker_id`, `heartbeat_at`, `progress`, `model_version`
  - add a `results` table keyed by (audio_hash, stage, model_version)
- [ ] **9.2 Queue on Postgres:**
  - claim jobs with `SELECT … FOR UPDATE SKIP LOCKED`, hand-rolled or via Procrastinate/pgqueuer
  - leases and heartbeats for retry
  - partial unique index on (audio_hash, level, model_version) for active jobs, for in-flight dedupe
  - Postgres is sufficient at the README's load (~200 songs/hour)
- [ ] **9.3 Progress:** Server-Sent Events endpoint fed by `LISTEN/NOTIFY`.
- [ ] **9.4 Object storage:**
  - S3-compatible storage for source audio, stems and outputs
  - signed URLs for downloads
  - stems expire after 7 days
  - for local dev, note MinIO's AGPL license and community-edition changes, and consider alternatives
- [ ] **9.5 Redis/Valkey (only when needed):** per-user rate limits and pub/sub fan-out across many API replicas. Redis 8 is AGPLv3/RSAL/SSPL; Valkey is BSD.
- [ ] **9.6 Autoscaling:**
  - Docker images per worker type and Kubernetes manifests in `infra/`
  - KEDA on queue depth (Redis list scaler, or the PostgreSQL scaler)
  - keep at least 1 warm GPU worker to avoid model-load cold starts
- [ ] **9.7 Fairness:** at most 2 active jobs per user, 10-minute audio limit, queue position and estimated wait shown in the UI.

**Open decision:** keep SQLite for local dev behind a DB abstraction, or require Postgres everywhere (e.g. via docker compose).

**Acceptance:** 100 jobs submitted at once complete without failures or duplicate work; queue position is shown to users.

---

## Phase 10: Learned arranger

### Tasks

- [ ] **10.1 Data:** songs paired with human piano arrangements, time-aligned (reuse `eval/align.py`). Keep a held-out split that is never trained on.
- [ ] **10.2 Representation:** REMI-style tokens with BPE via MidiTok, conditioned on a level token plus the melody, chord, beat and bass inputs.
- [ ] **10.3 Model:** transformer with **constrained decoding** that masks tokens violating the level limits. Study Etude (extract → structure by beats → decode; closest to this design), PiCoGen (lead sheet → piano) and Pop2Piano (audio → piano directly). Their quality claims come from the authors' own evaluations.
- [ ] **10.4 Safety net:** output always goes through `arranger/playability.py` and `repair.py`. On failure or non-convergence, fall back to the rule-based arranger.
- [ ] **10.5 RL fine-tuning** in a Harbor environment (`eval/`): a sandboxed harness that runs the pipeline and scores it. The reward is a weighted sum of the Phase 1 metrics (melody F1, chord accuracy, playable %, level error).
- [ ] **10.6 Rollout:**
  - model registry with versioned checkpoints
  - promote a checkpoint only if it passes every gate (≥ current on melody and chords, 100% playable, level error ≤ 0.5)
  - 5% canary, then full rollout; rollback by version

**Acceptance:** blind A/B by pianists prefers the learned arranger (win rate > 50%) and every promotion gate passes.

---

## Open decisions (ask the user before acting)

1. **Lyrics** under melody notes: not planned. It would need ASR plus syllable-to-note alignment.
2. **Training data licenses:** ASAP and MAESTRO are likely non-commercial. Confirm before training shippable models on them.
3. **SQLite for local dev** after the Postgres move (Phase 9).
4. **Module layout:** *decided:* grow `ensheet/` as stage modules named after the README's target stages (`ingest.py`, `separate.py`, `analyze.py`, `arrange.py`, `render.py`, chained by `pipeline.run`), so the move to `workers/` in Phase 8 is a file move. No `workers/` or `arranger/` package until a phase needs it.

---

## References

**Rhythm quantization and performance → score**
- Beyer & Dai, ISMIR 2024: https://arxiv.org/abs/2410.00210v1
- Wachter et al., 2025: https://arxiv.org/abs/2508.19262v1
- Liu et al., PM2S, ISMIR 2022: https://zenodo.org/records/7316682
- Zeng et al., audio → score, IJCAI 2024: https://arxiv.org/html/2405.13527v1

**Song → piano arrangement**
- Pop2Piano: https://arxiv.org/pdf/2211.00895
- PiCoGen: https://arxiv.org/html/2407.20883
- Etude: https://arxiv.org/html/2509.16522v2
- AMT-APC: https://arxiv.org/pdf/2409.14086

**Transcription and beats**
- beat_this paper: https://arxiv.org/html/2407.21658v1 · README: https://raw.githubusercontent.com/CPJKU/beat_this/main/README.md
- Transkun: https://pypi.org/project/transkun
- hFT-Transformer: https://arxiv.org/pdf/2307.04305
- YourMT3+ evaluation: https://arxiv.org/html/2407.04822v3

**Separation**
- Demucs (archived): https://github.com/facebookresearch/demucs · fork: https://github.com/adefossez/demucs
- Mel-Band RoFormer: https://arxiv.org/pdf/2310.01809
- python-audio-separator: https://github.com/nomadkaraoke/python-audio-separator

**Infrastructure**
- TorchServe maintenance notice: https://docs.pytorch.org/serve/README.html
- pgqueuer: https://janbjorge.github.io/pgqueuer/
- Celery vs Postgres queue: https://markaicode.com/vs/celery-vs-postgres/
- Redis AGPLv3: https://redis.io/blog/agplv3/ · Valkey: https://aws.amazon.com/blogs/opensource/why-aws-supports-valkey
- KEDA Redis Lists scaler: https://keda.sh/docs/scalers/redis-lists
