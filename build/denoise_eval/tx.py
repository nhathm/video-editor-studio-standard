"""Transcribe wav files with nve's current faster-whisper path (large-v3-turbo int8, WHISPER_AF, DECODE, hallucination filter).
Usage: PYTHONPATH=<repo>/core <repo>/.venv/bin/python tx.py out.json file1.wav file2.wav ...
"""
import json, subprocess, sys, time, tempfile
from pathlib import Path
from faster_whisper import WhisperModel
from nve.engines.transcribe import WHISPER_AF, DECODE, drop_hallucinations, wav_float32

out = Path(sys.argv[1])
res = json.loads(out.read_text()) if out.exists() else {}
model = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8", cpu_threads=4)
tmp = Path(tempfile.mkdtemp())
for f in sys.argv[2:]:
    if f in res:
        continue
    w16 = tmp / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", f, "-af", WHISPER_AF, "-ac", "1", "-ar", "16000",
                    "-c:a", "pcm_s16le", str(w16)], check=True)
    t = time.time()
    segs, info = model.transcribe(wav_float32(w16), language="vi", word_timestamps=True, **DECODE)
    words = [{"text": w.word.strip(), "start": w.start, "end": w.end} for s in segs for w in (s.words or []) if w.word.strip()]
    kept, dropped = drop_hallucinations(words)
    res[f] = {"text": " ".join(w["text"] for w in kept), "dropped": " ".join(w["text"] for w in dropped),
              "secs": round(time.time() - t, 2)}
    print(Path(f).name, "|", res[f]["text"], flush=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1))
