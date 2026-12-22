#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
url=http://127.0.0.1:8000
opener=xdg-open
[ "$(uname -s)" = Darwin ] && opener=open
(sleep 6 && "$opener" "$url" >/dev/null 2>&1 || echo "Open $url in your browser") &
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
