"""Lossless cover join (ADR 051): a cover clip that copies the body's codec parameters, joined by stream copy."""
import shutil
import subprocess

import pytest

from nve import encode

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def _body(path, *, x264="", tags=(), audio=("-c:a", "aac")):
    ff("-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=2", "-f", "lavfi", "-i", "sine=d=2:r=48000", "-ac", "2",
       "-c:v", "libx264", "-crf", "20", "-preset", "medium", *(["-x264-params", x264] if x264 else []),
       "-pix_fmt", "yuv420p", *tags, *audio, "-movflags", "+faststart", path)
    return path


@pytest.fixture
def cover(tmp_path):
    p = tmp_path / "cover.jpg"   # a JPEG: full range, centre chroma, like a real cover
    ff("-f", "lavfi", "-i", "color=red:s=360x640", "-frames:v", "1", p)
    return p


@pytest.mark.parametrize("x264,tags", [
    ("", ()),                                                              # like compose.ass
    ("bframes=0:ref=3", ("-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709",
                         "-color_trc", "bt709", "-aspect", "9:16")),        # like HyperFrames (Chrome)
])
def test_cover_joins_by_stream_copy(tmp_path, cover, x264, tags):
    body = _body(tmp_path / "body.mp4", x264=x264, tags=tags)
    crf, params = encode.x264_params(body)
    assert crf == "20.0" and any(p.startswith("ref=") for p in params)
    clip, out = tmp_path / "clip.mp4", tmp_path / "out.mp4"
    assert encode.still_clip(cover, 1.0, body, clip)
    assert encode.concat_copy([clip, body], out)
    assert encode.frames(out) == 90
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "null", "-"], capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr.strip()


def test_no_copy_when_the_body_cannot_match(tmp_path, cover):
    body = _body(tmp_path / "body.mp4", audio=("-c:a", "libopus" if _has("libopus") else "pcm_s16le"))
    assert not encode.still_clip(cover, 1.0, body, tmp_path / "clip.mp4")


def test_x264_params_of_a_foreign_file(tmp_path):
    p = tmp_path / "x.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=64x64:r=10:d=1", "-c:v", "mpeg4", p)
    assert encode.x264_params(p) == (None, [])


def _has(enc):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    return f" {enc} " in r.stdout
