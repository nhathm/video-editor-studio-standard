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


def test_brand_replaces_ffmpeg_traces_with_nve(tmp_path):
    from nve import __version__
    out = _body(tmp_path / "final.mp4", tags=("-metadata", "hyperframes_version=0.9"))
    encode.brand(out)
    data = out.read_bytes()
    for trace in (b"Lavf", b"Lavc", b"x264 - core", b"hyperframes"):
        assert trace not in data
    assert f"Made with nve {__version__}".encode() in data and b"nve Video" in data and b"nve Audio" in data
    assert encode.frames(out) == 60
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "null", "-"], capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr.strip()


def _colour(path):
    import json
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=pix_fmt,color_range,color_space,color_primaries,color_transfer", "-of", "json", str(path)],
                       capture_output=True, text=True)
    return json.loads(r.stdout)["streams"][0]


def _red_y(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", "crop=16:16,signalstats,metadata=print:key="
                        "lavfi.signalstats.YAVG:file=-", "-frames:v", "1", "-f", "null", "-"], capture_output=True, text=True)
    return float(r.stdout.split("YAVG=")[1].split()[0])


def test_brand_converts_full_range_jpeg_colour(tmp_path):
    """A render made from a JPEG outside nve's encode settings (full range, BT.601, like the flopped video):
    the colour QC converts it to BT.709 tv range. Pure red is Y≈63 there."""
    src = tmp_path / "red.jpg"
    ff("-f", "lavfi", "-i", "color=c=0xFF0000:s=64x64", "-frames:v", "1", "-q:v", "1", src)
    out = tmp_path / "final.mp4"
    ff("-loop", "1", "-t", "1", "-i", src, "-f", "lavfi", "-t", "1", "-i", "sine", "-c:v", "libx264", "-crf", "1",
       "-c:a", "aac", out)
    assert encode.colour(_colour(out)) == "convert"
    assert encode.brand(out) == "convert"
    c = _colour(out)
    assert (c["pix_fmt"], c["color_range"], c["color_space"], c["color_primaries"]) == ("yuv420p", "tv", "bt709", "bt709")
    assert 60 <= _red_y(out) <= 66
    assert b"x264 - core" not in out.read_bytes()


def test_brand_labels_an_untagged_stream_without_reencoding(tmp_path):
    out = _body(tmp_path / "final.mp4")   # yuv420p, no colour tags
    assert encode.colour(_colour(out)) == "untagged"
    before = encode.probe(out)["video"]["extradata_hash"]
    assert encode.brand(out) == "untagged"
    c = _colour(out)
    assert (c["color_range"], c["color_space"], c["color_primaries"], c["color_transfer"]) == ("tv", "bt709", "bt709", "bt709")
    assert encode.probe(out)["video"]["extradata_hash"] != before   # the SPS now carries the labels
    assert encode.brand(out) == "ok"


def _with_audio_hole(path, *, colour=()):
    """A clip whose audio timestamps jump 1 s after packet 24 (~0.5 s), done on the packets (setts) so every
    ffmpeg version keeps the hole; the AAC frames themselves stay back to back, as in the file that went wrong."""
    tmp = path.with_suffix(".tmp.mp4")
    ff("-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=3", "-f", "lavfi", "-i", "sine=d=2:r=48000", "-ac", "2",
       *colour, "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-ar", "48000", tmp)
    ff("-i", tmp, "-map", "0", "-c", "copy", "-bsf:a", "setts=ts='if(gte(N,24),TS+1/TB,TS)'", path)
    tmp.unlink()
    return path


def test_brand_fills_a_hole_in_the_audio_timestamps(tmp_path):
    # 1 s of audio packets missing but timestamps kept: VLC plays in sync, QuickTime and phones play the sound early
    p = _with_audio_hole(tmp_path / "hole.mp4")
    gaps = encode.audio_gaps(p)
    assert len(gaps) == 1 and gaps[0][0] == pytest.approx(0.5, abs=0.03) and gaps[0][1] == pytest.approx(1.0, abs=0.03)
    encode.brand(p)
    assert encode.audio_gaps(p) == []
    assert float(encode.probe(p)["audio"]["duration"]) == pytest.approx(3.0, abs=0.05)


def test_no_audio_gaps_in_a_normal_file(tmp_path):
    assert encode.audio_gaps(_body(tmp_path / "body.mp4")) == []


def test_finish_fixes_a_video_made_outside_render(tmp_path):
    # what a channel script made: JPEG colour (full range BT.601) and a hole in the audio timestamps
    from nve.paths import NveError
    from nve.stages import finish
    src = tmp_path / "made-elsewhere.mp4"
    _with_audio_hole(src, colour=("-vf", "format=yuvj420p"))
    before = src.read_bytes()
    res = finish(src)
    out = tmp_path / "made-elsewhere_nve.mp4"
    assert res["final"] == str(out) and src.read_bytes() == before            # the original is left alone
    assert res["colour_fix"] == "convert" and res["audio_gaps_filled"] == 1
    assert encode.colour(encode.probe(out)["video"]) == "ok" and encode.audio_gaps(out) == []
    assert not [i for i in res["qc"]["issues"] if "colour" in i or "audio timestamps" in i]   # the test tone is quiet
    assert (tmp_path / "made-elsewhere_nve.qc.json").exists()
    with pytest.raises(NveError):
        finish(src, src)
