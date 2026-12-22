#!/usr/bin/env bash
# Installs everything Sgt. Splitter needs on a Mac with Apple Silicon (M1 or newer).
# SKIP_GPU_CHECK=1 leaves out the final test split.
set -euo pipefail
cd "$(dirname "$0")"

if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    echo "This script is for Macs with an M-series processor. On Windows use setup.ps1." >&2
    echo "On an M-series Mac, this also appears if the Terminal runs under Rosetta." >&2
    exit 1
fi
if ! command -v brew >/dev/null; then
    echo "Homebrew is required. Install it from https://brew.sh and run this again." >&2
    exit 1
fi
command -v ffmpeg >/dev/null || brew install ffmpeg
command -v python3.12 >/dev/null || brew install python@3.12
# yt-dlp needs a JavaScript runtime for YouTube links
command -v node >/dev/null || command -v deno >/dev/null || brew install deno

[ -d .venv ] || python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install "torch>=2.13,<3" -r requirements.txt
[ -n "${SKIP_GPU_CHECK:-}" ] || .venv/bin/python -m scripts.check_gpu
