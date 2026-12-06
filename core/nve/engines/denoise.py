"""denoise socket: a clip's sound with the background noise lowered or removed (ADR 062).

Job: {"src", "out", "work", "mode"}; mode "reduce" keeps some air (background down ATTN_DB["reduce"] dB, the
default "clear voice, quiet background") and "remove" takes the background out. The result is a 48 kHz mono WAV
on the source's timeline (sample 0 = the container's start), so the cut can read it in place of the clip's sound.

dpdfnet8 / dpdfnet2 (Ceva DPDFNet 48 kHz "HR", Apache-2.0 code and weights): an in-house port of the package's
offline path (`dpdfnet` 0.6.0: onnx_backend.py, audio.py), with the STFT in numpy instead of librosa so nve does not
pull librosa, numba, llvmlite, scipy and scikit-learn (~240 MB) onto claude.ai Free for three functions. The model
streams frame by frame (20 ms window, 10 ms hop) with a state vector, so memory stays flat on long clips. Its own
attenuation limit gives both modes. Models: Hugging Face (pinned revision) when reachable, else the git mirror
`nhathm/nve-resources` (resources.json), both checked against a SHA-256.
rnnoise (Xiph RNNoise 0.2, BSD-3, through the `pyrnnoise` wheel's C library, installed with --no-deps): the light
fallback when onnxruntime or the DPDFNet models cannot be had. "reduce" mixes the original back at -18 dB.

Measured in docs/notes/denoise-eval.md: DPDFNet-8 at 0.45x the clip length on one M1 core (DPDFNet-2 0.16x,
RNNoise 0.07x); Rio picked DPDFNet-8 by ear.
"""
from __future__ import annotations

import hashlib
import importlib
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from nve import resources
from nve.engines import Ctx, Engine, EngineError
from nve.paths import INSTALL_ROOT, NveError
from nve.util import log, retry_once

SR = 48000
# mode -> attenuation limit in dB (None = no limit). Rio chose 18 dB by ear (2026-12-05).
ATTN_DB: dict[str, float | None] = {"reduce": 18.0, "remove": None}
MODES = tuple(ATTN_DB)
# About -90 dBFS of noise on the output: ffmpeg's native AAC encoder never returns on digital silence
# (exact zeros in float input), which "remove" can produce between words.
DITHER = 3e-5

HF_REPO = "Ceva-IP/DPDFNet"
HF_REVISION = "dd6818d00f50c836fed43a6243ebe49116de5964"
MODELS = {
    # engine id -> (resources.json id, file name, SHA-256)
    "dpdfnet8": ("dpdfnet8-48khz-hr", "dpdfnet8_48khz_hr.onnx",
                 "7b3afbb260a08fe9af3d16e3bda992971be1e7e951d1dee7c2d235f5c43f5631"),
    "dpdfnet2": ("dpdfnet2-48khz-hr", "dpdfnet2_48khz_hr.onnx",
                 "7f0575a5cec0ba4ffd8f8bd657e06d007e4ccdd955d76faab922b9d3291dc14b"),
}
NOISY_FRAME_OFFSET = 4   # the offline iSTFT path is ~4 hops ahead: the attenuation mix uses the noisy frame 4 back


# ---- audio in / out ------------------------------------------------------------------------------

def read_audio(src: Path):
    """The clip's sound as 48 kHz mono float32, sample 0 at the container's start (first_pts pads a late audio
    stream), so it lines up with the cut's `-ss` on the original file."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(src), "-vn", "-ac", "1",
                        "-af", f"aresample={SR}:async=1:first_pts=0", "-f", "f32le", "-"],
                       capture_output=True, timeout=3600)
    if r.returncode != 0:
        raise EngineError("bad_input", f"could not decode the sound of {src.name}: {r.stderr.decode(errors='replace')[-200:]}")
    x = np.frombuffer(r.stdout, dtype=np.float32)
    if not len(x):
        raise EngineError("bad_input", f"{src.name} has no sound")
    return x


def write_audio(y, out: Path) -> None:
    """16-bit 48 kHz mono WAV, with a little dither (see DITHER)."""
    import numpy as np
    y = np.asarray(y, np.float32) + np.random.default_rng(0).standard_normal(len(y)).astype(np.float32) * DITHER
    peak = float(np.max(np.abs(y))) if len(y) else 0.0
    if peak > 0.999:
        y = y * (0.999 / peak)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part.wav")
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                        "-c:a", "pcm_s16le", str(tmp)], input=y.tobytes(), capture_output=True, timeout=3600)
    if r.returncode != 0:
        raise EngineError("failed", f"could not write {out.name}: {r.stderr.decode(errors='replace')[-200:]}")
    tmp.replace(out)


# ---- DPDFNet (port of dpdfnet 0.6.0, Apache-2.0, Ceva) -------------------------------------------

def vorbis_window(n: int):
    import numpy as np
    s = np.sin(0.5 * np.pi * (np.arange(n) + 0.5) / (n / 2))
    return np.sin(0.5 * np.pi * s * s).astype(np.float32)


def initial_state(session):
    """The model's start state, from the ONNX metadata (dpdfnet.onnx_backend.load_initial_state_from_metadata)."""
    import numpy as np
    meta = session.get_modelmeta().custom_metadata_map
    n, ne, ns = int(meta["state_size"]), int(meta["erb_norm_state_size"]), int(meta["spec_norm_state_size"])
    st = np.zeros(n, np.float32)
    st[:ne] = np.array([float(v) for v in meta["erb_norm_init"].split(",")], np.float32)
    st[ne:ne + ns] = np.array([float(v) for v in meta["spec_norm_init"].split(",")], np.float32)
    return st


def dpdfnet_enhance(x, session, attn_db: float | None):
    """Same output as dpdfnet.enhance(x, 48000, attn_limit_db=attn_db) for a 48 kHz model (librosa STFT with a
    Vorbis window, center=True, reflect padding; iSTFT with window-sum-square normalisation; output advanced by
    two windows), computed frame by frame."""
    import numpy as np
    spec_in = session.get_inputs()[0]
    win = int((spec_in.shape[-2] - 1) * 2)
    hop = win // 2
    w = vorbis_window(win)
    n = len(x)
    xp = np.pad(np.pad(np.asarray(x, np.float32), (0, win)), (win // 2, win // 2), mode="reflect")
    frames = 1 + (len(xp) - win) // hop
    alpha = None if attn_db is None else float(10.0 ** (-attn_db / 20.0))
    names = ([i.name for i in session.get_inputs()[:2]], [o.name for o in session.get_outputs()[:2]])
    state = initial_state(session)
    y = np.zeros(win + hop * (frames - 1), np.float32)
    wss = np.zeros_like(y)
    w2 = w * w
    noisy_back: list = []
    for t in range(frames):
        spec = np.fft.rfft(xp[t * hop:t * hop + win] * w)
        ri = np.stack([spec.real, spec.imag], axis=-1).astype(np.float32)[None, None]
        enh, state = session.run(names[1], {names[0][0]: ri, names[0][1]: state})
        enh = enh[0, 0]
        if alpha is not None:
            noisy_back.append(ri[0, 0])
            ref = noisy_back.pop(0) if len(noisy_back) > NOISY_FRAME_OFFSET else np.zeros_like(enh)
            enh = alpha * ref + (1.0 - alpha) * enh
        frame = np.fft.irfft(enh[..., 0] + 1j * enh[..., 1], n=win).astype(np.float32) * w
        y[t * hop:t * hop + win] += frame
        wss[t * hop:t * hop + win] += w2
    ok = wss > np.finfo(np.float32).tiny
    y[ok] /= wss[ok]
    y = y[win // 2:len(y) - win // 2]
    y = np.concatenate([y[win * 2:], np.zeros(win * 2, np.float32)])
    return np.pad(y, (0, max(0, n - len(y))))[:n].astype(np.float32)


def model_path(eid: str, ctx: Ctx) -> Path:
    """The verified ONNX file: cached, else Hugging Face (pinned revision), else the git mirror."""
    rid, name, digest = MODELS[eid]
    override = os.environ.get("NVE_DPDFNET_DIR")
    if override and (Path(override) / name).is_file():
        return Path(override) / name
    try:
        dst = resources.cache_dir(rid)
    except NveError:
        dst = Path.home() / ".cache" / "nve" / rid / "hf"
    if (dst / ".verified").exists() and (dst / name).is_file():
        return dst / name
    net = ctx.env.get("network") or {}
    why = "Hugging Face blocked"
    if net.get("huggingface.co") is not False:
        url = f"https://huggingface.co/{HF_REPO}/resolve/{HF_REVISION}/onnx/{name}"
        try:
            got = retry_once(lambda: _download(url, dst / name, digest), f"{name} download (Hugging Face)")
            (dst / ".verified").write_text(f"huggingface {HF_REVISION}\n")
            return got
        except Exception as e:  # noqa: BLE001  blocked, cut off, wrong bytes
            why = str(e)[:120]
            log(f"{name} from Hugging Face failed ({why}); trying the git mirror")
    if rid in resources.catalog() and net.get("github.com", True) is not False:
        try:
            return resources.fetch(rid) / name
        except NveError as e:
            why = str(e)[:160]
    raise EngineError("no_network", f"could not get {name} ({why})")


def _download(url: str, dst: Path, digest: str) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    h = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        for chunk in iter(lambda: r.read(1 << 20), b""):
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != digest:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"checksum mismatch for {dst.name}")
    tmp.replace(dst)
    return dst


def _pip(lock: str, what: str, extra: list[str] | None = None, fallback: list[str] | None = None) -> None:
    """Install pinned packages (ADR 049) into nve's Python; newest compatible ones if the pins do not fit here."""
    if os.environ.get("NVE_NO_PIP") == "1":
        raise EngineError("missing_tool", f"{what} not installed")
    lockf = INSTALL_ROOT / "core" / lock
    pip = [sys.executable, "-m", "pip", "install", "--quiet", *(extra or [])]

    def go():
        r = subprocess.run(pip + ["--require-hashes", "-r", str(lockf)], capture_output=True, text=True) if lockf.exists() else None
        if (r is None or r.returncode != 0) and fallback:
            log(f"pinned {what} is not available here; installing the newest compatible version")
            r = subprocess.run(pip + fallback, capture_output=True, text=True)
        if r is None or r.returncode != 0:
            raise RuntimeError(((r.stderr or r.stdout) if r else "no lock file").strip()[-300:] or "pip failed")
    try:
        retry_once(go, f"pip install {what}")
    except RuntimeError as e:
        raise EngineError("missing_tool", f"pip install {what} failed twice: {str(e).splitlines()[-1][:160]}") from e
    importlib.invalidate_caches()


def _onnxruntime():
    try:
        import onnxruntime
        return onnxruntime
    except ImportError:
        _pip("requirements-denoise.txt", "onnxruntime", fallback=["onnxruntime"])
        try:
            import onnxruntime
            return onnxruntime
        except ImportError as e:
            raise EngineError("missing_tool", "onnxruntime import failed after install") from e


class DPDFNet(Engine):
    capability = "denoise"
    id = "dpdfnet"

    def available(self, ctx: Ctx) -> tuple[bool, str | EngineError]:
        # Only a check: never installs or downloads here.
        rid, name, _ = MODELS[self.id]
        net = ctx.env.get("network") or {}
        cached = resources.is_cached(rid) or bool(os.environ.get("NVE_DPDFNET_DIR"))
        if not cached and net.get("huggingface.co") is False and not (rid in resources.catalog() and net.get("github.com", True)):
            return False, EngineError("no_network", f"{name} download blocked (huggingface.co, and no git mirror)")
        try:
            import onnxruntime  # noqa: F401
        except ImportError:
            if os.environ.get("NVE_NO_PIP") == "1":
                return False, EngineError("missing_tool", "onnxruntime not installed")
            return True, "not installed yet: pip-installed on first use"
        return True, ""

    def run(self, job: dict, ctx: Ctx) -> dict:
        ort = _onnxruntime()
        onnx = model_path(self.id, ctx)
        x = read_audio(Path(job["src"]))
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1      # frame-by-frame: one thread is fastest and leaves cores for the cut
        so.inter_op_num_threads = 1
        t0 = time.time()
        try:
            sess = ort.InferenceSession(str(onnx), sess_options=so, providers=["CPUExecutionProvider"])
            y = dpdfnet_enhance(x, sess, ATTN_DB[job["mode"]])
        except (RuntimeError, ValueError, KeyError) as e:
            raise EngineError("failed", f"{self.id}: {type(e).__name__}: {str(e)[:160]}") from e
        write_audio(y, Path(job["out"]))
        return {"out": job["out"], "seconds": round(time.time() - t0, 1)}


class DPDFNet8(DPDFNet):
    id = "dpdfnet8"


class DPDFNet2(DPDFNet):
    id = "dpdfnet2"


# ---- RNNoise ---------------------------------------------------------------------------------------

def _rnnoise_lib():
    """ctypes handle on the librnnoise shipped inside the pyrnnoise wheel (installed --no-deps: its Python side
    needs matplotlib and audiolab, which nve does not use)."""
    import ctypes
    import importlib.util
    spec = importlib.util.find_spec("pyrnnoise")
    if spec is None:
        _pip("requirements-rnnoise.txt", "pyrnnoise", extra=["--no-deps"], fallback=["--no-deps", "pyrnnoise"])
        spec = importlib.util.find_spec("pyrnnoise")
    if spec is None or not spec.submodule_search_locations:
        raise EngineError("missing_tool", "pyrnnoise not installed")
    folder = Path(list(spec.submodule_search_locations)[0])
    libs = [p for p in folder.iterdir() if p.name.startswith(("librnnoise", "rnnoise")) and p.suffix in (".so", ".dylib", ".dll")]
    if not libs:
        raise EngineError("missing_tool", f"no RNNoise library in {folder}")
    lib = ctypes.CDLL(str(libs[0]))
    lib.rnnoise_create.restype = ctypes.c_void_p
    lib.rnnoise_create.argtypes = [ctypes.c_void_p]
    lib.rnnoise_process_frame.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float)]
    lib.rnnoise_destroy.argtypes = [ctypes.c_void_p]
    return lib


def rnnoise_enhance(x, lib):
    import ctypes
    import numpy as np
    st = lib.rnnoise_create(None)
    n = len(x)
    s = np.pad(np.asarray(x, np.float32) * 32768.0, (0, (-n) % 480))
    out = np.zeros_like(s)
    P = ctypes.POINTER(ctypes.c_float)
    fo = np.zeros(480, np.float32)
    try:
        for i in range(0, len(s), 480):
            fi = np.ascontiguousarray(s[i:i + 480])
            lib.rnnoise_process_frame(st, fo.ctypes.data_as(P), fi.ctypes.data_as(P))
            out[i:i + 480] = fo
    finally:
        lib.rnnoise_destroy(st)
    return (out[:n] / 32768.0).astype(np.float32)


def align(wet, dry, max_lag: int = 4800):
    """Shift `wet` back by the lag (0..max_lag samples) that best matches `dry` (cross-correlation on the first
    10 s), so mixing the original back in does not comb-filter. Same length as `dry`."""
    import numpy as np
    n = min(len(dry), SR * 10)
    a = dry[:n]
    b = np.pad(wet, (0, max(0, n + max_lag - len(wet))))[:n + max_lag]
    size = 1 << int(np.ceil(np.log2(2 * (n + max_lag))))
    cc = np.fft.irfft(np.conj(np.fft.rfft(a, size)) * np.fft.rfft(b, size), size)[:max_lag + 1]
    lag = int(np.argmax(cc))
    out = wet[lag:]
    return np.pad(out, (0, max(0, len(dry) - len(out))))[:len(dry)].astype(np.float32)


class RNNoise(Engine):
    id, capability = "rnnoise", "denoise"

    def available(self, ctx: Ctx) -> tuple[bool, str | EngineError]:
        import importlib.util
        if importlib.util.find_spec("pyrnnoise") is None:
            if os.environ.get("NVE_NO_PIP") == "1":
                return False, EngineError("missing_tool", "pyrnnoise not installed")
            return True, "not installed yet: pip-installed on first use"
        return True, ""

    def run(self, job: dict, ctx: Ctx) -> dict:
        lib = _rnnoise_lib()
        x = read_audio(Path(job["src"]))
        t0 = time.time()
        y = align(rnnoise_enhance(x, lib), x)
        db = ATTN_DB[job["mode"]]
        if db is not None:
            y = y + x * float(10 ** (-db / 20))
        write_audio(y, Path(job["out"]))
        return {"out": job["out"], "seconds": round(time.time() - t0, 1)}


ENGINES = [DPDFNet8, DPDFNet2, RNNoise]


# ---- noise measure (ingest) --------------------------------------------------------------------------

# A clip counts as noisy when the background sits less than this many dB under the voice. Calibrated on the eval
# clips (docs/notes/denoise-eval.md): noisy phone clips 5-17 dB, a quiet room 25 dB and more.
NOISY_SNR_DB = 20.0
# ... and the background is above this level (a quiet clip's floor is digital silence or room tone far down).
NOISY_FLOOR_DB = -60.0


def measure_noise(src: Path) -> dict | None:
    """Background floor (10th percentile of 50 ms RMS), voice level (95th percentile) and their gap, on 16 kHz
    mono. None when the clip has no decodable sound."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
                        "-f", "f32le", "-"], capture_output=True, timeout=1800)
    x = np.frombuffer(r.stdout, dtype=np.float32) if r.returncode == 0 else np.zeros(0, np.float32)
    k = len(x) // 800
    if k < 20:
        return None
    db = 20 * np.log10(np.sqrt(np.mean(x[:k * 800].reshape(k, 800) ** 2, axis=1)) + 1e-9)
    floor, voice = float(np.percentile(db, 10)), float(np.percentile(db, 95))
    snr = voice - floor
    return {"floor_db": round(floor, 1), "voice_db": round(voice, 1), "snr_db": round(snr, 1),
            "noisy": bool(snr < NOISY_SNR_DB and floor > NOISY_FLOOR_DB)}
