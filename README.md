# Ensheetify

Turn any song into a piano arrangement you can actually play.

Upload an audio file or paste a YouTube link, pick a difficulty level, and Ensheetify produces a two-hand piano arrangement with:

- an in-browser player with a synced, scrolling score
- a downloadable **MIDI** file
- downloadable **PDF** sheet music (plus MusicXML for notation software)

The output is an *arrangement*, not a raw transcription: the melody is preserved, the harmony is re-voiced for piano, and every bar is checked to be playable by two human hands at the level you chose.

> **Status:** [roadmap](#roadmap) step 1 (MVP) and step 3 (measurement) are done; step 2 (real arrangements) is in progress: Demucs separation and a single-level arranger behind `--separate` / `--arrange`. The design sections below describe the target architecture; those marked *planned* are not built yet.

## Quick start

Needs [`uv`](https://docs.astral.sh/uv/) and `ffmpeg` on your PATH.

```sh
uv sync
uv run ensheet songs/song.mp3 -o out/   # songs/ is git-ignored; writes out/song.{mid,musicxml,pdf}
uv run pytest
```

Accuracy test: drop a score into `tests/data/truth/piano/` (solo piano) or `tests/data/truth/band/` (multi-instrument): MusicXML (`.musicxml`, `.mxl`) or MuseScore (`.mscz`), e.g. from musescore.com or IMSLP. `tests/test_accuracy.py` plays it back to MIDI with MuseScore (`brew install --cask musescore`), renders that to audio with `fluidsynth` (`brew install fluid-synth`) using `tests/data/piano.sf2` for piano and pretty-midi's General MIDI SoundFont for band songs, runs the pipeline on the audio and checks onset F1, beat accuracy and whether notes are written at the same place in the bar as in the score. A plain `.mid` truth only gets onset F1. Each category has its own floors. Run `uv run pytest tests/test_accuracy.py -s` to see the scores; the rendered audio and output are kept in `tests/out/`.

Report card: `uv run python -m eval.report --jobs 3 [--compare eval/baseline.json] [--separate htdemucs|htdemucs_6s|htdemucs_roformer] [--arrange] [--cache]` scores every truth song (onset F1, melody F1, beat F, downbeat F, chord accuracy, notation, share of playable bars) and a rubato variant of each rendered score, for the plain pipeline or the version the flags pick; `--compare` also counts the songs that got better and worse. `--cache` reuses each song's analysis (separation, transcription, beats, melody) from `tests/out/cache/`, so runs after an arranging or rendering change take minutes; leave it off after changing analysis code without bumping `ANALYSIS_VERSION`. Four scripts add songs to git-ignored `private/` folders: `uv run python -m eval.fetch_swd` (24 real voice-and-piano recordings, [Schubert Winterreise Dataset](https://zenodo.org/records/10839767), CC BY 3.0), `eval.fetch_slakh` (20 pop/rock band songs rendered from MIDI, [BabySlakh](https://zenodo.org/records/4603870), CC BY 4.0, 880 MB), `eval.fetch_smd` (12 real piano recordings, [Saarland Music Data](https://zenodo.org/records/24585449), CC BY-NC-SA 3.0, 3.2 GB download) and `eval.fetch_pop909` (sung Chinese pop: [POP909](https://github.com/music-x-lab/POP909-Dataset)'s human piano arrangements, MIT, against the original recordings found on YouTube and aligned by chroma DTW; listen to a few `overlay.wav` files, recording left and arrangement right, before trusting a batch). `uv run python -m eval.ablate` swaps in the truth's beats and/or notes to show which stage causes the errors. On Windows: fluidsynth from its [releases](https://github.com/FluidSynth/fluidsynth/releases) on PATH, `winget install Musescore.Musescore`.

To run the web app, start the API, a worker and the frontend (Node 22+) in three terminals:

```sh
uv run uvicorn api.app:app --reload     # http://127.0.0.1:8000, stores everything in data/ (git-ignored)
uv run python -m api.worker             # runs queued songs through the pipeline; start more for more throughput
cd web && npm install && npm run dev    # http://127.0.0.1:5173, proxies /api to the API
```

The API is a lean MVP: FastAPI with SQLite, files on local disk, and separate worker processes that claim queued jobs from the database and run the pipeline below (a job whose worker dies is queued again after 3 minutes). Changing a song's level queues it again; its cached analysis makes that quick. Accounts use cookie sessions. Songs come from uploads or YouTube links (`yt-dlp`), and the level picks the quantize grid (level 1 quarters, 2-3 eighths, 4-5 sixteenths; only level 5 allows triplets and other tuplets).

The MVP transcribes the whole mix with [basic-pitch](https://github.com/spotify/basic-pitch) (CPU), quantizes against the beats found by [beat_this](https://github.com/CPJKU/beat_this) (PyTorch; downloads its model on first run) so rubato doesn't drift the grid, picks each beat's division (plain up to `--grid 4|8|16|32`, or triplets/sextuplets/quintuplets unless `--no-tuplets`), splits hands at middle C, and engraves the PDF with Verovio. The sheet shows one tempo; the MIDI holds the same notes with a tempo change per beat, so it follows the performance. `--separate` adds Demucs stems and `--arrange` a single-level melody-and-chords arranger; the five levels and the full playability check are still planned (roadmap step 2).

---

## Contents

- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Pipeline stages](#pipeline-stages)
- [Arrangement engine](#arrangement-engine)
- [Difficulty levels](#difficulty-levels)
- [Evaluation](#evaluation)
- [Performance](#performance)
- [Scaling](#scaling)
- [Tech stack](#tech-stack)
- [Repository layout](#repository-layout)
- [Roadmap](#roadmap)

---

## How it works

1. **Submit** a file or URL with a difficulty level (1-5). The API creates a job and streams progress back to the browser.
2. **Ingest** decodes the audio and fingerprints it. If the same song was already processed at that level, the result comes back instantly.
3. **Separate** splits the mix into vocals, bass, drums and everything else.
4. **Analyze** finds the beats, key, chords and melody, and transcribes the remaining notes.
5. **Arrange** writes a two-staff piano part that keeps the melody, fits the requested level and passes the playability check.
6. **Render** quantizes the score and exports MusicXML, MIDI, PDF and an audio preview.

## Architecture

```mermaid
flowchart LR
    subgraph Control["Control plane"]
        C[Web client] -- "POST /jobs" --> A[API]
        A -- "SSE status" --> C
        A -- enqueue --> R[(Redis queues)]
        A -- "job row" --> P[(Postgres)]
    end

    subgraph Workers["Worker pool - CPU and GPU queues, autoscaled"]
        I[1 Ingest<br/>CPU] --> S[2 Separate<br/>GPU]
        S --> AN[3 Analyze<br/>GPU]
        AN --> AR[4 Arrange<br/>GPU]
        AR --> RE[5 Render<br/>CPU]
    end

    R -- "pull job" --> I
    Workers -- status --> P
    RE -- artifacts --> O[(Object store + CDN)]
    O -- "signed URLs" --> C

    subgraph Offline["Offline - sandboxed, no internet"]
        G[Golden set] --> E[Eval harness]
        E --> H[Harbor RL env]
        H --> M[Model registry]
    end

    M -. "deploy if gates pass" .-> AR
    Workers -. "user-flagged jobs" .-> G
```

| Component | Role |
| --- | --- |
| **Web client** | Upload or paste a URL, choose a level, view the score with a synced player, download files. |
| **API** | Auth, rate limiting, input validation (format, max 10 minutes), job creation, progress over Server-Sent Events. |
| **Redis** | Separate CPU and GPU job queues, progress pub/sub, de-duplication of in-flight jobs. |
| **Postgres** | Users, jobs, status, audio-hash to result index, model version used for each job. |
| **Object store + CDN** | Source audio, stems, scores, MIDI, PDF and MP3. Downloads go through signed CDN URLs, never through the app servers. Stems expire after 7 days. |
| **Worker pool** | Runs the five pipeline stages. GPU workers do only GPU work. Every stage output is cached by `(audio hash, stage, model version)`. |

## Pipeline stages

| Stage | Runs on | Does | Output |
| --- | --- | --- | --- |
| **1. Ingest** | CPU | Fetches the upload or URL (`yt-dlp`), decodes with `ffmpeg` to mono WAV, normalizes loudness, trims silence, computes a SHA-256 audio hash and checks the result cache. | `audio.wav` |
| **2. Separate** | GPU | Source separation with Demucs v4 (`htdemucs`); `htdemucs_roformer` takes the vocals from MelBand RoFormer instead (better melodies, 6 to 9 times slower on CPU). Vocals feed the melody, bass feeds the left hand, "other" feeds the harmony, drums are used only for beat tracking. | `stems/` |
| **3. Analyze** | GPU | Beat, downbeat and tempo tracking; key and chord recognition on harmonic stems with HMM smoothing; melody extraction from the vocal stem; polyphonic piano transcription. | `events.json` |
| **4. Arrange** | GPU | Builds the piano part (see [Arrangement engine](#arrangement-engine)). | `score.json` |
| **5. Render** | CPU | Quantizes to the beat grid, writes two-staff MusicXML, MIDI (`pretty_midi`), PDF (Verovio or MuseScore) and an MP3 preview (FluidSynth). | `.musicxml` `.mid` `.pdf` `.mp3` |

## Arrangement engine

Arrangement is where musicality, difficulty and playability are decided, so it runs as a closed loop instead of a single model call.

```mermaid
flowchart LR
    L[Level 1-5] --> PL[Plan]
    CH[Chords + key] --> PL
    B[Bass line] --> PL
    BG[Beat grid] --> PL
    PL -- limits --> GE[Generate]
    MEL[Melody notes] == "hard constraint" ==> GE
    GE -- draft --> PC[Playability check]
    PC -- fail --> RP[Repair]
    RP -- recheck --> PC
    PC -- pass --> DE[Difficulty estimate]
    DE -- "off target" --> PL
    DE -- match --> SC[Score]
```

- **Plan** turns the level into concrete limits: hand span, notes per hand, rhythm grid, left-hand pattern and key.
- **Generate** writes the right hand (melody plus fills) and the left hand (bass plus pattern). A transformer conditioned on a level token uses constrained decoding to mask notes that break the limits.
- **Melody is a hard constraint.** It comes from the isolated vocal stem and becomes the right hand's top voice. The arranger may quantize it but never change its pitches or drop notes. For instrumentals, the most salient line in the "other" stem is used.
- **Harmony** uses chords recognized on harmonic stems only, left-hand voicings chosen by minimal voice-leading movement, and right-hand fills limited to chord tones or stepwise passing tones.
- **Playability check** runs on every draft, per hand:
  - chord span at most a 9th (an octave at levels 1-3)
  - simultaneous notes within the level's limit
  - notes per second under a per-level cap at the song's tempo
  - jumps between consecutive chords reachable in the time available
  - fingering cost from a dynamic-programming fingering model
- **Repair** fixes failures in this order: drop inner voices, fold notes by an octave, simplify rhythm. Unplayable drafts never reach the user.
- **Difficulty estimate** measures the result (density, range, polyphony, leaps, fingering cost) on a 1.0-5.0 scale. If it is more than 0.5 away from the requested level, the planner tightens or loosens the limits and tries again.

Both loops are capped at a few iterations. If they do not converge, the rule-based arranger produces the result.

## Difficulty levels

| Level | Right hand | Left hand | Rhythm grid | Max notes per hand | Key |
| --- | --- | --- | --- | --- | --- |
| **1 Beginner** | Melody, single notes | Chord roots, whole and half notes | Quarter | 1 | Transposed to C, G or F |
| **2 Easy** | Melody plus occasional 3rd | Root plus fifth | Eighth | 2 | Transposed to at most 1 sharp or flat |
| **3 Intermediate** | Melody plus 3rds and 6ths | Block or broken triads | Eighth, syncopation | 3 | Original |
| **4 Upper intermediate** | Melody, octaves on peaks | Alberti bass, arpeggios, octave bass | Sixteenth | 4 | Original |
| **5 Advanced** | Full voicings plus fills | Stride, wide arpeggios | Sixteenth plus triplets | 5 | Original |

## Evaluation

All evaluation and training runs offline in a sandbox with no network access, using pinned model weights and fixed seeds so every run is reproducible.

- **Golden set:** songs paired with human-made piano arrangements, time-aligned to the source audio. This is the reference each output is scored against. A held-out split is never used for training. Reviewed user-flagged jobs are added over time.
- **Eval harness:** runs candidate models on the golden set and reports the metrics below.
- **Harbor RL environment:** the same container image serves as the reinforcement-learning environment. The arranger is the policy, each rollout produces a score, and the reward is a weighted sum of the evaluation metrics, so training and evaluation measure the same thing.
- **Model registry:** versioned checkpoints. A checkpoint is promoted only if it passes every gate, then rolls out to 5% of jobs as a canary before full rollout. Rollback is by version.

| Metric | Measures | Promotion gate |
| --- | --- | --- |
| Melody note F1 | How much of the melody survived arranging (`mir_eval`) | At least the current model |
| Chord accuracy | Harmony against the golden chords | At least the current model |
| Playable % | Bars passing every hand check | 100% |
| Level error | Absolute difference between estimated and requested level | At most 0.5 |
| Human rating | Blind A/B comparison by pianists | Win rate above 50% |

## Performance

Target latency for a 4-minute song on one warm L4-class GPU. These are planning estimates to measure against, not benchmarks.

| Step | New song | New level for a cached song |
| --- | --- | --- |
| Fetch and decode | ~6 s | - |
| Separate | ~12 s | cached |
| Analyze | ~8 s | cached |
| Arrange | ~6 s | ~6 s |
| Render | ~5 s | ~5 s |
| **Total** | **~37 s** | **~11 s** |

How we get there:

- **Token efficiency:** compact score tokens (REMI-style with BPE, for example via MidiTok) shorten sequences, so the arranger needs fewer decoding steps per song.
- **Stage cache:** changing the difficulty reruns only Arrange and Render.
- **Chunking:** audio is split on bar boundaries into ~30 s windows that are processed in parallel. The first chunk streams back as an early preview.
- **Serving:** FP16 or INT8 weights, ONNX or TensorRT for the separator, dynamic batching, and warm models. GPU workers never download files or render PDFs.

## Scaling

GPU time is the bottleneck. The API, Postgres and Redis are stateless or lightly loaded at this scale.

```text
GPU time per new song   ~ separate 12 + analyze 8 + arrange 6   ~ 26 GPU-s

Steady state: 100 users x 2 songs/hr = 200 songs/hr x 26 s     ~ 5,200 GPU-s/hr ~ 1.5 GPUs busy
Burst: 100 songs at once                                       = 2,600 GPU-s
       on  2 GPUs -> last job waits ~ 22 min
       on 12 GPUs -> last job waits ~ 3.6 min   (before cache hits)
```

- **Autoscaling:** the GPU pool scales from 2 to 12 workers on queue depth. CPU workers scale on their own queue.
- **De-duplication:** repeat requests for the same audio are served from the hash cache, and in-flight de-duplication stops two users triggering the same work at once.
- **Fairness:** at most 2 active jobs per user, a 10-minute audio limit, and a visible queue position with an estimated wait.
- **Delivery:** the API runs stateless behind a load balancer, and all files are served from object storage through the CDN.

## Tech stack

| Layer | Choice |
| --- | --- |
| Frontend | TypeScript, React, OpenSheetMusicDisplay for the score, Tone.js for playback |
| API | Python, FastAPI, Server-Sent Events |
| Queue and cache | Redis |
| Database | Postgres |
| Storage | S3-compatible object store with CDN |
| Audio | `yt-dlp`, `ffmpeg` |
| Models | Demucs v4 (separation), RMVPE or CREPE (melody), a piano transcription model, a beat tracker, a chord recognizer, a transformer arranger |
| Symbolic music | `pretty_midi`, `music21`, MidiTok |
| Rendering | Verovio or MuseScore (PDF), FluidSynth (audio preview) |
| Evaluation | `mir_eval`, Harbor |
| Infrastructure | Docker, Kubernetes with queue-based autoscaling |

## Repository layout

```text
ensheetify/
├── ensheet/        # The pipeline and CLI, one module per stage: ingest.py (decode), separate.py (Demucs stems),
│                   #   analyze.py (transcription, beats, analysis cache), arrange.py (rule-based melody-and-chords
│                   #   arranger), render.py (meter, quantize, key, export); pipeline.py chains them
├── api/            # FastAPI service (jobs, auth) and the job worker
├── web/            # Frontend: upload, level picker, score viewer
├── eval/           # Report card, oracle ablations, truth loaders, fetch scripts for the truth datasets
├── docs/           # Evaluation findings
└── tests/          # Unit tests, accuracy floors on the committed truth scores, truth data
```

### Target layout

*Planned.* Stages become separate workers so CPU and GPU work can scale apart; today they are functions in `ensheet/`.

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
├── arranger/       # Engine: planner, generator, playability, repair, difficulty (today ensheet/arrange.py)
├── eval/           # Golden set tooling, sandbox harness, metrics, Harbor env
└── infra/          # Docker and Kubernetes manifests
```

## Roadmap

The five steps below are the roadmap. Each is broken into numbered phases (from the research plan); a phase keeps its number wherever it sits.

1. **MVP: upload to MIDI to PDF.** A single worker decodes, runs an off-the-shelf piano transcriber, quantizes, and exports MusicXML, MIDI and PDF. No separation yet. This proves the end-to-end path. *(Done.)*
2. **Real arrangements.** Add separation, melody and chord extraction, a rule-based arranger with the five levels, the playability check, and the browser player. *(In progress.)*
   - Phase 4, **pulling songs apart** (in progress): Demucs separation behind `--separate`; compare against RoFormer models on the report card.
   - Phase 5, **getting the melody right** (in progress): with `--separate`, a vocal pitch tracker (torchcrepe) corrects the pitch of the notes transcribed from the vocals stem, which become the melody. Next: fitting the quantizer to sung melodies.
   - Phase 6, **chords and bass** (planned): chord recognition on the harmonic stems, aligned to the beats.
   - Phase 7, **writing the piano part** (started): `--arrange` is one rule-based level. Next: the five levels, the playability check with repair, a difficulty estimate, and the in-browser player with a synced score.
3. **Measure it.** Build the golden set and the sandboxed evaluation harness. Every later change has to beat the numbers recorded here. *(Done ahead of step 2, so every step-2 change is measured.)*
   - Phase 1, **a fair test** (done): `eval.report` scores beat, downbeat, melody, chords, notation and playability on rendered scores, real recordings and sung pop songs against human piano arrangements. Every later change has to beat the recorded numbers (`--compare`).
   - Phase 2, **finding the weakest step** (done): `eval.ablate` swaps in each stage's truth; see [docs/eval-findings.md](docs/eval-findings.md).
4. **Learned arranger.** Train a transformer with a level token, then fine-tune it with RL in Harbor using the evaluation metrics as the reward. The rule-based arranger stays as the fallback. *(Planned.)*
   - Phase 10, **the AI arranger** (planned): a transformer with a level token, fine-tuned with RL in a Harbor environment that uses the evaluation metrics as the reward. Its output still goes through the playability check, the rule-based arranger stays as the fallback, and new versions go out as canary rollouts from a model registry.
5. **Scale and speed.** Split CPU and GPU queues, add the stage cache, quantize models, autoscale, and add canary rollouts from the registry. *(Started.)*
   - Phase 3, **quick fixes** (done): meter and pickup from tracked downbeats, an analysis cache across levels, and a separate job worker.
   - Phase 8, **making it fast** (planned): split CPU and GPU queues with a stage cache between them, models kept loaded, FP16/INT8 inference, chunked audio with an early preview.
   - Phase 9, **handling lots of users** (planned): Postgres queue, object storage, autoscaling on queue depth (Docker and Kubernetes manifests in `infra/`), per-user limits.
