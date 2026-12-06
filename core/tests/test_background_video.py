"""Moving-scene backgrounds behind a keyed person, the floating person, and the key cache."""
import json
import shutil
import subprocess

import pytest

from nve import background, effects, stages
from nve.engines import Ctx


@pytest.fixture(autouse=True)
def scene_fx_edition(monkeypatch):
    """These tests are about the Pro / Premium feature (scene_fx): run them as such in every export, Standard too."""
    from nve import edition
    monkeypatch.setattr(edition, "has", lambda f: True)


def test_video_background_layers():
    one = background.layers({"type": "video", "asset": "assets/a.mp4", "in": 2}, 10)
    assert one == [{"glow": True, "angle": 160, "start": 0, "end": 10, "kind": "video", "asset": "assets/a.mp4", "in": 2.0}]
    secs = background.layers({"type": "sections", "sections": [
        {"start": 0, "video": "assets/a.mp4"}, {"start": 4, "image": "assets/b.jpg"},
        {"start": 7, "video": "assets/c.mp4", "in": 1.5}]}, 10)
    assert [(s["kind"], s["start"], s["end"]) for s in secs] == [("video", 0, 4), ("image", 4, 7), ("video", 7, 10)]
    assert secs[2]["in"] == 1.5


def test_float_preset_is_plain_layer_effects():
    pre = effects.float_preset()
    assert pre["where"] == "style.person"
    assert [e["id"] for e in pre["person"]["effects"]] == ["bob", "sway", "edge-fade"]
    assert all(effects.EFFECTS[e["id"]]["kind"] == "layer" for e in pre["person"]["effects"])


def test_layer_effects_resolve_with_defaults_and_windows():
    out = effects.layer_effects({"effects": [{"id": "bob"}, {"id": "drift", "dx": 0.1, "from": 2, "to": 50},
                                             {"id": "zoom"}, {"id": "bob", "amp": 9}]}, 10)
    assert out == [{"id": "bob", "p": {"amp": 0.03, "period": 4.5}, "t0": 0.0, "t1": 10},
                   {"id": "drift", "p": {"dx": 0.1, "dy": 0.0}, "t0": 2.0, "t1": 10}]   # zoom: wrong kind; amp 9: out of range


def test_check_puts_each_effect_kind_in_its_place():
    sb = {"style": {"effects": [{"id": "bob"}], "person": {"effects": [{"id": "shake"}, {"id": "edge-fade", "side": "up"}]}},
          "tracks": {"video": [{"in": 0, "out": 1, "effects": [{"id": "sway"}]}]}}
    msgs = effects.check(sb)
    assert any("style/effects/0" in m and "style/person/effects" in m for m in msgs)
    assert any("style/person/effects/0" in m and "whole picture" in m for m in msgs)
    assert any("edge-fade.side" in m for m in msgs)
    assert any("tracks/video/0/effects/0" in m for m in msgs)


def test_layer_effects_never_reach_the_cut_pipeline():
    sb = {"project": "p", "style": {"effects": [{"id": "bob"}, {"id": "grain"}]}}
    segs = [{"frames": 30, "effects": [{"id": "sway"}]}]
    assert [e["id"] for e in effects.resolve(sb, segs, 30)[0]] == ["grain"]


def test_hyperframes_layer_animates_separate_properties():
    from nve.engines.compose_hyperframes import person_layer
    effs = effects.layer_effects({"effects": [{"id": "bob"}, {"id": "sway"}, {"id": "pulse"}, {"id": "drift"},
                                              {"id": "edge-fade"}, {"id": "edge-fade", "side": "left"}]}, 9)
    js, css = person_layer(effs, 1080, 1920)
    assert sum('"#person"' in x for x in js) == 3 and sum('"#pm"' in x for x in js) == 1
    assert {p for p in ("y:", "rotation:", "scale:") if any(p in x for x in js)} == {"y:", "rotation:", "scale:"}
    assert "to top" in css and "to right" in css and "intersect" in css


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_ffmpeg_layer_filters_run(tmp_path):
    from nve.engines.compose_ass import person_layer
    effs = effects.layer_effects({"effects": [{"id": "bob"}, {"id": "sway", "deg": 8}, {"id": "pulse", "amount": 0.2},
                                              {"id": "drift", "dx": 0.1, "dy": 0.05}, {"id": "edge-fade"}]}, 2)
    pre, dx, dy = person_layer(effs, 108, 192, 0.7)
    fc = (f"[0:v]format=yuv420p[b];[1:v]format=rgba,{pre}[p];"
          f"[b][p]overlay=x='(W-w)/2{dx}':y='H-h-10{dy}':format=auto:eval=frame[v]")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=108x192:r=30:d=2",
                        "-f", "lavfi", "-i", "color=c=red:s=108x192:r=30:d=2,format=rgba", "-filter_complex", fc,
                        "-map", "[v]", "-t", "2", str(tmp_path / "o.mp4")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-300:]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_prepare_video_loops_crops_and_trims(tmp_path):
    src = tmp_path / "wide.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=128x72:r=30:d=1", "-pix_fmt", "yuv420p", str(src)],
                   check=True)
    out = background.prepare_video({"start": 2.0, "end": 4.5, "path": str(src), "in": 0.2}, 36, 64, 30,
                                   tmp_path / "bg.mp4", lead=0.4)
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height:format=duration", "-of", "json", str(out)],
                       capture_output=True, text=True, check=True)
    info = json.loads(r.stdout)
    assert (info["streams"][0]["width"], info["streams"][0]["height"]) == (36, 64)
    assert abs(float(info["format"]["duration"]) - 2.9) < 0.1   # 2.5 s section + 0.4 s lead, from a 1 s source


def test_key_is_reused_when_cut_and_settings_are_unchanged(tmp_path, monkeypatch):
    calls = []

    def fake_run(cap, job, ctx):
        calls.append(job["mode"])
        open(job["out"], "wb").write(b"webm")
        return {"out": job["out"], "frames": 1, "engine": "fake"}
    monkeypatch.setattr(stages, "run_capability", fake_run)
    monkeypatch.setattr(stages, "chain", lambda cap, ctx: ["fake"])
    cut = tmp_path / "cut.mp4"
    cut.write_bytes(b"picture-1")
    job = {"src": str(cut), "out": str(tmp_path / "person.webm"), "width": 8, "height": 8, "fps": 30, "screen": None,
           "mode": "matte"}
    ctx = Ctx(env={}, workspace=None)
    assert stages._key_cached(dict(job), ctx) == "fake"
    assert stages._key_cached(dict(job), ctx) == "fake"
    assert calls == ["matte"]                       # second run reused the matte
    cut.write_bytes(b"picture-2")                   # new cut picture: key again
    stages._key_cached(dict(job), ctx)
    stages._key_cached({**job, "mode": "chroma"}, ctx)   # other settings: key again
    assert calls == ["matte", "matte", "chroma"]


def test_standard_edition_has_no_scene_effects(monkeypatch):
    """Video backgrounds and person motion are Pro / Premium (feature scene_fx): Standard renders the default
    background, leaves the motion out, and tells Claude not to offer them."""
    from nve import edition
    monkeypatch.setattr(edition, "has", lambda f: False)
    sb = {"style": {"background": {"type": "sections", "sections": [{"start": 0, "video": "assets/a.mp4"}]},
                    "person": {"effects": [{"id": "bob"}]}}}
    assert background.layers(sb["style"]["background"], 5)[0]["kind"] == "gradient"
    assert effects.layer_effects(sb["style"]["person"], 5) == []
    msgs = background.check(sb) + effects.check(sb)
    assert sum("do not offer it to the user" in m for m in msgs) == 2
    assert not any(e["kind"] == "layer" for e in effects.catalog())
