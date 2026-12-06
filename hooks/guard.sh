#!/usr/bin/env bash
# Runs guard_install_dir.py with whichever Python this machine has: python3 (macOS, Linux), python or the py
# launcher (Windows, where Claude Code runs hooks in Git Bash and "python3" is often missing or the Store stub).
# No working Python: let the tool call through (the guard is a safety net, never a blocker of its own).
HERE="$(cd "${BASH_SOURCE[0]%/*}" && pwd -P)"   # builtins only: PATH may hold nothing else
for c in python3 python "py -3"; do
  if $c -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1; then
    exec $c "$HERE/guard_install_dir.py"
  fi
done
exit 0
