"""The personal asset library and music from a link (ADR 056)."""
import json
import subprocess
from pathlib import Path

import pytest

from nve import assetlib, assets, download, linkmusic, personal
from nve.paths import NveError


def _ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


@pytest.fixture
def ws(tmp_path, monkeypatch, asset_repo):
    asset_repo({"assets-free": {"assets": {
        "sfx/ding-a": {"file": "sfx/v1/ding-a.m4a", "data": b"d", "roles": ["emphasis"], "concept": "ding",
                       "intensity": 1, "duration": 0.5, "attack_ms": 5.0},
        "bgm/calm": {"file": "bgm/v1/calm.m4a", "data": b"c", "bpm": 80, "energy": 1, "mood": ["chill"],
                     "duration": 60.0},
        "bgm/busy": {"file": "bgm/v1/busy.m4a", "data": b"b", "bpm": 128, "energy": 3, "mood": ["sôi động"],
                     "duration": 60.0}}}})
    w = tmp_path / "ws"
    (w / "projects" / "p").mkdir(parents=True)
    (w / "studio.json").write_text("{}")
    monkeypatch.setenv("NVE_WORKSPACE", str(w))
    assetlib.reset()
    return w


@pytest.fixture
def media(tmp_path):
    d = tmp_path / "in"
    d.mkdir()
    _ff("-f", "lavfi", "-i", "sine=f=1200:d=0.4", "-af", "afade=t=out:st=0.1:d=0.3", d / "ting.wav")
    _ff("-f", "lavfi", "-i", "sine=f=220:d=6", "-f", "lavfi", "-i", "anoisesrc=d=6:a=0.05", "-filter_complex",
        "amix=inputs=2", d / "song.wav")
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x568:r=30:d=1", "-pix_fmt", "yuv420p", d / "clip.mp4")
    _ff("-f", "lavfi", "-i", "color=c=red:s=64x48", "-frames:v", "1", d / "pic.png")
    return d


def test_saved_items_are_measured_found_by_name_and_never_picked_alone(ws, media):
    s = personal.add(ws, media / "ting.wav", "sfx", "ting", roles=["emphasis"], concept="ding")
    assert s["ref"] == "lib:sfx/ting" and s["attack_ms"] < 200 and 0.3 < s["duration"] < 0.5
    b = personal.add(ws, media / "song.wav", "bgm", "song", mood=["vui"])
    assert abs(b["loudness"]["lufs"] + 14) <= 1.0 and b["energy"] in (1, 2, 3) and b["path"].endswith(".m4a")
    c = personal.add(ws, media / "clip.mp4", "broll", "clip")
    assert (c["width"], c["height"]) == (320, 568) and c["duration"] == pytest.approx(1.0, abs=0.1)
    assert personal.add(ws, media / "pic.png", "img", "pic")["width"] == 64
    cat = json.loads((ws / "library" / "catalog.json").read_text())
    assert cat["tier"] == "personal" and assetlib.validate(cat) == []
    with pytest.raises(NveError, match="already in the personal library"):
        personal.add(ws, media / "ting.wav", "sfx", "ting")
    # found by name (explicit use) ...
    assert assets.resolve("lib:sfx/ting", None, ws) == ws / "library" / "sfx" / "ting.wav"
    assert assets.resolve("lib:broll/clip", None, ws) == ws / "library" / "broll" / "clip.mp4"
    # ... listed only with --mine, never picked by a cue or offered among the library tracks
    assert [x["ref"] for x in personal.listing(ws, "sfx")] == ["lib:sfx/ting"]
    assert "lib:bgm/song" not in {x["ref"] for x in assets.bgm_catalog(ws)}
    assert [a["id"] for a in assetlib.sfx_candidates({"cue": "emphasis", "concept": "ding"})] == ["sfx/ding-a"]
    assert personal.remove(ws, "sfx/ting") == {"removed": "sfx/ting"}
    assert not (ws / "library" / "sfx" / "ting.wav").exists()


def test_personal_licences_stay_out_of_shared_catalogs():
    base = {"schema": "nve.assets/1", "source": "x", "version": 1}
    a = {"type": "sfx", "pack": "sfx", "files": {"main": {"path": "sfx/a.wav", "sha256": "0" * 64}},
         "source": {"url": "u"}, "license": {"id": "unknown"}, "attribution": None}
    assert assetlib.validate({**base, "tier": "personal", "assets": {"sfx/a": a}}) == []
    assert assetlib.validate({**base, "tier": "free", "assets": {"sfx/a": a}})
    assert assetlib.validate({**base, "assets": {"sfx/a": a}})            # no tier = not personal


def test_old_library_music_is_catalogued_in_place(ws, media):
    d = ws / "library" / "bgm" / "heygen-vui"
    d.mkdir(parents=True)
    _ff("-i", media / "song.wav", d / "bgm_001.wav")
    (d / "meta.json").write_text(json.dumps({"title": "HeyGen: vui", "mood": ["vui"], "credit": None}))
    assert [x["ref"] for x in personal.listing(ws, "bgm")] == ["lib:bgm/heygen-vui"]
    assert personal.migrate(ws) == []                                     # once
    assert assets.resolve("lib:bgm/heygen-vui", None, ws) == d / "bgm_001.wav"


def test_music_from_a_link_is_levelled_credited_and_explained(ws, media, monkeypatch):
    def fake_fetch(url, out_dir):
        p = out_dir / "linkaudio.webm"
        _ff("-i", media / "song.wav", "-c:a", "libopus", p)
        return p, {"title": "Nhạc Vui Hay", "webpage_url": url, "uploader": "someone"}
    monkeypatch.setattr(linkmusic, "fetch_audio", fake_fetch)
    r = linkmusic.from_link(ws, "https://www.youtube.com/watch?v=x", project="p")
    assert r["asset"] == "assets/music/nhac-vui-hay/nhac-vui-hay.m4a" and r["license"] == "unknown"
    assert r["credit"] == "Music from: Nhạc Vui Hay (https://www.youtube.com/watch?v=x)" and "owner" in r["notice"]
    meta = json.loads((ws / "projects/p/assets/music/nhac-vui-hay/meta.json").read_text())
    assert meta["credit"] == r["credit"] and abs(meta["loudness"]["lufs"] + 14) <= 1.0
    from nve import compose_plan
    assert compose_plan.credits({"bgm": {"path": r["path"]}}) == [r["credit"]]


def test_similar_tracks_come_from_the_shipped_libraries(ws, media, monkeypatch):
    monkeypatch.setattr(linkmusic, "profile", lambda p: {"duration": 6.0, "bpm": 126.0, "tempo": "fast", "energy": 3})
    monkeypatch.setattr(linkmusic, "fetch_audio", lambda url, d: (media / "song.wav", {"title": "nhạc sôi động"}))
    personal.add(ws, media / "song.wav", "bgm", "mine")
    r = linkmusic.similar(ws, "https://fb.com/reel/1")
    refs = [t["ref"] for t in r["tracks"]]
    assert refs[0] == "lib:bgm/busy" and "lib:bgm/mine" not in refs
    assert r["tracks"][0]["matched_mood"] == ["sôi động"]


def test_audio_download_has_no_cookies_and_limits(tmp_path, monkeypatch):
    seen = {}

    class R:
        returncode, stdout, stderr = 0, "", ""

    def fake_run(args, check=False, timeout=None):
        seen["args"] = args
        (tmp_path / "linkaudio.m4a").write_bytes(b"a")
        (tmp_path / "linkaudio.info.json").write_text(json.dumps({"title": "T", "duration": 30}))
        return R()
    monkeypatch.setattr(download, "run", fake_run)
    monkeypatch.setattr(download, "ytdlp_cmd", lambda: ["yt-dlp"])
    p, info = download.fetch_audio("https://youtu.be/x", tmp_path)
    assert p.name == "linkaudio.m4a" and info["title"] == "T" and not (tmp_path / "linkaudio.info.json").exists()
    a = seen["args"]
    assert "--no-cookies" in a and "bestaudio/best" in a and f"duration <= {download.AUDIO_MAX_MIN * 60}" in a
    assert Path(a[-2]).name == "linkaudio.%(ext)s"
