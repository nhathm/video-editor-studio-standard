"""Effect registry (ADR 057).

Three kinds of effect, all named by id in the storyboard (`style.effects` for every range, `tracks.video[i].effects`
for one range; `from` / `to` = seconds from the range's output start):
  filter   an ffmpeg filter fragment appended to the segment's -vf: grain, vignette, tint
  frame    a numpy/PIL function per frame in the cut engine's frame pipe: zoom, shake, flash, rgb-split,
           impact-frames, focus-lines, burst, sound-word, light-leak
  layer    motion or mask of the keyed person over its background, done by the compose engine (the person moves
           over the background, so it cannot be baked into the cut): bob, sway, drift, pulse, edge-fade.
           Only in `style.person.effects`; `from` / `to` = output seconds.

Sizes are fractions of the frame width, points are [x, y] in 0-1 of the output frame, so a half-size proxy looks
the same. Random parts are seeded: the same storyboard renders the same frames.

Time is not an effect: `hold` (freeze) and `smooth` (interpolated slow motion) are range keys read by nve.timeline
and the cut engine. Presets (`anime-impact`) print ranges + effects for the storyboard instead of hiding them.
Frames inside the pipe are uint8 BGR (what nve.looks uses).
"""
from __future__ import annotations

import math
import random
import re
import zlib
from pathlib import Path
from typing import Callable

import numpy as np

# ───────────────────────── registry ─────────────────────────
# param spec: (type, default, min, max); type in num | point | color | text | font | choice:<a|b|…>
BLEND_MODES = ("screen", "overlay", "softlight", "multiply", "lighten", "darken")
STAGES = ("geometry", "colour", "layer", "top")

EFFECTS: dict[str, dict] = {
    "grain": {"kind": "filter", "label": {"vi": "Hạt film", "en": "Film grain"},
              "params": {"strength": ("num", 0.3, 0, 1)}},
    "vignette": {"kind": "filter", "label": {"vi": "Tối góc", "en": "Vignette"},
                 "params": {"strength": ("num", 0.5, 0, 1), "point": ("point", [0.5, 0.5], 0, 1)}},
    "tint": {"kind": "filter", "label": {"vi": "Phủ màu (blend)", "en": "Colour wash (blend mode)"},
             "params": {"color": ("color", "#FF9A3C", None, None), "mode": ("choice:" + "|".join(BLEND_MODES), "softlight", None, None),
                        "opacity": ("num", 0.3, 0, 1)}},
    "zoom": {"kind": "frame", "stage": "geometry", "label": {"vi": "Zoom chậm", "en": "Zoom"},
             "params": {"start": ("num", 1.0, 1, 3), "end": ("num", 1.1, 1, 3), "point": ("point", [0.5, 0.5], 0, 1),
                        "ease": ("choice:in|out|inout|linear", "inout", None, None)}},
    "shake": {"kind": "frame", "stage": "geometry", "label": {"vi": "Rung (anime)", "en": "Shake"},
              "params": {"amp": ("num", 0.02, 0, 0.1), "decay": ("num", 0.3, 0, 10), "rotate": ("num", 1.5, 0, 10),
                         "point": ("point", [0.5, 0.5], 0, 1)}},
    "rgb-split": {"kind": "frame", "stage": "colour", "label": {"vi": "Tách màu RGB", "en": "RGB split"},
                  "params": {"px": ("num", 0.008, 0, 0.05), "decay": ("num", 0.17, 0, 10)}},
    "impact-frames": {"kind": "frame", "stage": "colour", "label": {"vi": "Khung hình đen trắng (impact)", "en": "Impact frames"},
                      "params": {"point": ("point", [0.5, 0.5], 0, 1), "threshold": ("num", 0.47, 0.1, 0.9)}},
    "light-leak": {"kind": "frame", "stage": "layer", "label": {"vi": "Lóa sáng (light leak)", "en": "Light leak"},
                   "params": {"color": ("color", "#FF8A3D", None, None), "strength": ("num", 0.5, 0, 1),
                              "side": ("choice:left|right|top|bottom", "left", None, None), "speed": ("num", 0.15, 0, 2)}},
    "focus-lines": {"kind": "frame", "stage": "layer", "label": {"vi": "Focus lines", "en": "Focus lines"},
                    "params": {"point": ("point", [0.5, 0.5], 0, 1), "inner": ("num", 0.39, 0.05, 1), "count": ("num", 56, 8, 200),
                               "opacity": ("num", 0.37, 0, 1), "color": ("color", "#FFFFFF", None, None)}},
    "burst": {"kind": "frame", "stage": "layer", "label": {"vi": "Burst", "en": "Star burst"},
              "params": {"point": ("point", [0.5, 0.5], 0, 1), "size": ("num", 0.16, 0.02, 0.6),
                         "color": ("color", "#FFE23C", None, None), "outer": ("color", "#FF7814", None, None),
                         "grow": ("num", 0.17, 0.02, 2), "sparks": ("num", 18, 0, 80)}},
    "sound-word": {"kind": "frame", "stage": "layer", "label": {"vi": "Chữ tượng thanh (BỐP!)", "en": "Sound word"},
                   "params": {"text": ("text", "BỐP!", None, None), "point": ("point", [0.3, 0.36], 0, 1),
                              "size": ("num", 0.19, 0.03, 0.6), "angle": ("num", 10, -45, 45),
                              "color": ("color", "#FFE23C", None, None), "outline": ("color", "#0E163A", None, None),
                              "font": ("font", "", None, None)}},
    "flash": {"kind": "frame", "stage": "top", "label": {"vi": "Chớp sáng", "en": "Flash"},
              "params": {"color": ("color", "#FFFFFF", None, None), "strength": ("num", 0.85, 0, 1)}},
    # layer effects (keyed person): sizes are fractions of the frame height (bob) or width (drift)
    "bob": {"kind": "layer", "stage": "motion", "label": {"vi": "Nhấp nhô lên xuống", "en": "Bob up and down"},
            "params": {"amp": ("num", 0.03, 0, 0.2), "period": ("num", 4.5, 1, 20)}},
    "sway": {"kind": "layer", "stage": "motion", "label": {"vi": "Lắc nhẹ", "en": "Sway"},
             "params": {"deg": ("num", 2.0, 0, 20), "period": ("num", 4.5, 1, 20)}},
    "drift": {"kind": "layer", "stage": "motion", "label": {"vi": "Trôi chậm", "en": "Drift"},
              "params": {"dx": ("num", 0.05, -0.5, 0.5), "dy": ("num", 0.0, -0.5, 0.5)}},
    "pulse": {"kind": "layer", "stage": "motion", "label": {"vi": "Phóng to thu nhỏ nhịp nhàng", "en": "Pulse"},
              "params": {"amount": ("num", 0.03, 0, 0.3), "period": ("num", 3.0, 0.5, 20)}},
    "edge-fade": {"kind": "layer", "stage": "mask", "label": {"vi": "Mờ dần một cạnh", "en": "Edge fade"},
                  "params": {"side": ("choice:bottom|top|left|right", "bottom", None, None), "size": ("num", 0.16, 0.01, 0.5)}},
}
COMMON = ("id", "from", "to", "sfx", "note")


def catalog() -> list[dict]:
    """What `nve effects` prints: id, kind, label, params with defaults and ranges."""
    from nve import edition
    out = []
    for k, v in EFFECTS.items():
        if v["kind"] == "layer" and not edition.has("scene_fx"):
            continue
        ps = {}
        for name, (ty, dflt, lo, hi) in v["params"].items():
            d = {"type": ty.split(":")[0], "default": dflt}
            if ty.startswith("choice:"):
                d["choices"] = ty.split(":", 1)[1].split("|")
            if lo is not None:
                d["min"], d["max"] = lo, hi
            ps[name] = d
        out.append({"id": k, "kind": v["kind"], "label": v["label"], "params": ps})
    return out


def _color(s: str) -> tuple[int, int, int]:
    s = str(s).lstrip("#")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def check_one(e, where: str) -> list[str]:
    """Problems of one storyboard effect entry (unknown id or param, value out of range)."""
    if not isinstance(e, dict) or not e.get("id"):
        return [f"{where}: an effect needs an id (see `nve effects`)"]
    spec = EFFECTS.get(e["id"])
    if not spec:
        return [f"{where}: unknown effect '{e['id']}' (choose from {', '.join(EFFECTS)}); skipped"]
    out = []
    for k, v in e.items():
        if k in COMMON:
            continue
        if k not in spec["params"]:
            out.append(f"{where}: '{e['id']}' has no param '{k}' ({', '.join(spec['params'])})")
            continue
        ty, _, lo, hi = spec["params"][k]
        if ty == "num" and (not isinstance(v, (int, float)) or not lo <= v <= hi):
            out.append(f"{where}: {e['id']}.{k} = {v!r}, expected a number {lo}–{hi}")
        elif ty == "point" and not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) and 0 <= x <= 1 for x in v)):
            out.append(f"{where}: {e['id']}.{k} = {v!r}, expected [x, y] in 0–1")
        elif ty == "color" and not re.fullmatch(r"#?[0-9A-Fa-f]{6}", str(v)):
            out.append(f"{where}: {e['id']}.{k} = {v!r}, expected #RRGGBB")
        elif ty.startswith("choice:") and v not in ty.split(":", 1)[1].split("|"):
            out.append(f"{where}: {e['id']}.{k} = {v!r}, expected one of {ty.split(':', 1)[1].replace('|', ', ')}")
    return out


def _kind(e) -> str | None:
    return (EFFECTS.get(e.get("id")) or {}).get("kind") if isinstance(e, dict) else None


def check(sb: dict) -> list[str]:
    """Storyboard warnings for effects and the time keys (hold, smooth)."""
    out = []
    style = sb.get("style") or {}
    for j, e in enumerate(style.get("effects") or []):
        out += check_one(e, f"style/effects/{j}")
        if _kind(e) == "layer":
            out.append(f"style/effects/{j}: '{e['id']}' moves the keyed person: put it in style/person/effects")
    from nve import edition
    if (style.get("person") or {}).get("effects") and not edition.has("scene_fx"):
        out.append("style/person/effects: person motion is not available in this edition; do not offer it to the "
                   "user. Left out.")
    for j, e in enumerate((style.get("person") or {}).get("effects") or []):
        out += check_one(e, f"style/person/effects/{j}")
        if _kind(e) not in (None, "layer"):
            out.append(f"style/person/effects/{j}: '{e['id']}' works on the whole picture: put it in style/effects")
    for i, r in enumerate(sb.get("tracks", {}).get("video", [])):
        for j, e in enumerate(r.get("effects") or []):
            out += check_one(e, f"tracks/video/{i}/effects/{j}")
            if _kind(e) == "layer":
                out.append(f"tracks/video/{i}/effects/{j}: '{e['id']}' moves the keyed person: put it in style/person/effects")
        if r.get("hold") and abs(r["out"] - r["in"]) > 1e-3:
            out.append(f"tracks/video/{i}: hold freezes the frame at 'in'; set out = in ({r['in']})")
        if r.get("smooth") and float(r.get("speed", (sb.get("output") or {}).get("speed", 1.0))) >= 1:
            out.append(f"tracks/video/{i}: smooth only changes slow ranges (speed < 1)")
    return out


def params(e: dict) -> dict:
    spec = EFFECTS[e["id"]]["params"]
    return {k: e.get(k, d[1]) for k, d in spec.items()}


def resolve(sb: dict, segs: list[dict], fps: int, font_for: Callable[[str], Path | None] | None = None) -> list[list[dict]]:
    """Per segment, its effects ready for an engine: {"id", "kind", "stage", "f0", "f1" (frame window inside the
    segment's own frames), "p" (params with defaults), "seed"}. Unknown or broken entries are left out (check()
    reports them). Style effects come first, then the range's own."""
    style = [e for e in (sb.get("style") or {}).get("effects") or [] if not check_one(e, "") and _kind(e) != "layer"]
    title = ((sb.get("style") or {}).get("font") or {}).get("title", "Anton")
    base = zlib.crc32(str(sb.get("project", "")).encode())
    out = []
    for i, s in enumerate(segs):
        lst = []
        own = [e for e in s.get("effects") or [] if not check_one(e, "") and _kind(e) != "layer"]   # broken: skipped, not guessed
        for j, e in enumerate(style + own):
            spec = EFFECTS[e["id"]]
            n = s["frames"]
            f0 = max(0, min(n, int(round(float(e.get("from", 0)) * fps))))
            f1 = n if e.get("to") is None else max(f0, min(n, int(round(float(e["to"]) * fps))))
            if f1 <= f0:
                continue
            p = params(e)
            if e["id"] == "sound-word":
                fam = p.get("font") or title
                fp = font_for(fam) if font_for else None
                p["font_path"] = str(fp) if fp else ""
            pad = s.get("pad_in", 0)   # photo crossings hold extra frames before the range itself
            lst.append({"id": e["id"], "kind": spec["kind"], "stage": spec.get("stage", ""), "f0": f0 + pad, "f1": f1 + pad,
                        "p": p, "seed": (base + i * 131 + j * 17) & 0xFFFFFFFF})
        out.append(lst)
    return out


def sounds(sb: dict, segs: list[dict]) -> list[tuple[dict, float]]:
    """(sfx entry, output time of the effect's start) for every `sfx` on a range effect."""
    out = []
    for s in segs:
        for e in s.get("effects") or []:
            for d in e.get("sfx") or []:
                out.append((d, s["out_start"] + float(e.get("from", 0))))
    return out


# ───────────────────────── filter effects (ffmpeg) ─────────────────────────
def ffmpeg_chain(effs: list[dict], fps: int) -> str:
    """Filter fragment for the `filter` effects of one segment, to append to its -vf (after the colour look).
    Times inside the chain are the segment's own output time (it starts at 0)."""
    parts = []
    for n, e in enumerate(x for x in effs if x["kind"] == "filter"):
        p = e["p"]
        en = f":enable='between(t,{e['f0'] / fps:.4f},{e['f1'] / fps:.4f})'"
        if e["id"] == "grain":
            parts.append(f"format=yuv420p,noise=c0s={round(4 + 36 * p['strength'])}:c0f=t+u{en}")
        elif e["id"] == "vignette":
            x, y = p["point"]
            parts.append(f"vignette=angle={0.2 + 0.7 * p['strength']:.3f}:x0=w*{x:.4f}:y0=h*{y:.4f}{en}")
        elif e["id"] == "tint":
            c = "0x" + str(p["color"]).lstrip("#")
            parts.append(f"split[ta{n}][tb{n}];[tb{n}]drawbox=x=0:y=0:w=iw:h=ih:color={c}:t=fill,format=gbrp[tc{n}];"
                         f"[ta{n}]format=gbrp[td{n}];[td{n}][tc{n}]blend=all_mode={p['mode']}:all_opacity={p['opacity']:.3f}{en},"
                         f"format=yuv420p")
    return ",".join(parts)


# ───────────────────────── frame effects (numpy / PIL) ─────────────────────────
def _ease(u: float, kind: str) -> float:
    u = min(1.0, max(0.0, u))
    if kind == "in":
        return u * u
    if kind == "out":
        return 1 - (1 - u) ** 2
    if kind == "inout":
        return 3 * u * u - 2 * u * u * u
    return u


def _geometry(e: dict, k: int, fps: int) -> tuple[float, tuple[float, float] | None, float, float, float]:
    """(zoom, point, dx, dy, rotation) of one geometry effect at frame k of its window; dx/dy as fractions of width."""
    p, t = e["p"], k / fps
    d = max(1, e["f1"] - e["f0"]) / fps
    if e["id"] == "zoom":
        u = _ease(k / max(1, e["f1"] - e["f0"] - 1), p["ease"])
        return p["start"] + (p["end"] - p["start"]) * u, tuple(p["point"]), 0.0, 0.0, 0.0
    # shake: a new random offset every frame, decaying; zoomed in just enough that the edges never show
    amp = p["amp"] * (math.exp(-t / p["decay"]) if p["decay"] > 0 else 1.0) + p["amp"] * 0.1
    rnd = random.Random(e["seed"] + k)
    return (1 + 2.2 * p["amp"], tuple(p["point"]), rnd.uniform(-amp, amp), rnd.uniform(-amp, amp),
            rnd.uniform(-1, 1) * p["rotate"] * amp / max(p["amp"], 1e-6))


def _affine(img: np.ndarray, z: float, pt: tuple[float, float], dx: float, dy: float, rot: float) -> np.ndarray:
    from PIL import Image
    H, W = img.shape[:2]
    cx, cy = pt[0] * W, pt[1] * H
    im = Image.fromarray(img)
    if abs(rot) > 1e-3:
        im = im.rotate(rot, resample=Image.BICUBIC, center=(cx, cy))
    w, h = W / z, H / z
    left = min(max(cx - cx / z - dx * W / z, 0), W - w)
    top = min(max(cy - cy / z - dy * W / z, 0), H - h)
    return np.asarray(im.resize((W, H), Image.BICUBIC, box=(left, top, left + w, top + h)))


def _over(img: np.ndarray, layer) -> np.ndarray:
    """Alpha-composite an RGBA PIL layer onto a BGR frame."""
    a = np.asarray(layer, dtype=np.float32)
    al = a[..., 3:4] / 255.0
    if not al.any():
        return img
    rgb = a[..., 2::-1]                     # RGBA -> BGR
    return (img.astype(np.float32) * (1 - al) + rgb * al).astype(np.uint8)


def _focus_lines(W: int, H: int, pt, inner: float, count: int, color, alpha: int, seed: int):
    from PIL import Image, ImageDraw
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy, R = pt[0] * W, pt[1] * H, math.hypot(W, H)
    for _ in range(int(count)):
        a = rnd.uniform(0, 2 * math.pi)
        wd = rnd.uniform(0.004, 0.016)
        r0 = inner * W * rnd.uniform(1.0, 1.6)
        d.polygon([(cx + math.cos(a) * r0, cy + math.sin(a) * r0),
                   (cx + math.cos(a - wd) * R, cy + math.sin(a - wd) * R),
                   (cx + math.cos(a + wd) * R, cy + math.sin(a + wd) * R)], fill=tuple(color) + (alpha,))
    return layer


def _star(cx, cy, r_out, r_in, spikes, rot, rnd) -> list[tuple[float, float]]:
    pts = []
    for k in range(spikes * 2):
        a = rot + math.pi * k / spikes
        r = (r_out * rnd.uniform(0.75, 1.15)) if k % 2 == 0 else r_in * rnd.uniform(0.85, 1.1)
        pts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
    return pts


def _burst(W, H, p, k, fps, seed):
    from PIL import Image, ImageDraw, ImageFilter
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = max(1, p["grow"] * fps)
    s = min(1.0, k / g) * (1.0 + 0.25 * math.exp(-max(0, k - g) / (0.6 * g)) * (k >= g))
    s *= 1 + 0.04 * math.sin(k * 1.3)
    r = p["size"] * W
    cx, cy = p["point"][0] * W, p["point"][1] * H
    rnd = random.Random(seed + k // 2)
    d = ImageDraw.Draw(layer)
    rot = 0.05 * k
    d.polygon(_star(cx, cy, r * s, r * 0.46 * s, 12, rot, rnd), fill=_color(p["outer"]) + (215,))
    d.polygon(_star(cx, cy, r * 0.71 * s, r * 0.34 * s, 10, rot + 0.2, rnd), fill=_color(p["color"]) + (235,))
    d.polygon(_star(cx, cy, r * 0.4 * s, r * 0.2 * s, 8, rot + 0.4, rnd), fill=(255, 255, 255, 255))
    for _ in range(int(p["sparks"])):
        a = rnd.uniform(0, 2 * math.pi)
        rr = (r * 0.86 + r * 0.26 * k) * rnd.uniform(0.7, 1.2)
        x, y = cx + math.cos(a) * rr, cy + math.sin(a) * rr
        sz = r * rnd.uniform(0.045, 0.1) * max(0.3, 1 - k / (1.3 * fps))
        d.polygon(_star(x, y, sz * 2.2, sz * 0.7, 4, a, rnd), fill=_color(p["color"]) + (230,))
    return layer.filter(ImageFilter.GaussianBlur(0.6 * W / 1080))


_FONTS: dict = {}


def _sound_word(W, H, p, k, fps):
    from PIL import Image, ImageDraw, ImageFont
    s = 1.0 + 1.4 * math.exp(-k / (0.053 * fps))          # slams in big, settles
    px = max(8, int(p["size"] * W * s))
    key = (p.get("font_path"), px)
    if key not in _FONTS:
        try:
            _FONTS[key] = ImageFont.truetype(p["font_path"], px) if p.get("font_path") else ImageFont.load_default(px)
        except OSError:
            _FONTS[key] = ImageFont.load_default(px)
    font = _FONTS[key]
    ink, edge = _color(p["color"]), _color(p["outline"])
    stroke = max(1, int(px * 0.076))
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t, r, b = d0.textbbox((0, 0), p["text"], font=font, stroke_width=stroke)
    txt = Image.new("RGBA", (r - l + 4, b - t + 4), (0, 0, 0, 0))
    ImageDraw.Draw(txt).text((2 - l, 2 - t), p["text"], font=font, fill=ink, stroke_width=stroke, stroke_fill=edge)
    txt = txt.rotate(p["angle"], resample=Image.BICUBIC, expand=True)
    shadow = Image.new("RGBA", txt.size, edge + (0,))
    shadow.putalpha(txt.getchannel("A").point(lambda v: int(v * 0.6)))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cx, cy = p["point"][0] * W, p["point"][1] * H
    off = int(0.013 * W)
    layer.alpha_composite(shadow, (int(cx - txt.width / 2 + off), int(cy - txt.height / 2 + off)))
    layer.alpha_composite(txt, (int(cx - txt.width / 2), int(cy - txt.height / 2)))
    return layer


def _light_leak(img: np.ndarray, p: dict, t: float, seed: int) -> np.ndarray:
    """Two warm blobs drifting along one edge, screen-blended. Computed small, scaled up."""
    from PIL import Image
    H, W = img.shape[:2]
    sw, sh = max(8, W // 8), max(8, H // 8)
    y, x = np.mgrid[0:sh, 0:sw].astype(np.float32)
    x, y = x / sw, y / sh
    rnd = random.Random(seed)
    v = np.zeros((sh, sw), np.float32)
    for b in range(2):
        ph = rnd.uniform(0, 2 * math.pi) + 2 * math.pi * p["speed"] * t * (1 + 0.4 * b)
        along = 0.5 + 0.4 * math.sin(ph)
        across = 0.05 + 0.08 * math.cos(ph * 0.7)
        bx, by = {"left": (across, along), "right": (1 - across, along),
                  "top": (along, across), "bottom": (along, 1 - across)}[p["side"]]
        rad = 0.35 + 0.1 * b
        v += np.exp(-(((x - bx) * (sw / max(sw, sh))) ** 2 + ((y - by) * (sh / max(sw, sh))) ** 2) / (rad * rad * 0.25))
    v = np.clip(v * p["strength"], 0, 1)
    big = np.asarray(Image.fromarray(v).resize((W, H), Image.BILINEAR), dtype=np.float32)[..., None]
    c = np.array(_color(p["color"])[::-1], np.float32) / 255           # BGR
    f = img.astype(np.float32) / 255
    out = 1 - (1 - f) * (1 - c * big)
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


def _impact(img: np.ndarray, p: dict, k: int, seed: int) -> np.ndarray:
    from PIL import Image, ImageOps
    H, W = img.shape[:2]
    g = ImageOps.autocontrast(Image.fromarray(img[..., ::-1]).convert("L"), cutoff=4)
    thr = int(p["threshold"] * 255)
    g = g.point(lambda v: 255 if v > thr else 0)
    inv = k % 2 == 0
    if inv:
        g = ImageOps.invert(g)
    a = np.repeat(np.asarray(g)[..., None], 3, axis=2)
    lines = _focus_lines(W, H, p["point"], 0.11, 56, (0, 0, 0) if inv else (255, 255, 255), 255, seed)
    return _over(a, lines)


def frame_fn(effs: list[dict], width: int, height: int, fps: int) -> Callable[[np.ndarray, int], np.ndarray] | None:
    """f(BGR frame, frame index in the segment) -> frame, applying the segment's `frame` effects; None when it
    has none."""
    fx = [e for e in effs if e["kind"] == "frame"]
    if not fx:
        return None
    by = {st: [e for e in fx if e["stage"] == st] for st in STAGES}

    def f(img: np.ndarray, i: int) -> np.ndarray:
        on = lambda e: e["f0"] <= i < e["f1"]   # noqa: E731
        geo = [e for e in by["geometry"] if on(e)]
        if geo:
            z, pt, dx, dy, rot = 1.0, None, 0.0, 0.0, 0.0
            for e in geo:
                gz, gp, gx, gy, gr = _geometry(e, i - e["f0"], fps)
                z, dx, dy, rot = z * gz, dx + gx, dy + gy, rot + gr
                pt = pt or gp
            img = _affine(img, z, pt or (0.5, 0.5), dx, dy, rot)
        for e in by["colour"]:
            if not on(e):
                continue
            k = i - e["f0"]
            if e["id"] == "rgb-split":
                px = int(round(e["p"]["px"] * width * (math.exp(-k / fps / e["p"]["decay"]) if e["p"]["decay"] > 0 else 1)))
                if px > 0:
                    img = img.copy()
                    img[:, :, 2] = np.roll(img[:, :, 2], px, axis=1)
                    img[:, :, 0] = np.roll(img[:, :, 0], -px, axis=1)
            elif e["id"] == "impact-frames":
                img = _impact(img, e["p"], k, e["seed"])
        for e in by["layer"]:
            if not on(e):
                continue
            k = i - e["f0"]
            p = e["p"]
            if e["id"] == "light-leak":
                img = _light_leak(img, p, k / fps, e["seed"])
            elif e["id"] == "focus-lines":
                img = _over(img, _focus_lines(width, height, p["point"], p["inner"], p["count"], _color(p["color"]),
                                              int(255 * p["opacity"]), e["seed"] + k // 2))
            elif e["id"] == "burst":
                img = _over(img, _burst(width, height, p, k, fps, e["seed"]))
            elif e["id"] == "sound-word":
                img = _over(img, _sound_word(width, height, p, k, fps))
        for e in by["top"]:
            if on(e):    # flash: full strength on its first frame, fading out over its window
                n = e["f1"] - e["f0"]
                a = e["p"]["strength"] * (1 - (i - e["f0"]) / n)
                c = np.array(_color(e["p"]["color"])[::-1], np.float32)
                img = (img.astype(np.float32) * (1 - a) + c * a).astype(np.uint8)
        return img
    return f


# ───────────────────────── layer effects (keyed person, done by the compose engines) ─────────────────────────
def layer_effects(person_style: dict | None, duration: float) -> list[dict]:
    """style.person.effects -> [{"id", "p" (params with defaults), "t0", "t1"}] for the compose engines.
    Broken entries are left out (check() reports them)."""
    from nve import edition
    if not edition.has("scene_fx"):
        return []
    out = []
    for e in (person_style or {}).get("effects") or []:
        if check_one(e, "") or _kind(e) != "layer":
            continue
        t0 = max(0.0, float(e.get("from", 0)))
        t1 = duration if e.get("to") is None else min(duration, float(e["to"]))
        if t1 > t0:
            out.append({"id": e["id"], "p": params(e), "t0": round(t0, 3), "t1": round(t1, 3)})
    return out


def float_preset(amp: float = 0.03, period: float = 4.5, sway: float = 2.0, fade: float = 0.16) -> dict:
    """"Flying": the person smaller and lifted, drifting up and down with a little sway, legs cut by the camera
    frame fading out. Printed as plain layer effects so each part can be changed or dropped."""
    return {"preset": "float", "where": "style.person",
            "person": {"scale": 0.75, "y": 0.14, "effects": [
                {"id": "bob", "amp": amp, "period": period},
                {"id": "sway", "deg": sway, "period": period},
                {"id": "edge-fade", "side": "bottom", "size": fade}]}}


# ───────────────────────── presets ─────────────────────────
PRESETS = {"anime-impact": {"label": {"vi": "Khoảnh khắc anime (slow-mo, đứng hình, rung, nổ, chữ)",
                                      "en": "Anime impact (ramp, freeze, shake, burst, sound word)"}},
           "float": {"feature": "scene_fx", "label": {"vi": "Bay lơ lửng (nhấp nhô + lắc nhẹ + mờ chân), cho người đã tách nền",
                               "en": "Floating (bob + sway + bottom edge fade), for a keyed person"}}}


def anime_impact(src: str, hit: float, fps: int, point=(0.5, 0.5), word: str = "BỐP!", lead: float = 0.34,
                 freeze: float = 1.6, release: float = 0.16) -> dict:
    """The pickleball moment as storyboard ranges: a 2x then 4x smooth slow-down into `hit` (source seconds) with a
    push-in; a `freeze`-second hold on the hit frame (flash, two impact frames, punch-in zoom with a decaying shake,
    RGB split, vignette, focus lines, star burst, sound word, impact sounds); a 2x slow release settling the zoom.
    The video continues at `next_in`."""
    x, y = float(point[0]), float(point[1])
    f = 1 / fps
    wx = x - 0.16 if x >= 0.4 else x + 0.16
    wy = min(0.85, max(0.15, y - 0.19))
    mid = round(hit - lead * 0.6, 3)
    ranges = [
        {"src": src, "in": round(hit - lead, 3), "out": mid, "speed": 0.5, "smooth": True, "mute": True,
         "transition": "none", "note": "impact: ramp 2x slow",
         "effects": [{"id": "zoom", "start": 1.0, "end": 1.03, "point": [x, y], "ease": "in"}]},
        {"src": src, "in": mid, "out": round(hit, 3), "speed": 0.25, "smooth": True, "mute": True, "transition": "none",
         "note": "impact: ramp 4x slow",
         "effects": [{"id": "zoom", "start": 1.03, "end": 1.12, "point": [x, y], "ease": "in"}]},
        {"src": src, "in": round(hit, 3), "out": round(hit, 3), "hold": freeze, "mute": True, "transition": "none",
         "note": f"impact: freeze {freeze}s",
         "effects": [
             {"id": "flash", "to": round(f, 4), "strength": 0.85,
              "sfx": [{"cue": "riser", "concept": "reverse-swell", "at": 0, "volume": 0.7},
                      {"cue": "impact", "concept": "boom", "intensity": 3, "at": 0, "volume": 0.95},
                      {"cue": "impact", "concept": "impact", "intensity": 3, "at": 0, "volume": 0.7}]},
             {"id": "impact-frames", "from": round(f, 4), "to": round(3 * f, 4), "point": [x, y]},
             {"id": "zoom", "start": 1.35, "end": 1.18, "point": [x, y], "ease": "out"},
             {"id": "shake", "from": round(3 * f, 4), "amp": 0.024, "decay": 0.3, "rotate": 1.6, "point": [x, y]},
             {"id": "rgb-split", "from": round(3 * f, 4), "px": 0.0075, "decay": 0.17},
             {"id": "vignette", "from": round(3 * f, 4), "strength": 0.6, "point": [x, y]},
             {"id": "focus-lines", "from": round(3 * f, 4), "point": [x, y], "inner": 0.39, "opacity": 0.37},
             {"id": "burst", "from": round(5 * f, 4), "point": [x, y]},
             {"id": "sound-word", "from": round(6 * f, 4), "text": word, "point": [round(wx, 3), round(wy, 3)]},
         ]},
        {"src": src, "in": round(hit, 3), "out": round(hit + release, 3), "speed": 0.5, "smooth": True, "mute": True,
         "transition": "none", "note": "impact: release 2x slow",
         "effects": [{"id": "zoom", "start": 1.18, "end": 1.0, "point": [x, y], "ease": "out",
                      "sfx": [{"cue": "transition", "concept": "whoosh", "intensity": 2, "at": 0, "volume": 0.45}]}]},
    ]
    seconds = round(lead * 0.4 / 0.5 + lead * 0.6 / 0.25 + freeze + release / 0.5, 3)
    return {"preset": "anime-impact", "ranges": ranges, "next_in": round(hit + release, 3), "seconds": seconds,
            "replaces": [round(hit - lead, 3), round(hit + release, 3)]}
