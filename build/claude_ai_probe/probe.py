"""Measure what a claude.ai sandbox can do for Vietnamese transcripts (docs/notes/transcribe-vi-eval.md).

Run inside a claude.ai chat (Code execution on), with this folder uploaded:
    python3 probe.py [clip.wav ...]
Prints one JSON report: machine (CPU, RAM, disk, Python), which hosts answer, pip install time of
faster-whisper, git download speed of the whisper-small and large-v3-turbo mirrors, and per clip the transcript, time and memory.
Standard library only, apart from what it installs. Each step is timed and a failing step does not stop the rest.
"""
from __future__ import annotations

import json
import os
import platform
import resource
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = "https://github.com/nhathm/nve-resources.git"
SMALL_PATH = "whisper-small-ct2-int8/v1"
TURBO_PATH = "whisper-large-v3-turbo-ct2-int8/v1"
HOSTS = ["https://github.com", "https://pypi.org/simple/", "https://registry.npmjs.org/",
         "https://huggingface.co/api/models/Systran/faster-whisper-small",
         "https://raw.githubusercontent.com/", "https://objects.githubusercontent.com/",
         "https://release-assets.githubusercontent.com/", "https://api.elevenlabs.io/"]
DECODE = {"vad_filter": True, "vad_parameters": {"threshold": 0.35, "min_silence_duration_ms": 700, "speech_pad_ms": 300},
          "condition_on_previous_text": False}
report: dict = {}


def step(name):
    def wrap(fn):
        t = time.time()
        try:
            report[name] = {"ok": True, **(fn() or {})}
        except Exception as e:  # noqa: BLE001
            report[name] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[-300:]}"}
        report[name]["sec"] = round(time.time() - t, 1)
        print(f"[probe] {name}: {json.dumps(report[name], ensure_ascii=False)[:300]}", flush=True)
        return fn
    return wrap


@step("machine")
def _machine():
    mem = {}
    if Path("/proc/meminfo").exists():
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            if k in ("MemTotal", "MemAvailable"):
                mem[k] = round(int(v.split()[0]) / 2**20, 2)
    cg = None
    for p in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        if Path(p).exists():
            cg = Path(p).read_text().strip()
    du = shutil.disk_usage("/tmp")
    return {"python": sys.version.split()[0], "platform": platform.platform(), "machine": platform.machine(),
            "cpus": os.cpu_count(), "affinity": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
            "mem_gb": mem, "cgroup_mem_limit": cg, "tmp_free_gb": round(du.free / 2**30, 1),
            "ffmpeg": shutil.which("ffmpeg"), "git": shutil.which("git"), "node": shutil.which("node"),
            "cloud_markers": [p for p in ("/mnt/user-data", "/mnt/skills") if Path(p).exists()]}


@step("network")
def _network():
    out = {}
    for url in HOSTS:
        t = time.time()
        try:
            urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=8)
            out[url] = "ok"
        except urllib.error.HTTPError as e:
            out[url] = f"http {e.code}" if e.code != 403 else "blocked (403)"
        except Exception as e:  # noqa: BLE001
            out[url] = f"blocked ({type(e).__name__})"
        out[url] += f" {time.time() - t:.1f}s"
    return {"hosts": out}


@step("pip_faster_whisper")
def _pip():
    try:
        import faster_whisper  # noqa: F401
        return {"already": True}
    except ImportError:
        pass
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "faster-whisper"], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout)[-400:])
    import faster_whisper
    return {"version": faster_whisper.__version__}


def fetch(path: str) -> dict:
    """Sparse partial clone of one mirror folder, parts joined (as nve.resources does)."""
    t0 = time.time()
    root = Path("/tmp/probe-model")
    if not root.exists():
        subprocess.run(["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", REPO, str(root)],
                       check=True, capture_output=True, text=True)
    subprocess.run(["git", "sparse-checkout", "add", path], cwd=root, check=True, capture_output=True, text=True)
    d = root / path
    parts = sorted(d.glob("model.bin.part-*"))
    with open(d / "model.bin", "wb") as f:
        for p in parts:
            f.write(p.read_bytes())
            p.unlink()
    mb = sum(p.stat().st_size for p in d.iterdir()) / 1e6
    return {"mb": round(mb), "mb_per_s": round(mb / max(0.1, time.time() - t0), 1)}


step("git_whisper_small")(lambda: fetch(SMALL_PATH))
step("git_whisper_turbo")(lambda: fetch(TURBO_PATH))


def transcribe(clips, model_dir):
    import numpy as np
    from faster_whisper import WhisperModel
    t = time.time()
    model = WhisperModel(str(model_dir), device="cpu", compute_type="int8")
    out = {"load_sec": round(time.time() - t, 1), "clips": {}}
    for c in clips:
        wav = Path("/tmp") / (Path(c).stem + ".16k.wav")
        af = ["-af", "highpass=f=80,loudnorm=I=-20:TP=-2:LRA=11"] if shutil.which("ffmpeg") else []
        if shutil.which("ffmpeg"):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(c), "-vn", *af, "-ac", "1", "-ar", "16000",
                            "-c:a", "pcm_s16le", str(wav)], check=True)
        else:
            wav = Path(c)
        import wave
        with wave.open(str(wav), "rb") as w:
            a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
        t = time.time()
        segs, _ = model.transcribe(a, language="vi", word_timestamps=True, **DECODE)
        text = " ".join(w.word.strip() for s in segs for w in (s.words or []))
        sec = time.time() - t
        out["clips"][Path(c).name] = {"sec": round(sec, 1), "audio_sec": round(len(a) / 16000, 1),
                                      "rtf": round(sec / max(0.1, len(a) / 16000), 2), "text": text}
    out["peak_rss_gb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20, 2)
    return out


clips = sys.argv[1:] or sorted(str(p) for p in HERE.glob("clips/*.wav"))
step("transcribe_small")(lambda: transcribe(clips, Path("/tmp/probe-model") / SMALL_PATH))
step("transcribe_turbo")(lambda: transcribe(clips, Path("/tmp/probe-model") / TURBO_PATH))   # peak_rss covers both
print("\n=== PROBE REPORT (copy everything below) ===")
print(json.dumps(report, ensure_ascii=False, indent=1))
