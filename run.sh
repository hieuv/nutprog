#!/usr/bin/env bash
# Run the app inside WSL / Linux.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ ! -d "$root/.venv" ]; then
    python3 -m venv "$root/.venv"
fi

"$root/.venv/bin/python" "$root/main.py"
