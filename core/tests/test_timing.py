"""Render timing (nve.timing/1): the stopwatch, the printed line, the cached source hash, the machine facts, and
the timing file a preview writes. The render's timing file is checked in test_golden (talking-head)."""
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nve import encode, timing

TIMING_KEYS = {"schema", "kind", "output", "at", "nve", "hyperframes", "node", "ffmpeg", "machine", "input",
               "encode", "video", "steps", "phases", "total", "ratio"}


def check_timing_file(path: Path, kind: str, steps: set[str]) -> dict:
    """Shared by the preview test here and the golden render: every key there, steps add up to the total."""
    d = json.loads(Path(path).read_text())
    assert set(d) == TIMING_KEYS, set(d) ^ TIMING_KEYS
    assert d["schema"] == "nve.timing/1" and d["kind"] == kind
    from nve import __version__
    assert d["nve"] == __version__
    assert set(d["machine"]) == {"model", "chip", "cpus", "ram_gb", "os", "arch"}
    assert set(d["input"]) == {"sources", "bgm", "storyboard_sha256"} and len(d["input"]["storyboard_sha256"]) == 64
    for s in d["input"]["sources"]:
        assert len(s["sha256"]) == 64 and s["bytes"] > 0 and s["name"]
    assert set(d["video"]) >= {"duration", "fps", "size", "scenes", "overlays", "engine"}
    assert steps | {"other"} <= set(d["steps"]), d["steps"]
    assert all(v >= 0 for v in d["steps"].values())
    assert abs(sum(d["steps"].values()) - d["total"]) < 0.05
    assert d["ratio"] == round(d["total"] / d["video"]["duration"], 2)
    assert d["encode"]["cut"] and d["encode"]["compose"]
    return d


def test_fmt_and_line():
    assert [timing.fmt(s) for s in (0.84, 4.44, 9.96, 41.2, 59.4, 59.6, 368.0, 3725)] == \
        ["0.8s", "4.4s", "10s", "41s", "59s", "1m00s", "6m08s", "1h02m"]
    steps = {"cut": 41.2, "plan": 0.3, "compose": 312.5, "cover": 6.1, "qc": 4.4, "other": 3.0}
    assert timing.line("Rendered", 368.0, steps) == "Rendered in 6m08s (cut 41s, compose 5m12s, cover 6.1s, qc 4.4s)"
    assert timing.line("Previewed", 0.2, {"plan": 0.1}) == "Previewed in 0.2s"


def test_stopwatch_adds_up_repeated_steps():
    sw = timing.Stopwatch()
    for _ in range(2):
        with sw.step("a"):
            time.sleep(0.02)
    with pytest.raises(RuntimeError):
        with sw.step("b"):   # a failing step is still timed
            raise RuntimeError
    total = sw.stop()
    assert sw.steps["a"] >= 0.04 and "b" in sw.steps
    assert total >= sum(sw.steps.values()) and sw.total == total   # stopped: no longer grows


def test_file_sha256_is_cached_until_the_file_changes(tmp_path):
    f, cache = tmp_path / "clip.mov", tmp_path / "analysis" / "hashes.json"
    f.write_bytes(b"first")
    assert timing.file_sha256(f) == hashlib.sha256(b"first").hexdigest()
    h = timing.file_sha256(f, cache)
    entry = json.loads(cache.read_text())[str(f.resolve())]
    assert entry["sha256"] == h and entry["bytes"] == 5
    # a cache hit does not read the file again: a planted digest comes back as is
    entry["sha256"] = "x" * 64
    cache.write_text(json.dumps({str(f.resolve()): entry}))
    assert timing.file_sha256(f, cache) == "x" * 64
    # a different file under the same name (size or mtime changed) is hashed again
    f.write_bytes(b"second!")
    os.utime(f, ns=(entry["mtime_ns"] + 10**9, entry["mtime_ns"] + 10**9))
    assert timing.file_sha256(f, cache) == hashlib.sha256(b"second!").hexdigest()


def test_machine_facts():
    m = timing.machine()
    assert set(m) == {"model", "chip", "cpus", "ram_gb", "os", "arch"}
    assert isinstance(m["cpus"], int) and m["cpus"] > 0 and m["os"]
    if os.uname().sysname == "Darwin":
        assert m["model"] and m["chip"] and m["ram_gb"] > 0 and m["os"].startswith("macOS")


def test_encode_describe():
    assert encode.describe(encode.FINAL) == "libx264 crf 18 medium"
    assert encode.describe(encode.INTERMEDIATE) == "libx264 crf 8 veryfast"
    assert encode.describe(["-c:v", "h264_videotoolbox", "-b:v", "12M"]) == "h264_videotoolbox"


def test_timing_write_never_fails_the_render(tmp_path, monkeypatch):
    sw = timing.Stopwatch()
    with sw.step("cut"):
        pass
    sw.stop()
    monkeypatch.setattr(timing, "machine", lambda: 1 / 0)
    res = timing.write(tmp_path / "t.json", "render", sw, prj=None, ctx=SimpleNamespace(env={}), sb={}, plan={},
                       engine="ass", encode={}, duration=1.0)
    assert res["file"] is None and "ZeroDivisionError" in res["error"] and res["line"].startswith("Rendered in")
    assert not (tmp_path / "t.json").exists()


def _has_libass() -> bool:
    if not shutil.which("ffmpeg"):
        return False
    r = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True)
    return " subtitles " in r.stdout


@pytest.mark.skipif(not _has_libass(), reason="needs ffmpeg with libass")
def test_preview_writes_timing(tmp_path, monkeypatch):
    from nve import project, resources, stages, storyboard as SB
    from nve.engines import Ctx
    from nve.env import doctor
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(resources, "_FAILED", {})
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "studio.json").write_text(json.dumps({"engines": {"compose": "ass"}}))
    clip = tmp_path / "talk.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=4", "-f", "lavfi",
                    "-i", "sine=f=220:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                    str(clip)], check=True)
    prj = project.create(ws, [clip], name="talk")
    src = prj.meta["sources"][0]["id"]
    words = [{"text": w, "start": round(0.2 + i * 0.4, 2), "end": round(0.5 + i * 0.4, 2), "type": "word"}
             for i, w in enumerate("Xin chào các bạn hôm nay mình chia sẻ".split())]
    tp = prj.p("analysis", "transcripts", f"{src}.json")
    tp.write_text(json.dumps({"engine": "scribe", "words": words}, ensure_ascii=False), encoding="utf-8")
    ctx = Ctx(env=doctor(ws), workspace=ws)
    ctx.project = prj
    ing = stages.ingest(prj, ctx, language="vi")
    digest = hashlib.sha256(prj.p(prj.meta["sources"][0]["path"]).read_bytes()).hexdigest()
    assert ing["sources"][0]["sha256"] == digest   # hashed once at ingest ...
    assert json.loads(prj.p("analysis", "hashes.json").read_text())   # ... and cached for the renders
    stages.plan_draft(prj, ctx)
    sb = prj.load_storyboard()
    sb["output"].update({"width": 360, "height": 640})
    sb["style"]["ban_sfx"] = ["*"]
    prj.storyboard_path.write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    res = stages.preview(prj, ctx, [1.0])
    tm = res["timing"]
    assert "error" not in tm and tm["line"].startswith("Previewed in ")
    d = check_timing_file(Path(tm["file"]), "preview", {"cut", "plan", "compose", "sheet"})
    assert Path(tm["file"]) == prj.p("preview", "timing.json")
    assert d["input"]["sources"][0]["sha256"] == digest and d["input"]["sources"][0]["codec"] == "h264"
    assert d["input"]["storyboard_sha256"] == SB.content_hash(prj.load_storyboard(), full=True)
    assert d["encode"] == {"cut": "libx264 crf 28 ultrafast", "grade": d["encode"]["grade"],
                           "compose": "libx264 crf 26 veryfast"}
    assert d["video"]["engine"] == "ass" and d["hyperframes"] is None and d["ffmpeg"]
    assert set(d["phases"]["cut"]) >= {"denoise", "segments"} and set(d["phases"]["compose"]) == {"render", "stills"}
    assert f"time: {tm['line']}" in prj.p("project.md").read_text()
