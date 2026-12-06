#!/usr/bin/env bash
# Regenerate nve's pinned Python requirements from the *.in files (ADR 049). Needs uv.
# Universal locks (every OS, Python 3.10+), every wheel and sdist hashed; installed with
# `pip install --require-hashes -r <file>`. Commit the .txt files with the .in change.
set -euo pipefail
cd "$(dirname "$0")/.."
lock() {
  uv pip compile "$1" --universal --python-version 3.10 --generate-hashes --quiet \
    --custom-compile-command "build/lock.sh" -o "$2" "${@:3}"
  echo "$2: $(grep -cE '^[a-zA-Z0-9]' "$2") packages"
}
lock core/requirements.in core/requirements.txt
lock core/requirements-whisper.in core/requirements-whisper.txt
lock core/requirements-link.in core/requirements-link.txt
lock core/requirements-denoise.in core/requirements-denoise.txt
lock core/requirements-rnnoise.in core/requirements-rnnoise.txt --no-deps
