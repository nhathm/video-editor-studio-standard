"""Pro key engines (edition feature `ai_key`, macOS): better green screen and background removal without a screen.

Green screen (`mode: chroma`):
  ibk         IBK-style colour keyer (as in Nuke's IBK / Keylight): a clean plate of the screen is rebuilt per
              pixel, alpha = how far a pixel is from the plate's green dominance, black/white clipped, re-snapped
              to luminance edges (phone video stores colour at half resolution), unmixed + despilled at the
              edge, smoothed over time where the picture is still. The Apple Vision person matte (vision.py)
              is only the garbage mask and the solid core. No model download; ~0.25 s per 1080p frame on an
              M1 (keyfill: ~0.45 s).

Plain background (`mode: matte`):
  matanyone2  MatAnyone 2 video matting (NTU S-Lab licence, non-commercial: Pro only), started from the Apple
              Vision mask of the first frame, kept to the person and held objects (Vision person + foreground
              instances) on every frame, refined against the picture. Runs in its own venv
              (~/.nve/matte-venv, pip-installed on first use, ~1 GB with the model) through matte_worker.py.
              ~0.6 s per 1080p frame on an M1.
  vision      Apple Vision person mask, refined (guided filter + temporal smoothing). Fast, no download;
              drops objects the person holds.
  hfmatte     HyperFrames `remove-background` matte, refined the same way. Any OS with Node >= 22.

Chosen in a shoot-out on the owner's clips (2026-12-05) against BiRefNet, Robust Video Matting and CorridorKey
(CorridorKey looked best on green but ran ~4 s per frame; BiRefNet flickers frame to frame).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from nve import edition
from nve.engines import Ctx, Engine, EngineError
from nve.engines import vision
from nve.engines.key import VP9_ALPHA, _hex_rgb
from nve.util import log

MATTE_VENV = Path.home() / ".nve" / "matte-venv"
MATTE_WORKER = Path(__file__).with_name("matte_worker.py")
MATANYONE2 = "matanyone2 @ git+https://github.com/pq-yang/MatAnyone2@0079197acd6d16a741f71558809c06c586c579e0"
MATTE_DEPS = ["torch", "torchvision", "numpy", "opencv-python-headless", "omegaconf", "hydra-core", "tqdm",
              "imageio", "pillow", "huggingface_hub", "safetensors", "typer", "requests", "einops",
              "hatchling==1.25.0", "editables"]   # newer hatchling cannot build MatAnyone 2 (duplicate config file)
# MatAnyone 2 (and the Vision masks for plain backgrounds) run at this short side; the matte is scaled up and
# re-snapped to the full frame. 540 vs 720 on an M1: 0.59 vs 1.03 s per 1080p frame, edges look the same.
WORK_SHORT_SIDE = int(os.environ.get("NVE_MATTE_SIZE") or 540)


# --- shared helpers -------------------------------------------------------------------------------------------

def guided(cv2, I, p, r: int, eps: float):
    """Guided filter (He et al.): p smoothed but following the edges of the guide image I (float32)."""
    k = (2 * r + 1, 2 * r + 1)
    mI, mp = cv2.boxFilter(I, -1, k), cv2.boxFilter(p, -1, k)
    A = (cv2.boxFilter(I * p, -1, k) - mI * mp) / (cv2.boxFilter(I * I, -1, k) - mI * mI + eps)
    B = mp - A * mI
    return cv2.boxFilter(A, -1, k) * I + cv2.boxFilter(B, -1, k)


def _ell(cv2, n: float):
    n = max(3, int(round(n)) | 1)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))


def _reader(src: str, W: int, H: int):
    return subprocess.Popen(["ffmpeg", "-v", "error", "-i", src, "-vf", f"scale={W}:{H}", "-f", "rawvideo",
                             "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def _writer(out: str, W: int, H: int, fps):
    return subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}",
                             "-r", str(fps), "-i", "-", *VP9_ALPHA, out], stdin=subprocess.PIPE)


def constant_rate(src: str, fps, work: Path) -> str:
    """Apple Vision reads the frames that are really in the file, ffmpeg repeats frames to a constant rate: for a
    variable-frame-rate source the two streams would drift apart. Such a source is re-timed to `fps` first (the
    cut nve makes is already constant, so this is only a guard)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=r_frame_rate,avg_frame_rate", "-of", "csv=p=0", src], capture_output=True, text=True)
    rates = [x for x in (r.stdout or "").strip().split(",") if x]

    def val(x):
        n, _, d = x.partition("/")
        return float(n) / float(d or 1) if float(d or 1) else 0.0
    if len(rates) == 2 and abs(val(rates[0]) - val(rates[1])) < 0.01:
        return src
    out = work / (Path(src).stem + "_cfr.mp4")   # mp4: AVFoundation does not read mkv
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-an", "-vf", f"fps={fps}", "-c:v", "libx264", "-crf", "12",
                    "-preset", "veryfast", "-pix_fmt", "yuv420p", str(out)], check=True)
    return str(out)


def _ai_key_ready(ctx: Ctx) -> tuple[bool, str | EngineError]:
    if not edition.has("ai_key"):   # the router already skips them quietly; this is for `nve engines`
        return False, EngineError("not_installed", "the AI key engines are part of the Pro edition")
    if not ctx.env.get("opencv"):
        return False, EngineError("missing_tool", "opencv missing")
    return True, ""


# --- IBK green screen keyer -----------------------------------------------------------------------------------

class IbkState:
    """What one frame passes to the next: the screen plate and the previous alpha / picture."""

    def __init__(self, screen=(0x1D, 0x75, 0x4E)):
        self.screen = screen
        self.plate = None
        self.n = 0
        self.prev_a = None
        self.prev_f = None


def clean_plate(cv2, np, f, known, screen):
    """f float32 HxWx3, known bool HxW (pixels that are surely screen). The screen colour everywhere, filled into
    the subject from nearby screen pixels (normalized convolution at 1/8 scale), so uneven light keys evenly."""
    H, W = known.shape
    s = 8
    w, h = max(1, W // s), max(1, H // s)
    fs = cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA)
    ks = (cv2.resize(known.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA) > 0.99).astype(np.float32)
    if ks.sum() < 20:   # hardly any screen visible: use the screen colour from ingest
        return np.broadcast_to(np.array(screen, np.float32), f.shape).copy()
    out = fs * ks[..., None]
    have = ks.copy()
    for sigma in (2, 4, 8, 16, 32):
        acc = cv2.GaussianBlur(out, (0, 0), sigma)
        wacc = cv2.GaussianBlur(have, (0, 0), sigma)
        need = (have < 0.5) & (wacc > 1e-3)
        out = np.where(need[..., None], acc / np.maximum(wacc, 1e-4)[..., None], out)
        have = np.where(need, 1.0, have)
    out = np.where((have < 0.5)[..., None], np.array(screen, np.float32), out)
    return cv2.resize(cv2.GaussianBlur(out, (0, 0), 1.5), (W, H), interpolation=cv2.INTER_CUBIC)


def ibk_frame(f8, person, st: IbkState, cv2, np, scale: float = 1.0):
    """One green-screen frame. f8: HxWx3 uint8 RGB, person: HxW uint8 AI matte. Returns HxWx4 uint8 RGBA.
    `scale` = frame width / 720 (the tuning size); kernel sizes follow it."""
    H, W = person.shape
    out = np.zeros((H, W, 4), np.uint8)
    f = f8.astype(np.float32)
    I = cv2.cvtColor(f8, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    # the AI matte is low resolution: snap it to the picture's edges
    m = (np.clip(guided(cv2, I, person.astype(np.float32) / 255, max(2, int(8 * scale)), 1e-3), 0, 1) * 255).astype(np.uint8)
    garbage = cv2.dilate((m > 40).astype(np.uint8), _ell(cv2, 41 * scale))
    d_full = f[..., 1] - np.maximum(f[..., 0], f[..., 2])
    if st.plate is None or st.n % 6 == 0:   # the screen does not move: rebuild the plate every 6 frames
        known = (d_full > 25) & (cv2.dilate((m > 10).astype(np.uint8), _ell(cv2, 15 * scale)) == 0)
        st.plate = clean_plate(cv2, np, f, known, st.screen)
    st.n += 1
    ys, xs = np.nonzero(garbage)
    if not len(ys):
        st.prev_a, st.prev_f = np.zeros((H, W), np.float32), f
        return out
    pad = int(16 * scale)
    y0, y1 = max(int(ys.min()) - pad, 0), min(int(ys.max()) + pad + 1, H)
    x0, x1 = max(int(xs.min()) - pad, 0), min(int(xs.max()) + pad + 1, W)
    sl = (slice(y0, y1), slice(x0, x1))
    fc, Ic, mc, gc, d = f[sl], I[sl], m[sl], garbage[sl], d_full[sl]
    S = st.plate[sl]
    ds = np.maximum(S[..., 1] - np.maximum(S[..., 0], S[..., 2]), 20)
    a = 1 - np.clip(d / ds, 0, 1)
    # phone video keeps colour at half resolution (4:2:0): re-snap the colour key to luminance edges
    a = np.clip(guided(cv2, Ic, a.astype(np.float32), max(1, int(2 * scale)), 1e-4), 0, 1)
    a = np.clip((a - 0.08) / 0.84, 0, 1)                                       # black / white clip
    a = a * cv2.GaussianBlur(gc.astype(np.float32), (0, 0), 6 * scale)        # garbage mask
    core = cv2.erode((mc > 200).astype(np.uint8), _ell(cv2, 21 * scale)).astype(np.float32)
    a = np.maximum(a, cv2.GaussianBlur(core, (0, 0), 3 * scale))               # dark clothes reflecting green
    n, lab, stats, _ = cv2.connectedComponentsWithStats((a > 0.5).astype(np.uint8), 8)
    if n > 2:   # specks: tracking marks, wrinkles
        keep = np.zeros(n, bool)
        keep[1:] = stats[1:, cv2.CC_STAT_AREA] > 1500 * scale * scale
        a = np.where((lab > 0) & ~keep[lab], 0, a)
    band = (a > 0.01) & (a < 0.99)
    if st.prev_a is not None:   # edge flicker: blend with the last frame where the picture is still
        still = cv2.GaussianBlur(np.abs(fc - st.prev_f[sl]).mean(2), (0, 0), 2 * scale) < 6
        a = np.where(band & still, 0.5 * a + 0.5 * st.prev_a[sl], a)
    full_a = np.zeros((H, W), np.float32)
    full_a[sl] = a
    st.prev_a, st.prev_f = full_a, f
    # unmix the screen out of edge pixels, then despill (mean of R and B near the edge: dark hair stays neutral)
    Fg = np.clip((fc - (1 - a)[..., None] * S) / np.maximum(a, 0.15)[..., None], 0, 255)
    Fg = np.where(band[..., None], Fg, fc)
    near = cv2.dilate(band.astype(np.uint8), _ell(cv2, 31 * scale)) > 0
    r, g, b = Fg[..., 0], Fg[..., 1], Fg[..., 2]
    g2 = np.where(near, np.minimum(g, (r + b) / 2), np.minimum(g, np.maximum(r, b)))
    lost = (g - g2) * 0.35
    out[sl] = np.dstack([np.clip(np.dstack([r + lost, g2 + lost, b + lost]), 0, 255), a * 255]).astype(np.uint8)
    return out


class Ibk(Engine):
    id, capability, modes, feature = "ibk", "key", ("chroma",), "ai_key"

    def available(self, ctx: Ctx) -> tuple[bool, str | EngineError]:
        ok, why = _ai_key_ready(ctx)
        if not ok:
            return ok, why
        why = vision.unavailable()
        return (False, EngineError("unavailable", why)) if why else (True, "")

    def run(self, job: dict, ctx: Ctx) -> dict:
        import cv2
        import numpy as np
        W, H = job["width"], job["height"]
        screen = job.get("screen")
        st = IbkState(_hex_rgb(screen) if isinstance(screen, str) and screen.startswith("#") else (0x1D, 0x75, 0x4E))
        src = constant_rate(job["src"], job["fps"], Path(job["out"]).parent)
        rd, wr = _reader(src, W, H), _writer(job["out"], W, H, job["fps"])
        n = 0
        try:
            for (person,) in vision.masks(src, W, H, "person"):
                buf = rd.stdout.read(W * H * 3)
                if len(buf) < W * H * 3:
                    break
                fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
                wr.stdin.write(ibk_frame(fr, person, st, cv2, np, W / 720).tobytes())
                n += 1
        except RuntimeError as e:
            raise EngineError("failed", str(e)) from e
        finally:
            wr.stdin.close()
            wr.wait()
            rd.stdout.close()
            rd.wait()
            if src != job["src"]:
                Path(src).unlink(missing_ok=True)
        if n == 0 or wr.returncode != 0:
            raise EngineError("failed", "ibk produced no frames")
        return {"out": job["out"], "frames": n}


# --- plain background (no screen) -----------------------------------------------------------------------------

class MatteState:
    def __init__(self):
        self.prev = None
        self.prev_f = None


def refine_matte(f8, m, st: MatteState, cv2, np, scale: float = 1.0, allow=None):
    """AI matte (HxW uint8) -> RGBA frame. `allow` (HxW uint8, optional): where the subject may be (person +
    held objects); a region the AI picked up elsewhere (a toy on a shelf) is dropped. Guided filter against the
    picture keeps soft hair; where the picture is still, the matte is blended with the last frame (no flicker)."""
    f = f8.astype(np.float32)
    I = cv2.cvtColor(f8, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    a = m.astype(np.float32) / 255
    if allow is not None:
        region = cv2.dilate((allow > 100).astype(np.uint8), _ell(cv2, 15 * scale)).astype(np.float32)
        a = a * cv2.GaussianBlur(region, (0, 0), 3 * scale)
    a = np.clip(guided(cv2, I, a, max(2, int(6 * scale)), 2e-3), 0, 1)
    a = np.clip((a - 0.05) / 0.9, 0, 1)
    if st.prev is not None:
        still = cv2.GaussianBlur(np.abs(f - st.prev_f).mean(2), (0, 0), 3 * scale) < 5
        a = np.where(still, 0.6 * a + 0.4 * st.prev, a)
    st.prev, st.prev_f = a, f
    return np.dstack([f8, (a * 255).astype(np.uint8)])


def largest_region(cv2, np, mask):
    """Keep the largest region of a binary mask (a stray blob in the first frame would be tracked all clip)."""
    m = (mask > 128).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    if n > 2:
        m = (lab == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))).astype(np.uint8)
    return m * 255


def _work_size(W: int, H: int) -> tuple[int, int]:
    s = min(1.0, WORK_SHORT_SIDE / min(W, H))
    return int(W * s) // 2 * 2, int(H * s) // 2 * 2


def _refine_stream(job: dict, mattes, allows=None) -> int:
    """Write the RGBA result of the source + matte stream (mattes yield HxW uint8 at any size)."""
    import cv2
    import numpy as np
    W, H = job["width"], job["height"]
    rd, wr = _reader(job["src"], W, H), _writer(job["out"], W, H, job["fps"])
    st, n = MatteState(), 0
    allows = allows if allows is not None else iter(lambda: None, 0)
    try:
        for m, allow in zip(mattes, allows):
            buf = rd.stdout.read(W * H * 3)
            if len(buf) < W * H * 3:
                break
            fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
            if m.shape != (H, W):
                m = cv2.resize(m, (W, H), interpolation=cv2.INTER_LINEAR)
            if allow is not None and allow.shape != (H, W):
                allow = cv2.resize(allow, (W, H), interpolation=cv2.INTER_NEAREST)
            wr.stdin.write(refine_matte(fr, m, st, cv2, np, W / 720, allow).tobytes())
            n += 1
    finally:
        wr.stdin.close()
        wr.wait()
        rd.stdout.close()
        rd.wait()
    if n == 0 or wr.returncode != 0:
        raise EngineError("failed", "no frames written")
    return n


def _gray_frames(path: Path, W: int, H: int):
    import numpy as np
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={W}:{H}", "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        while True:
            buf = p.stdout.read(W * H)
            if len(buf) < W * H:
                break
            yield np.frombuffer(buf, np.uint8).reshape(H, W)
    finally:
        p.stdout.close()
        p.wait()


class MatteEngine(Engine):
    capability, modes, feature = "key", ("matte",), "ai_key"


class VisionMatte(MatteEngine):
    id = "vision"

    def available(self, ctx: Ctx) -> tuple[bool, str | EngineError]:
        ok, why = _ai_key_ready(ctx)
        if not ok:
            return ok, why
        why = vision.unavailable()
        return (False, EngineError("unavailable", why)) if why else (True, "")

    def run(self, job: dict, ctx: Ctx) -> dict:
        w, h = _work_size(job["width"], job["height"])
        src = constant_rate(job["src"], job["fps"], Path(job["out"]).parent)
        try:
            n = _refine_stream({**job, "src": src}, (p for (p,) in vision.masks(src, w, h, "person")))
        except RuntimeError as e:
            raise EngineError("failed", str(e)) from e
        finally:
            if src != job["src"]:
                Path(src).unlink(missing_ok=True)
        ctx.notes.append("key: background removed with the Apple Vision person mask; objects the person holds "
                         "may be cut away")
        return {"out": job["out"], "frames": n}


class HfMatte(MatteEngine):
    id = "hfmatte"

    def available(self, ctx: Ctx) -> tuple[bool, str | EngineError]:
        ok, why = _ai_key_ready(ctx)
        if not ok:
            return ok, why
        if not ctx.env.get("node"):
            return False, EngineError("missing_tool", "node >= 22 missing (needed for the AI matte)")
        return True, ""

    def run(self, job: dict, ctx: Ctx) -> dict:
        from nve.env import npx
        out = Path(job["out"])
        matte = out.with_name(out.stem + "_matte.webm")
        r = npx(ctx.env["node"], ["remove-background", str(Path(job["src"]).resolve()), "-o", str(matte.resolve()),
                                  "--quality", "balanced"], timeout=7200)
        if r.returncode != 0 or not matte.exists():
            raise EngineError("failed", "AI matte failed: " + (r.stderr or r.stdout or "")[-300:])
        w, h = _work_size(job["width"], job["height"])
        alpha = matte.with_name(matte.stem + "_a.mkv")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-c:v", "libvpx-vp9", "-i", str(matte), "-vf",
                        f"alphaextract,scale={w}:{h},format=gray", "-c:v", "ffv1", str(alpha)], check=True)
        return {"out": job["out"], "frames": _refine_stream(job, _gray_frames(alpha, w, h))}


class MatAnyone2(MatteEngine):
    id = "matanyone2"

    def available(self, ctx: Ctx) -> tuple[bool, str | EngineError]:
        ok, why = _ai_key_ready(ctx)
        if not ok:
            return ok, why
        why = vision.unavailable()   # the first-frame mask and the per-frame limit come from Apple Vision
        if why:
            return False, EngineError("unavailable", why)
        if not _venv_python().exists() and os.environ.get("NVE_NO_PIP") == "1":
            return False, EngineError("missing_tool", "MatAnyone 2 is not installed")
        return True, ""

    def run(self, job: dict, ctx: Ctx) -> dict:
        import cv2
        import numpy as np
        py = _ensure_venv()
        w, h = _work_size(job["width"], job["height"])
        out = Path(job["out"])
        with tempfile.TemporaryDirectory(prefix="nve-matte-", dir=out.parent) as td:
            tmp = Path(td)
            job = {**job, "src": constant_rate(job["src"], job["fps"], tmp)}
            # 1. Apple Vision: person (first-frame mask) and person + held objects (per-frame limit)
            allow_path = tmp / "allow.mkv"
            wa = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}",
                                   "-r", str(job["fps"]), "-i", "-", "-c:v", "ffv1", str(allow_path)], stdin=subprocess.PIPE)
            first = None
            try:
                for person, inst in vision.masks(job["src"], w, h, "both"):
                    if first is None:
                        first = largest_region(cv2, np, person)
                    wa.stdin.write(np.maximum(person, inst).tobytes())
            except RuntimeError as e:
                raise EngineError("failed", str(e)) from e
            finally:
                wa.stdin.close()
                wa.wait()
            if first is None or not first.any():
                raise EngineError("failed", "no person found in the first frame")
            cv2.imwrite(str(tmp / "first.png"), first)
            # 2. MatAnyone 2 in its own venv
            req = {"src": str(Path(job["src"]).resolve()), "mask": str(tmp / "first.png"), "out": str(tmp / "alpha.mkv"),
                   "width": w, "height": h, "fps": job["fps"]}
            (tmp / "req.json").write_text(json.dumps(req))
            r = subprocess.run([str(py), "-I", str(MATTE_WORKER), str(tmp / "req.json")], capture_output=True, text=True,
                               timeout=4 * 3600)
            if r.returncode != 0 or not (tmp / "alpha.mkv").exists():
                raise EngineError("failed", "MatAnyone 2 failed: " + (r.stderr or r.stdout or "")[-300:])
            # 3. limit to person + held objects, refine at full size
            n = _refine_stream(job, _gray_frames(tmp / "alpha.mkv", w, h), _gray_frames(allow_path, w, h))
        return {"out": job["out"], "frames": n}


def _venv_python() -> Path:
    return MATTE_VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _ensure_venv() -> Path:
    """The MatAnyone 2 venv; created on first use (a few minutes, ~0.9 GB; the 135 MB model comes from Hugging
    Face on the first run). Its dependencies never touch nve's."""
    py = _venv_python()
    if py.exists() and subprocess.run([str(py), "-c", "import matanyone2"], capture_output=True).returncode == 0:
        return py
    if os.environ.get("NVE_NO_PIP") == "1":
        raise EngineError("missing_tool", "MatAnyone 2 is not installed")
    log("installing MatAnyone 2 (first use, a few minutes)")
    if not py.exists():
        subprocess.run([sys.executable, "-m", "venv", str(MATTE_VENV)], check=True, capture_output=True)
    pip = [str(py), "-m", "pip", "install", "-q"]
    for args in (["--upgrade", "pip"], MATTE_DEPS, ["--no-deps", "--no-build-isolation", MATANYONE2]):
        r = subprocess.run(pip + args, capture_output=True, text=True)
        if r.returncode != 0:
            raise EngineError("missing_tool", "installing MatAnyone 2 failed: " + (r.stderr or r.stdout)[-300:])
    return py


ENGINES = [Ibk, MatAnyone2, VisionMatte, HfMatte]
