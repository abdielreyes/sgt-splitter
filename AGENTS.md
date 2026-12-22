# Guide for coding agents

Sgt. Splitter is a local web app that splits songs into stems with AI, then plays, mixes, varispeeds and exports them. It also tracks chords and BPM, and stores notes and synced lyrics. One user, one machine, no accounts, no cloud. The name is a joke on the Beatles' *Sgt. Pepper's Lonely Hearts Club Band*. It used to be called MyMoses.

## Commands

| | Windows (NVIDIA or AMD) | Mac (M series), Linux (NVIDIA or AMD) |
|---|---|---|
| Install | `.\setup.ps1` | `./setup.sh` |
| Run | `.\run.ps1` | `./run.sh` |
| Python | `.\.venv\Scripts\python.exe` | `.venv/bin/python` |

With that Python, from the repo root:
- `-m pytest -q`: unit tests. No GPU or models needed, but FFmpeg must be on PATH.
- `-m scripts.check_gpu [audio] [fast|balanced|best]`: a real split on the GPU. Run after touching `separation.py`, `device.py` or dependencies.
- `-m scripts.check_lyrics AUDIO [whisper model]`: a real transcription.

- `scripts/build_release.py [version]`: builds the single-file launchers into `dist/` (needs Go).

There is no frontend build. Static files are read on each request, so a page reload is enough; Python changes need a server restart. Before restarting, check `GET /api/jobs` for songs in progress (they restart from the beginning).

## Layout

| File | Role |
|---|---|
| `app/main.py` | FastAPI routes, song state, the single work queue |
| `app/worker.py` | Runs heavy tasks in a child process; crash retry and stall watchdog |
| `app/device.py` | Picks the GPU: `cuda` (ROCm or NVIDIA) or `mps` (Apple) |
| `app/options.py` | Every choice the user can make (instruments, quality presets, lyrics, chords) and its checks |
| `app/separation.py` | BS-Roformer SW and Demucs through `audio-separator` |
| `app/audio.py` | Decode, tuning detection, varispeed, export. Everything is float32 stereo at 44.1 kHz |
| `app/analysis.py` | Beats, tempo and chords from the stems (librosa and NumPy, CPU) |
| `app/lyrics.py` | Whisper transcription, LRC text, LRCLIB search |
| `app/progress.py` | Turns library tqdm bars into progress messages |
| `app/paths.py` | `data`, `models` and `cookies.txt` locations; `SGT_SPLITTER_HOME` moves them |
| `app/storage.py` | Sizes and cleaning of models and temporary files. Never touches songs |
| `app/updates.py` | Settings file, version and the "Check now" button |
| `app/static/settings.js` | Settings dialog |
| `app/youtube.py` | Link validation and download through yt-dlp |
| `app/static/app.js` | Song list, playback engine, transport, mixer, chords |
| `app/static/lyrics.js` | Lyrics and notes panel. Loads after `app.js` and shares its globals |
| `launcher/` | Go program behind the release files: embeds `app/`, installs everything on first start |

## How a song flows

1. `POST /api/jobs` (file) or `/api/links` (YouTube) creates `data/<id>/` and queues `process`.
2. `process` downloads if needed, then runs the `split` child task, which writes one FLAC per stem.
3. `analyze` runs in its own child and writes `analysis.json`. If it fails, the song is still usable.
4. Lyrics are transcribed only on request, through the same queue, so two tasks never share the GPU.

Files in `data/<id>/`: `job.json` (state), `original.*`, `<stem>.flac`, `analysis.json`, `text.json` (the user's notes and lyrics), `lyrics_ai.txt` (last transcription). `job.json` keeps the options used: `split`, `chords`. Songs from before v1.1 have `mode` ("4" or "6") instead of `split`; `options.of_song` handles both. Song `status`: `queued`, `working`, `done`, `error`. `analysis` and `lyrics.state` are tracked separately.

Child to parent protocol: stdout lines starting with `@@splitter ` followed by JSON: `{"step"}`, `{"progress"}`, then one final `{"result"}` or `{"error"}`. No final message means it crashed, and it is retried. Exit codes are not trusted: native crashes have returned 0.

## Releases

Push a tag `vX.Y.Z`. `.github/workflows/release.yml` builds both files, does a real first start on a clean Mac, then publishes. On Windows it only tests that the NVIDIA packages install, as those machines have no GPU. Run the file on a real PC first, with `SGT_SPLITTER_HOME` set to an empty folder, `SGT_SPLITTER_PORT` to a free port and `SGT_SPLITTER_NO_BROWSER=1`. `SGT_SPLITTER_GPU` (`amd` for Windows, `rocm` for Linux, `cu130`, `cu126`, `apple`) forces a GPU build.

The launcher downloads a pinned, hash-checked `uv`, which installs Python 3.12 and the packages (AMD's through pip, because uv rejects them). FFmpeg comes from the `imageio-ffmpeg` package and the JavaScript runtime from `deno`. Torch versions are listed twice, in `launcher/main.go` and in the setup scripts: change both. `overrides.txt` drops `diffq`, which the engine imports but we do not need; `separation.skip_diffq` gives it a stand-in.

`launcher/update.go` runs at each start: it asks GitHub for the latest release, checks the file against `SHA256SUMS.txt`, runs it with `--version` and swaps it in. So **a release reaches every user by itself**: never publish one that has not passed the workflow, keep the file names, and never delete `SHA256SUMS.txt`. Only `vX.Y.Z` builds update themselves. When only `requirements.txt` changes, PyTorch is kept (`installed-gpu`).

When a model is replaced, remove it from `storage.KNOWN`: that is what offers the old file for deletion.

Packages reinstall only when `requirements.txt`, the constraints or the launcher's torch list change.

## Rules that are easy to break

- **Never import torch in the server process.** The AMD runtime has crashed natively (access violation in `amdhip64_7.dll`), which Python cannot catch. In a child, the app survives and retries.
- **Never fall back to CPU for splitting.** The user requires the GPU. Without one, the app says so and refuses.
- **Never overwrite user text.** Transcriptions go to `lyrics_ai.txt`; the page offers them.
- **Never let a dependency replace torch.** On Windows always pass `-c constraints-windows-amd.txt` or `-c constraints-pytorch.txt` when installing.
- **`other` is the song minus the chosen instruments.** So the stems always add up to the original, whatever the user picks.
- **Splitting again must not lose the earlier stems.** New ones are written as `<stem>.new` and renamed when all are complete.
- **Keep the stem balance.** The engine normalizes loud stems one by one, so `separation.split` feeds it a quieter mix and undoes the gain. Any level change must use one shared gain (`audio.fit`).
- **Varispeed moves pitch and speed together.** No time-stretching. Playback uses `playbackRate`; export resamples by the same ratio.
- **Stems start at one shared audio-clock time.** Never start them separately.
- **Show progress for anything slow.** A percentage when it can be measured, otherwise the moving bar (`<progress>` without a value).
- **Do not edit Python files under a running server.** Its child processes load the new code while the server keeps the old. Restart it.
- **Send nothing out silently.** Only installation, the update check at start (can be turned off), YouTube downloads, model downloads and an explicit LRCLIB search use the network. Do not put personal data in requests.
- The server listens on 127.0.0.1 only and rejects foreign hosts and origins. Keep it that way.
- `data/`, `models/` and `cookies.txt` are private and ignored by git.

## Known traps

- Separation quality comes from the model, not its settings: overlap and repetitions add 0.1 to 0.2 dB, changing Demucs for BS-Roformer SW added 7 dB on piano. Numbers are in `app/options.py`. Measure against known tracks before changing a preset.
- `librosa.beat.beat_track` (1.0.1 with numba 0.68.1) crashes Python on full-length songs on Windows. `analysis.beat_path` replaces it.
- Whisper skips the first lines if a song starts with silence, hence `clip_timestamps=sung_stretches(...)`.
- Whisper's word timing uses sparse tensors and float64, which Apple GPUs lack. `lyrics.load_model` keeps those parts on the CPU.
- `PYTORCH_ENABLE_MPS_FALLBACK` must be set before torch is imported; importing `app.device` does it.
- Tuning detection only measures to the nearest semitone (within 50 cents).
- Chord names are relative to the detected tuning, so the shown shift depends on tuning and varispeed together.
- YouTube sometimes blocks anonymous downloads ("not a bot"). It is intermittent. An optional `cookies.txt` exported by the user is supported; never read browser cookies.
- uv refuses AMD's `rocm_sdk_core` wheel ("Invalid entry point name: amdclang++"). pip accepts it.
- `audio-separator` imports `audioread` without declaring it.

## Platform status

- **Windows 11, RX 7800 XT, ROCm 7.2.1, torch 2.9.1:** used daily. AMD does not list this card as supported on Windows.
- **Mac, M series:** installed and tested by `.github/workflows/mac.yml` on GitHub's Apple Silicon machines. See the latest run for its state. Not yet used on a personal Mac.
- **Windows, NVIDIA:** the launcher and `setup.ps1` pick CUDA 13.0 (Turing or newer) or 12.6 (older cards). The installation is tested on GitHub, but **no split has been run on an NVIDIA card yet**.
- **Linux, x86-64:** `setup.sh` and the launcher pick CUDA 13.0, 12.6 or ROCm 7.2. The installation is tested on GitHub and on a clean Ubuntu, but **no split has been run on a Linux GPU yet**.

## Conventions

- Small modules, plain JavaScript, no frameworks. Comments explain why, not what.
- Build DOM with `textContent`, never `innerHTML`: titles and lyrics come from outside.
- Interface text is English. Errors tell the user what to do next.
- New heavy work: add a task in `worker.py`, queue it in `main.py`, and fake it in `tests/test_api.py`.

## License

PolyForm Noncommercial 1.0.0 (`LICENSE.md`); the owner keeps commercial rights and plans to use this code in a commercial product. So do not copy in third-party code under GPL, AGPL or noncommercial terms, and call this project "source-available", not "open source". Outside contributions need the contributor's agreement to commercial use before merging.

Dependencies are listed in `THIRD-PARTY.md`: update it when adding one, and check its license first. The BS-Roformer SW model and the Demucs models are not cleared for commercial use, so a commercial version needs another splitting engine or models.
