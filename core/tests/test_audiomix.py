"""Sound effects against the music: ducking, music-led gain, short sounds kept, every transition audible."""
import re
import subprocess

import pytest

from nve import audiomix


def _rms_db(path, start, dur):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{start}", "-t", f"{dur}", "-i", str(path),
                        "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
    return float(re.search(r"mean_volume:\s+(-?[\d.]+) dB", r.stderr).group(1))


def test_music_ducks_by_the_set_depth_under_a_sound(tmp_path):
    bgm = {"volume": 0.85, "duck": [[1.0, 1.5]], "duck_db": 6.0}
    out = tmp_path / "ducked.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=3", "-af",
                    audiomix.duck_filter(bgm), str(out)], check=True)
    outside, inside = _rms_db(out, 0.2, 0.5), _rms_db(out, 1.1, 0.3)
    assert inside - outside == pytest.approx(-6.0, abs=0.6)
    assert _rms_db(out, 2.2, 0.5) == pytest.approx(outside, abs=0.3)          # back up after the release
    voice = {"volume": 0.85, "duck": [[0.5, 2.0, 14.0]]}
    out2 = tmp_path / "voice.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=3", "-af",
                    audiomix.duck_filter(voice), str(out2)], check=True)
    assert _rms_db(out2, 1.0, 0.5) - _rms_db(out2, 2.5, 0.4) == pytest.approx(-14.0, abs=0.8)


def _plan(bgm_volume, sfx):
    return {"bgm": {"path": "x.m4a", "volume": bgm_volume}, "sfx": sfx}


def test_music_led_video_lifts_sfx_and_ducks_music_voice_led_does_not():
    led = _plan(0.85, [{"at": 2.0, "volume": 0.3, "dur": 1.0, "kind": "sfx"},
                       {"at": 2.3, "volume": 0.8, "dur": 0.1, "kind": "sfx"},
                       {"at": 5.0, "volume": 1.0, "dur": 3.0, "kind": "voice"}])
    audiomix.balance(led)
    assert [x["volume"] for x in led["sfx"]] == [0.6, 0.9, 1.0]               # x2, capped, voice untouched
    assert led["bgm"]["duck"] == [[2.0, 2.6, 6.0], [5.0, 8.0, 14.0]]          # merged, held 0.6 s; voice: deep
    audiomix.balance(led)
    assert led["sfx"][0]["volume"] == 0.6                                     # idempotent
    talk = _plan(0.1, [{"at": 2.0, "volume": 0.3, "dur": 1.0, "kind": "sfx"}])
    audiomix.balance(talk)
    assert talk["sfx"][0]["volume"] == 0.3 and "duck" not in talk["bgm"] and audiomix.duck_filter(talk["bgm"]) == ""


def test_a_very_short_click_still_plays(tmp_path):
    click = tmp_path / "click.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=2000:d=0.02", str(click)], check=True)
    assert audiomix.length(click, 3.0, 10.0, None) == audiomix.MIN_LEN        # an engine used to drop < 0.05 s
    assert audiomix.length(click, 9.95, 10.0, None) == 0.05                   # never past the end
    assert audiomix.length(click, 10.0, 10.0, None) == 0.0


def test_every_transition_brings_an_audible_sound(tmp_path):
    """Each cut effect and photo crossing (but crossfade) puts a sound on its cut, loud enough next to music-led
    background music. Needs the pinned free library (fetched from GitHub); skipped offline."""
    from PIL import Image

    from nve import assetlib, compose_plan, resources, transitions
    if resources.assets_catalog("assets-free") is None:
        pytest.skip("free asset catalog not reachable")
    assetlib.reset()
    for k in range(2):
        Image.new("RGB", (320, 568), (40 + 100 * k, 80, 120)).save(tmp_path / f"p{k}.jpg")
    for name, spec in transitions.ALL.items():
        sb = {"project": "t", "template": "core:product-ad", "cut_strategy": "visual",
              "output": {"width": 1080, "height": 1920, "fps": 30, "speed": 1.0}, "style": {"caption": {"block": "none"}},
              "sources": [{"id": "a", "path": "p0.jpg", "kind": "image"}, {"id": "b", "path": "p1.jpg", "kind": "image"}],
              "tracks": {"video": [{"src": "a", "in": 0, "out": 2}, {"src": "b", "in": 0, "out": 2, "transition": name}],
                         "overlay": [], "audio": [{"kind": "bgm", "asset": "lib:bgm/carefree", "volume": 0.85}]}}
        plan = compose_plan.build(sb, [], tmp_path / "cut.mp4", 4.0, tmp_path, None)
        near = [x for x in plan["sfx"] if 1.0 <= x["at"] <= 2.2]
        if not spec["sfx"]:
            assert not near, name
            continue
        assert near and all(x["dur"] >= audiomix.MIN_LEN and x["volume"] >= 0.4 for x in near), (name, near)
        assert plan["bgm"]["duck"], name
