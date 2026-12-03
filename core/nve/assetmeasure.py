"""Measure and level media for the personal library (ADR 056).

The audio measures are copied from nve-resources `tools/curate.py` (ADR 054 section 6), which must keep working on
its own; change both together. Needs ffmpeg/ffprobe; numpy for attack_ms and bpm.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from nve.paths import NveError

MUSIC_LUFS, MUSIC_PEAK = -14.0, -1.0


def _run(args: list[str]) -> str:
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        raise NveError(f"{args[0]} failed on {args[-1] if len(args) > 1 else ''}: "
                       + ((r.stderr or "").strip().splitlines() or ["?"])[-1][:200])
    return r.stdout + r.stderr


def probe(p: Path) -> dict:
    """duration, has_audio, and for pictures/video width, height, fps."""
    out = json.loads(_run(["ffprobe", "-v", "error", "-show_entries",
                           "format=duration:stream=codec_type,width,height,avg_frame_rate", "-of", "json", str(p)]))
    streams = out.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    res: dict = {"has_audio": any(s.get("codec_type") == "audio" for s in streams)}
    dur = out.get("format", {}).get("duration")
    if dur not in (None, "N/A"):
        res["duration"] = round(float(dur), 3)
    if v:
        res["width"], res["height"] = int(v["width"]), int(v["height"])
        num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
        if float(den or 1) and float(num):
            res["fps"] = round(float(num) / float(den or 1), 3)
    return res


def loudness(p: Path) -> dict:
    out = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(p), "-af", "ebur128=peak=true", "-f", "null", "-"])
    lufs = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", out)
    peak = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", out)
    res = {}
    if lufs and lufs[-1] != "-inf" and float(lufs[-1]) > -70:
        res["lufs"] = float(lufs[-1])     # absent for sounds too short to gate
    if peak and peak[-1] != "-inf":
        res["peak_db"] = float(peak[-1])
    return res


def _mono(p: Path, sr: int):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def attack_ms(p: Path) -> float:
    """Time from the file start to the loudest 10 ms window: where a sound's hit is."""
    import numpy as np
    x = np.abs(_mono(p, 48000))
    if not len(x):
        return 0.0
    env = np.convolve(x, np.ones(480) / 480, mode="same")
    return round(float(np.argmax(env)) / 48.0, 1)


def _flux(p: Path, seconds: float | None = None):
    import numpy as np
    sr, n, hop = 22050, 1024, 512
    x = _mono(p, sr)
    if seconds:
        x = x[: int(seconds * sr)]
    frames = (len(x) - n) // hop
    if frames < 64:
        return None, sr / hop
    idx = np.arange(n)[None, :] + hop * np.arange(frames)[:, None]
    mag = np.log1p(np.abs(np.fft.rfft(x[idx] * np.hanning(n), axis=1)))
    return np.maximum(np.diff(mag, axis=0), 0).sum(axis=1), sr / hop


def bpm(p: Path) -> float:
    """Autocorrelation of the spectral-flux onset envelope, 60-190 bpm, weighted towards 120. Rounded to 1 bpm."""
    import numpy as np
    flux, fps = _flux(p, 240)
    if flux is None:
        return 0.0
    flux = flux - flux.mean()
    ac = np.correlate(flux, flux, mode="full")[len(flux) - 1:]
    lags = np.arange(int(fps * 60 / 190), int(fps * 60 / 60) + 1)
    bpms = 60 * fps / lags
    score = ac[lags] * np.exp(-0.5 * (np.log2(bpms / 120) / 0.5) ** 2)
    return float(round(bpms[int(np.argmax(score))]))


def energy(p: Path) -> int:
    """1-3 from onset density (onsets per second over the first 4 minutes): calm, medium, busy."""
    import numpy as np
    flux, fps = _flux(p, 240)
    if flux is None:
        return 1
    thr = flux.mean() + flux.std()
    onsets = int(np.sum((flux[1:-1] > thr) & (flux[1:-1] >= flux[:-2]) & (flux[1:-1] >= flux[2:])))
    rate = onsets / (len(flux) / fps)
    return 1 if rate < 1.5 else 2 if rate < 3.0 else 3


def tempo(b: float) -> str | None:
    if not b:
        return None
    return "slow" if b < 90 else "medium" if b < 110 else "medium-fast" if b < 130 else "fast"


def level_music(src: Path, dst: Path) -> dict:
    """Music to -14 LUFS / -1 dBTP as 48 kHz stereo AAC: gain plus a 192 kHz limiter, corrected from the encoded file
    (curate.py `_level`). Returns the measured loudness."""
    tmp = dst.with_suffix(".tmp.wav")
    dst.parent.mkdir(parents=True, exist_ok=True)
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ar", "48000", "-ac", "2", str(tmp)])
    try:
        gain = MUSIC_LUFS - loudness(tmp).get("lufs", MUSIC_LUFS)
        lim = 10 ** ((MUSIC_PEAK - 1.0) / 20)
        got: dict = {}
        for _ in range(12):
            _run(["ffmpeg", "-y", "-v", "error", "-i", str(tmp), "-af",
                  f"aresample=192000,volume={gain:.2f}dB,alimiter=limit={lim:.4f}:attack=1:release=50:level=0:"
                  "latency=1,aresample=48000", "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "128k",
                  "-map_metadata", "-1", str(dst)])
            got = loudness(dst)
            miss, over = MUSIC_LUFS - got.get("lufs", MUSIC_LUFS), got.get("peak_db", -99.0) - MUSIC_PEAK
            if abs(miss) <= 0.5 and over <= 0.3:
                break
            gain += miss
            if over > 0.3:
                lim *= 10 ** (-(over + 0.2) / 20)
        return got   # close enough after 12 rounds even when the tolerance was not met
    finally:
        tmp.unlink(missing_ok=True)
