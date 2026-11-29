"""Encoder settings shared by every stage, and the lossless joins (ADR 051).

The body of a render is encoded lossy once, in compose. Everything before it (cut segments, photo
crossings, B-roll clips) is an intermediate encoded near-lossless (x264 crf 8: visually lossless, about
5x smaller than true lossless, so it also fits the claude.ai disk). The cover is joined to the body
with the concat demuxer (stream copy) when the cover clip's H.264 parameter sets match the body's;
otherwise it falls back to re-encoding the whole video once more.
"""
from __future__ import annotations

import json
from pathlib import Path

from nve.util import log, run

INTERMEDIATE = ["-c:v", "libx264", "-crf", "8", "-preset", "veryfast", "-pix_fmt", "yuv420p"]
PROXY = ["-c:v", "libx264", "-crf", "28", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
FINAL = ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p"]
AAC = ["-c:a", "aac", "-b:a", "192k"]

_PROFILES = {"High": "high", "Main": "main", "Constrained Baseline": "baseline", "Baseline": "baseline"}


def probe(path: Path) -> dict:
    """The stream parameters that decide whether two MP4s can be joined by stream copy."""
    r = run(["ffprobe", "-v", "error", "-show_data_hash", "sha256", "-show_streams", "-of", "json", str(path)])
    out: dict = {}
    for s in json.loads(r.stdout or "{}").get("streams", []):
        if s.get("codec_type") in ("video", "audio") and s["codec_type"] not in out:
            out[s["codec_type"]] = s
    return out


_PYRAMID = {"0": "none", "1": "strict", "2": "normal"}


def x264_params(path: Path) -> tuple[str | None, list[str]]:
    """The body's own x264 settings (x264 writes them into the stream), turned into the options that decide
    its parameter sets: (crf, ["ref=3", "bframes=0", ...]). (None, []) if it was not made by x264."""
    import re
    with open(path, "rb") as f:
        m = re.search(rb"x264 - core \d+.*? options: ([^\x00]+)", f.read(4 << 20))
    if not m:
        return None, []
    o = dict(kv.split("=", 1) for kv in m.group(1).decode(errors="ignore").split() if "=" in kv)
    out = [f"{k}={o[k]}" for k in ("ref", "bframes", "weightp", "cabac", "8x8dct", "keyint", "keyint_min") if k in o]
    out = [x.replace("keyint_min", "min-keyint") for x in out]
    if o.get("bframes", "0") != "0":
        out += [f"b-pyramid={_PYRAMID.get(o.get('b_pyramid', '2'), 'normal')}", f"weightb={o.get('weightb', '1')}"]
    dbk = o.get("deblock", "1:0:0").split(":")
    out.append("no-deblock=1" if dbk[0] == "0" else f"deblock={dbk[1]},{dbk[2]}" if len(dbk) == 3 else "deblock=0,0")
    return o.get("crf"), out


_CHROMALOC = {"left": 0, "center": 1, "topleft": 2, "top": 3, "bottomleft": 4, "bottom": 5}


def _tags(v: dict) -> list[str]:
    """x264 options that write the body's colour tags into the cover's SPS. Set on x264 itself, not on the frames,
    so they do not depend on what the cover JPEG says (full range, centre chroma) or on the ffmpeg version."""
    val = lambda k: v.get(k) if v.get(k) not in (None, "", "unknown", "reserved") else "undef"  # noqa: E731
    return [f"range={'pc' if v.get('color_range') == 'pc' else 'tv'}", f"colorprim={val('color_primaries')}",
            f"transfer={val('color_transfer')}", f"colormatrix={val('color_space')}",
            f"chromaloc={_CHROMALOC.get(v.get('chroma_location') or 'left', 0)}"]


def still_clip(image: Path, seconds: float, body: Path, out: Path) -> bool:
    """Encode `image` as a silent clip with the same codec parameters as the video `body`.
    True when its H.264 parameter sets equal the body's, i.e. a stream-copy join is safe."""
    like = probe(body)
    v, a = like.get("video") or {}, like.get("audio") or {}
    if v.get("codec_name") != "h264" or a.get("codec_name") != "aac" or v.get("profile") not in _PROFILES:
        return False
    W, H = v["width"], v["height"]
    fps = v.get("r_frame_rate", "30/1")
    matrix = "bt709" if v.get("color_space") == "bt709" else "bt601"
    sr, layout = a.get("sample_rate", "48000"), "mono" if a.get("channels") == 1 else "stereo"
    tb = str(v.get("time_base", "1/15360")).split("/")[-1]
    sar = str(v.get("sample_aspect_ratio") or "0:1").replace(":", "/")   # 0/1 = not written, as in the body
    vf = (f"scale={W}:{H}:out_range={'pc' if v.get('color_range') == 'pc' else 'tv'}:out_color_matrix={matrix},"
          f"fps={fps},format={v.get('pix_fmt', 'yuv420p')},setsar={sar}")
    lvl = v.get("level")
    crf, x264 = x264_params(body)
    codec = ["-c:v", "libx264", "-crf", crf or FINAL[3], "-preset", "medium", "-x264-params", ":".join(x264 + _tags(v))]
    r = run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-t", f"{seconds:.3f}", "-i", str(image),
             "-f", "lavfi", "-t", f"{seconds:.3f}", "-i", f"anullsrc=r={sr}:cl={layout}", "-vf", vf,
             *codec, "-pix_fmt", v.get("pix_fmt", "yuv420p"), "-profile:v", _PROFILES[v["profile"]],
             *(["-level", str(lvl)] if isinstance(lvl, int) and lvl > 0 else []),
             "-video_track_timescale", tb, *AAC, "-ar", str(sr), "-shortest", str(out)], check=False)
    if r.returncode != 0 or not out.exists():
        return False
    got = probe(out).get("video") or {}
    return bool(got.get("extradata_hash")) and got.get("extradata_hash") == v.get("extradata_hash")


def frames(path: Path) -> int:
    r = run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
             "stream=nb_read_packets", "-of", "csv=p=0", str(path)], check=False)
    try:
        return int((r.stdout or "0").strip().split(",")[0])
    except ValueError:
        return 0


def concat_copy(parts: list[Path], out: Path) -> bool:
    """Join MP4s with identical codec parameters by stream copy. False (and no `out`) if the join looks wrong."""
    lst = out.with_suffix(".concat.txt")
    lst.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in parts))
    try:
        r = run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-map", "0:v", "-map", "0:a",
                 "-c", "copy", "-movflags", "+faststart", str(out)], check=False)
        ok = r.returncode == 0 and out.exists() and frames(out) == sum(frames(p) for p in parts)
        if not ok:
            log("stream-copy join did not check out; re-encoding instead")
            out.unlink(missing_ok=True)
        return ok
    finally:
        lst.unlink(missing_ok=True)
