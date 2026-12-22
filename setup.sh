#!/usr/bin/env bash
# Installs everything Sgt. Splitter needs on a Mac with Apple Silicon (M1 or newer),
# or on 64-bit Linux with an NVIDIA or AMD graphics card.
# SKIP_GPU_CHECK=1 leaves out the final test split. SGT_SPLITTER_GPU forces a build: rocm, cu130 or cu126.
set -euo pipefail
cd "$(dirname "$0")"
stop() { echo "$1" >&2; exit 1; }
has() { command -v "$1" >/dev/null; }

case "$(uname -s) $(uname -m)" in
"Darwin arm64")
    has brew || stop "Homebrew is required. Install it from https://brew.sh and run this again."
    has ffmpeg || brew install ffmpeg
    has uv || brew install uv
    # yt-dlp needs a JavaScript runtime for YouTube links
    has node || has deno || brew install deno
    torch=("torch>=2.13,<3")
    ;;
"Linux x86_64")
    has ffmpeg || stop "FFmpeg is required. Install it with your package manager, for example: sudo apt install ffmpeg"
    has uv || stop "uv is required. See https://docs.astral.sh/uv/getting-started/installation/ and run this again."
    has node || has deno || echo "Note: YouTube links need Node.js or Deno, and neither is installed."
    # Same choice as detect in launcher/main.go
    gpu="${SGT_SPLITTER_GPU:-}"
    if [ -z "$gpu" ] && nvidia="$(nvidia-smi --query-gpu=driver_version,compute_cap --format=csv,noheader 2>/dev/null | head -1)" && [ -n "$nvidia" ]; then
        gpu="$(awk -F'[, ]+' '{ if ($1+0 >= 580 && $2+0 >= 7.5) print "cu130"; else if ($1+0 >= 560 && $2+0 < 10) print "cu126" }' <<<"$nvidia")"
        [ -n "$gpu" ] || stop "The NVIDIA driver is too old ($nvidia). Update it and run this again."
    fi
    if [ -z "$gpu" ]; then
        grep -qs 0x1002 /sys/class/drm/card*/device/vendor || stop "No AMD card, and no working NVIDIA driver, was found."
        [ -r /dev/kfd ] && [ -w /dev/kfd ] || stop "The AMD card cannot be used for computing. Run: sudo usermod -aG render,video \$USER, then restart."
        gpu=rocm
    fi
    [ "$gpu" = rocm ] && build=rocm7.2 || build="$gpu"
    torch=("torch==2.14.1+$build" "torchvision==0.29.1+$build" --index "https://download.pytorch.org/whl/$build" --index-strategy unsafe-best-match)
    ;;
*)
    stop "This script is for Macs with an M-series processor and 64-bit Linux. On Windows use setup.ps1. On an M-series Mac, this also appears if the Terminal runs under Rosetta."
    ;;
esac

[ -d .venv ] || uv venv --seed --python 3.12 .venv
uv pip install --python .venv/bin/python "${torch[@]}"
extra=()
[ "$(uname -s)" = Darwin ] || extra=(-c constraints-pytorch.txt)
uv pip install --python .venv/bin/python -r requirements.txt --overrides overrides.txt ${extra[@]+"${extra[@]}"}
[ -n "${SKIP_GPU_CHECK:-}" ] || .venv/bin/python -m scripts.check_gpu
