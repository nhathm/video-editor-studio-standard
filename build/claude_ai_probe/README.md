# claude.ai sandbox probe

Measures what a claude.ai sandbox can do for transcripts: machine (CPU, RAM, disk), reachable hosts, `pip install
faster-whisper` time, git download speed of the whisper-small and large-v3-turbo mirrors, and transcript time / memory per clip.
Results feed `docs/notes/transcribe-vi-eval.md`.

1. Put 16 kHz mono WAV clips in `clips/` (git-ignored: they are private recordings).
2. Zip this folder, upload it to a claude.ai chat with Code execution on, and ask Claude to unzip it and run
   `python3 probe.py`, then paste the report printed after `=== PROBE REPORT ===`.
