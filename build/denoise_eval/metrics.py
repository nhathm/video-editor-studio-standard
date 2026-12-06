"""Level metrics per output: background floor (10th pct of 50 ms RMS), voice level (95th pct), SI-SDR for synthetic.
Usage: python metrics.py res > metrics.json
"""
import json, sys
from pathlib import Path
import numpy as np
import soundfile as sf

SR = 48000


def frames_db(x):
    n = int(0.05 * SR)
    k = len(x) // n
    r = np.sqrt(np.mean(x[:k * n].reshape(k, n) ** 2, axis=1) + 1e-12)
    return 20 * np.log10(r)


def si_sdr(est, ref):
    n = min(len(est), len(ref)); est, ref = est[:n] - est[:n].mean(), ref[:n] - ref[:n].mean()
    a = np.dot(est, ref) / np.dot(ref, ref)
    t = a * ref; e = est - t
    return 10 * np.log10(np.dot(t, t) / (np.dot(e, e) + 1e-12))


root = Path(sys.argv[1]); out = {}
for d in sorted(p for p in root.iterdir() if p.is_dir()):
    src = Path("wav" if d.name.startswith("IMG") else "syn") / f"{d.name}.wav"
    ref = Path("syn") / f"ref_{d.name}.wav"
    x, _ = sf.read(src, dtype="float32")
    variants = {"original": x} | {f.stem: sf.read(f, dtype="float32")[0] for f in sorted(d.glob("*.wav"))}
    r = sf.read(ref, dtype="float32")[0] if ref.exists() else None
    if r is not None:
        rdb = frames_db(r); speech = rdb > rdb.max() - 30; silent = rdb < -90
    for name, y in variants.items():
        db = frames_db(y)
        m = {"floor_db": round(float(np.percentile(db, 10)), 1), "voice_db": round(float(np.percentile(db, 95)), 1)}
        if r is not None:
            m["si_sdr"] = round(float(si_sdr(y, r)), 1)
            # voice kept: level in frames where the clean voice is loud; noise: level where the voice is silent
            m["voice_db"] = round(float(np.mean(db[:len(speech)][speech[:len(db)]])), 1)
            m["floor_db"] = round(float(np.mean(db[:len(silent)][silent[:len(db)]])), 1)
        out.setdefault(d.name, {})[name] = m
print(json.dumps(out, indent=1))
