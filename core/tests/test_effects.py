"""Effect registry (ADR 057): validation, timeline keys, ffmpeg chains, frame effects, the anime-impact preset, and a
real cut with hold, smooth slow motion and effects."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from nve import effects, timeline


def sb_with(video, style=None):
    return {"project": "t", "output": {"fps": 30, "width": 96, "height": 160}, "style": style or {},
            "sources": [{"id": "a", "path": "a.mp4"}], "tracks": {"video": video}}


def test_catalog_lists_every_effect_with_params(monkeypatch):
    from nve import edition
    monkeypatch.setattr(edition, "has", lambda f: True)   # layer effects are scene_fx (Pro / Premium)
    cat = {e["id"]: e for e in effects.catalog()}
    assert set(cat) == set(effects.EFFECTS)
    assert cat["tint"]["params"]["mode"]["choices"] == list(effects.BLEND_MODES)
    assert cat["grain"]["kind"] == "filter" and cat["burst"]["kind"] == "frame"


def test_check_reports_bad_entries():
    sb = sb_with([{"src": "a", "in": 1, "out": 2, "smooth": True,
                   "effects": [{"id": "nope"}, {"id": "shake", "amp": 5}, {"id": "zoom", "pace": 1},
                               {"id": "tint", "mode": "dodge"}, {"id": "burst", "point": [2, 0]}]},
                  {"src": "a", "in": 3, "out": 4, "hold": 1}],
                 {"effects": [{"id": "grain", "strength": 0.2}]})
    w = " | ".join(effects.check(sb))
    for bit in ("unknown effect 'nope'", "shake.amp", "no param 'pace'", "tint.mode", "burst.point",
                "smooth only changes slow ranges", "set out = in"):
        assert bit in w
    assert "style/effects" not in w
    # broken entries are skipped by resolve, good ones kept
    segs = timeline.segments(sb["tracks"]["video"], 1.0, 30)
    fx = effects.resolve(sb, segs, 30)
    assert [e["id"] for e in fx[0]] == ["grain"]


def test_hold_frames_and_no_words():
    video = [{"src": "a", "in": 0, "out": 1}, {"src": "a", "in": 1, "out": 1, "hold": 0.5}, {"src": "a", "in": 1, "out": 2}]
    segs = timeline.segments(video, 1.0, 30)
    assert [s["frames"] for s in segs] == [30, 15, 30]
    assert segs[2]["out_start"] == 1.5
    words = [{"text": "một", "start": 0.9, "end": 1.2}, {"text": "hai", "start": 1.4, "end": 1.6}]
    out = timeline.output_words(video, {"a": words}, 1.0, 30)
    assert [(w["text"], w["start"]) for w in out] == [("một", 1.5), ("hai", 1.9)]   # none during the freeze


def test_resolve_windows_and_sounds():
    video = [{"src": "a", "in": 0, "out": 1, "effects": [
        {"id": "flash", "to": 0.1, "sfx": [{"cue": "impact", "at": 0}]},
        {"id": "sound-word", "from": 0.2, "text": "BỐP!"}]}]
    sb = sb_with(video)
    segs = timeline.segments(video, 1.0, 30)
    fx = effects.resolve(sb, segs, 30, lambda fam: Path(f"/fonts/{fam}.ttf"))[0]
    assert (fx[0]["f0"], fx[0]["f1"]) == (0, 3) and (fx[1]["f0"], fx[1]["f1"]) == (6, 30)
    assert fx[1]["p"]["font_path"] == "/fonts/Anton.ttf"
    assert effects.sounds(sb, segs) == [({"cue": "impact", "at": 0}, 0.0)]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_ffmpeg_chain_runs():
    fx = [{"id": "grain", "kind": "filter", "f0": 0, "f1": 10, "p": {"strength": 0.5}},
          {"id": "vignette", "kind": "filter", "f0": 5, "f1": 10, "p": {"strength": 0.5, "point": [0.4, 0.6]}},
          {"id": "tint", "kind": "filter", "f0": 0, "f1": 10, "p": {"color": "#FF9A3C", "mode": "screen", "opacity": 0.4}}]
    chain = effects.ffmpeg_chain(fx, 30)
    assert "between(t,0.1667,0.3333)" in chain
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=96x160:rate=30:duration=0.34",
                        "-vf", chain + ",format=yuv420p", "-f", "null", "-"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_frame_effects_change_frames_and_are_repeatable():
    W, H = 96, 160
    rnd = np.random.default_rng(1)
    img = rnd.integers(0, 255, (H, W, 3), dtype=np.uint8)
    for eid in ("zoom", "shake", "rgb-split", "impact-frames", "light-leak", "focus-lines", "burst", "sound-word", "flash"):
        p = effects.params({"id": eid})
        if eid == "zoom":
            p.update(start=1.5, end=1.5)
        if eid == "rgb-split":
            p.update(px=0.05)
        p["font_path"] = ""
        e = [{"id": eid, "kind": "frame", "stage": effects.EFFECTS[eid]["stage"], "f0": 0, "f1": 10, "p": p, "seed": 3}]
        f = effects.frame_fn(e, W, H, 30)
        a, b = f(img.copy(), 4), f(img.copy(), 4)
        assert a.shape == img.shape and a.dtype == np.uint8, eid
        assert np.array_equal(a, b), f"{eid} is not repeatable"
        assert not np.array_equal(a, img), f"{eid} changed nothing"
        assert np.array_equal(f(img.copy(), 10), img), f"{eid} ran outside its window"
    flash = effects.frame_fn([{"id": "flash", "kind": "frame", "stage": "top", "f0": 0, "f1": 1,
                               "p": {"color": "#FFFFFF", "strength": 1.0}, "seed": 0}], W, H, 30)
    assert flash(img.copy(), 0).min() == 255
    assert effects.frame_fn([{"id": "grain", "kind": "filter"}], W, H, 30) is None


def test_anime_impact_preset_is_a_valid_storyboard():
    from nve.storyboard import validate
    pr = effects.anime_impact("a", 10.0, 30, (0.47, 0.56), "BỐP!")
    sb = sb_with(pr["ranges"])
    sb.update({"version": 1, "template": "core:talking-head", "cut_strategy": "visual"})
    assert effects.check(sb) == []
    errors = [e for e in validate(sb) if "tracks/video" in e]   # the rest of this minimal storyboard is not the point
    assert errors == []
    segs = timeline.segments(pr["ranges"], 1.0, 30)
    assert abs(sum(s["out_dur"] for s in segs) - pr["seconds"]) < 0.1
    assert pr["next_in"] == 10.16 and segs[2]["frames"] == 48
    assert len(effects.sounds(sb, segs)) == 4


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_cut_with_hold_smooth_and_effects(tmp_path):
    from nve.engines import Ctx
    from nve.engines.cut_ffmpeg import FfmpegCut
    src = tmp_path / "a.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=192x320:rate=30:duration=2",
                    "-pix_fmt", "yuv420p", str(src)], check=True)
    video = [{"src": "a", "in": 0.0, "out": 0.5, "effects": [{"id": "tint", "mode": "softlight"}]},
             {"src": "a", "in": 0.5, "out": 0.7, "speed": 0.5, "smooth": True},
             {"src": "a", "in": 0.7, "out": 0.7, "hold": 0.4, "effects": [
                 {"id": "flash", "to": 0.04}, {"id": "shake", "amp": 0.02}, {"id": "burst", "from": 0.1},
                 {"id": "sound-word", "text": "BỐP!", "from": 0.1}]},
             {"src": "a", "in": 0.7, "out": 1.0}]
    sb = sb_with(video, {"effects": [{"id": "grain", "strength": 0.2}]})
    segs = timeline.segments(video, 1.0, 30)
    for s, fx in zip(segs, effects.resolve(sb, segs, 30)):
        s.update({"fx": fx, "path": str(src), "kind": "video", "hdr": False, "has_audio": False})
    job = {"segments": segs, "width": 96, "height": 160, "fps": 30, "work": str(tmp_path / "w"),
           "out": str(tmp_path / "cut.mp4"), "look": "none"}
    FfmpegCut().run(job, Ctx(env={"tools": {"ffmpeg": True}}, workspace=None))
    n = int(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                            "stream=nb_read_frames", "-of", "csv=p=0", str(tmp_path / "cut.mp4")],
                           capture_output=True, text=True).stdout.strip())
    assert n == sum(s["frames"] for s in segs) == 15 + 12 + 12 + 9
    meta = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "json",
                                      str(tmp_path / "cut.mp4")], capture_output=True, text=True).stdout)
    assert meta["streams"][0]["width"] == 96


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
@pytest.mark.parametrize("ext", ["jpg", "png"])
def test_photo_comes_out_bt709_limited_range(tmp_path, ext):
    """A JPEG is full range with the BT.601 matrix, a PNG is RGB: both must come out as standard HD video
    (BT.709, tv range), with the colour converted, not just relabelled. Pure red is Y≈63 in BT.709 tv range."""
    from PIL import Image

    from nve.engines import Ctx
    from nve.engines.cut_ffmpeg import FfmpegCut
    img = tmp_path / f"red.{ext}"
    Image.new("RGB", (96, 160), (255, 0, 0)).save(img, quality=100) if ext == "jpg" else Image.new("RGB", (96, 160), (255, 0, 0)).save(img)
    segs = timeline.segments([{"src": "a", "in": 0.0, "out": 0.3}], 1.0, 30)
    for s in segs:
        s.update({"fx": [], "path": str(img), "kind": "image", "hdr": False, "has_audio": False})
    out = tmp_path / "cut.mp4"
    FfmpegCut().run({"segments": segs, "width": 96, "height": 160, "fps": 30, "work": str(tmp_path / "w"),
                     "out": str(out), "look": "none"}, Ctx(env={"tools": {"ffmpeg": True}}, workspace=None))
    s = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=pix_fmt,color_range,color_space,color_primaries",
                                   "-select_streams", "v:0", "-of", "json", str(out)], capture_output=True, text=True).stdout)["streams"][0]
    assert (s["pix_fmt"], s["color_range"], s["color_space"], s["color_primaries"]) == ("yuv420p", "tv", "bt709", "bt709")
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "crop=16:16,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
                        "-frames:v", "1", "-f", "null", "-"], capture_output=True, text=True)
    y = float(r.stdout.split("YAVG=")[1].split()[0])
    assert 60 <= y <= 66, y
