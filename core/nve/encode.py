"""Encoder settings shared by every stage, and the lossless joins (ADR 051).

The body of a render is encoded lossy once, in compose. Everything before it (cut segments, photo
crossings, B-roll clips) is an intermediate encoded near-lossless (x264 crf 8: visually lossless, about
5x smaller than true lossless, so it also fits the claude.ai disk). The cover is joined to the body
with the concat demuxer (stream copy) when the cover clip's H.264 parameter sets match the body's;
otherwise it falls back to re-encoding the whole video once more.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from nve.util import log, run

# Every video nve writes is BT.709, limited (tv) range, the standard for HD video. A photo (JPEG: full range,
# BT.601 matrix) or a PNG/raw RGB frame would otherwise carry its own range and matrix into the render: platforms
# and players that ignore those flags then show it washed out or too contrasty, with reds shifted, and a joined
# video mixing both kinds would be wrong in one part. TO_709 converts (explicit, so ffmpeg 6 does it too) and
# labels the frames (ffmpeg 7 takes primaries/transfer from the frames, not from -color_primaries); BT709 tags
# the encoder for the inputs that come without TO_709.
BT709 = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
TO_709 = ("scale=out_range=tv:out_color_matrix=bt709,format=yuv420p,"
          "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709")
INTERMEDIATE = ["-c:v", "libx264", "-crf", "8", "-preset", "veryfast", "-pix_fmt", "yuv420p", *BT709]
PROXY = ["-c:v", "libx264", "-crf", "28", "-preset", "ultrafast", "-pix_fmt", "yuv420p", *BT709]
FINAL = ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", *BT709]
AAC = ["-c:a", "aac", "-b:a", "192k"]


def describe(args: list[str]) -> str:
    """`libx264 crf 18 medium` for an ffmpeg video encoder argument list (render timings record what each step
    encoded with, so a later change of encoder shows up next to the times)."""
    def opt(k: str) -> str | None:
        return args[args.index(k) + 1] if k in args and args.index(k) + 1 < len(args) else None
    parts = [opt("-c:v"), f"crf {opt('-crf')}" if opt("-crf") else None, opt("-preset")]
    return " ".join(p for p in parts if p)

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


_SEI = {"h264": "6", "hevc": "39|40"}   # NAL unit types of SEI messages (x264/x265 write their banner there)


_UNSET = (None, "", "unknown", "unspecified", "reserved")
_RETAG = {"h264": "h264_metadata", "hevc": "hevc_metadata"}


def colour(v: dict) -> str:
    """How the video stream's colour stands against BT.709 tv range: "ok"; "untagged" (no range/matrix written,
    players already read it as BT.709, so it only needs the labels); or "convert" (full range or another matrix,
    e.g. a JPEG's BT.601: the pixels must be converted)."""
    rng, mat = v.get("color_range"), v.get("color_space")
    prim, trc = v.get("color_primaries"), v.get("color_transfer")
    if rng == "tv" and mat == "bt709" and prim in ("bt709", *_UNSET) and trc in ("bt709", *_UNSET):
        return "ok" if prim == "bt709" and trc == "bt709" else "untagged"
    if rng in ("tv", *_UNSET) and mat in ("bt709", *_UNSET) and prim in ("bt709", *_UNSET):
        return "untagged"
    return "convert"


def brand(path: Path, audio_bitrate: str = "192k") -> str:
    """Last step of every render: make the file standard HD video that says it was made with nve.

    Colour QC first (see `colour`): a stream not in BT.709 tv range is fixed here, whatever made it. Missing labels
    are written into the stream (no re-encode); full range or another matrix is converted, the one case that
    re-encodes the video. Then the FFmpeg/x264 traces go: every container tag (Lavf encoder, engine tags such as
    hyperframes_*), the SEI messages that carry the x264 version and options, and the Lavc banner of the AAC
    stream (re-encoded with the bitexact flag). `comment` and the track handler names say nve. Done in place;
    on failure the original file is kept. Returns the colour verdict: "ok", "untagged" (labelled) or "convert"."""
    from nve import __version__
    v = probe(path).get("video") or {}
    codec, verdict = v.get("codec_name"), colour(v)
    sei = f"filter_units=remove_types={_SEI[codec]}" if codec in _SEI else ""
    if verdict == "convert":
        vcodec = ["-vf", TO_709, *FINAL, "-bsf:v", f"filter_units=remove_types={_SEI['h264']}"]
        log(f"{path.name}: colour {v.get('color_range')}/{v.get('color_space')} is not BT.709 tv range; converting")
    else:
        bsf = [sei] if sei else []
        if verdict == "untagged" and codec in _RETAG:
            bsf.append(f"{_RETAG[codec]}=video_full_range_flag=0:colour_primaries=1:transfer_characteristics=1:"
                       "matrix_coefficients=1")
        vcodec = ["-c:v", "copy", *(["-bsf:v", ",".join(bsf)] if bsf else []),
                  *(BT709 if verdict == "untagged" else [])]
    tmp = path.with_name(path.stem + ".brand" + path.suffix)
    # The audio is re-encoded here anyway: fill any hole in its timestamps with silence on the way. A file with a
    # hole plays in sync in VLC (it follows timestamps) but early in QuickTime and on phones (they play the AAC
    # frames back to back), e.g. after a cover joined by a hand-made template.
    gaps = audio_gaps(path)
    if gaps:
        log(f"{path.name}: audio timestamps jump at {', '.join(f'{a:.2f}s (+{g:.3f}s)' for a, g in gaps[:3])}; filling with silence")
    afix = ["-af", "aresample=async=1:min_hard_comp=0.01:first_pts=0"] if (probe(path).get("audio") or {}) else []
    r = run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-map", "0:v:0", "-map", "0:a?", *vcodec, *afix,
             "-c:a", "aac", "-b:a", audio_bitrate, "-flags:a", "+bitexact", "-fflags", "+bitexact",
             "-map_metadata", "-1", "-map_chapters", "-1",
             "-metadata", f"comment=Made with nve {__version__}", "-metadata", "creation_time=now",
             "-metadata:s:v", "handler_name=nve Video", "-metadata:s:a", "handler_name=nve Audio",
             "-movflags", "+faststart", str(tmp)], check=False)
    if r.returncode == 0 and tmp.exists() and frames(tmp) == frames(path):
        tmp.replace(path)
    else:
        log(f"could not rewrite {path.name}; kept the original")
        tmp.unlink(missing_ok=True)
    return verdict


def audio_gaps(path: Path, tolerance: float = 0.03) -> list[tuple[float, float]]:
    """Holes in the first audio stream, as (at, length) in seconds: places where an AAC packet does not start one
    frame (1024 samples) after the one before. MP4 often books the hole as a long duration on the packet before
    it, so packet durations are not trusted. Players disagree on such holes (see `brand`)."""
    a = probe(path).get("audio") or {}
    if a.get("codec_name") != "aac":
        return []
    step = 1024 / float(a.get("sample_rate") or 48000)
    r = run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "packet=pts_time",
             "-of", "csv=p=0", str(path)], check=False)
    gaps, prev = [], None
    for line in (r.stdout or "").splitlines():
        try:
            pts = float(line.split(",")[0])
        except ValueError:
            continue
        if prev is not None and pts - prev - step > tolerance:
            gaps.append((round(prev + step, 3), round(pts - prev - step, 3)))
        prev = pts
    return gaps


def link_or_copy(src: Path, dst: Path) -> None:
    """`dst` as a hard link to `src` (no second copy of a cut of hundreds of MB), else a copy (another volume, or a
    file system without hard links)."""
    dst.unlink(missing_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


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
