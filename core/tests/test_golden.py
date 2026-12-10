"""Golden end-to-end renders (ADR 050): the real pipeline ingest -> plan -> refresh -> render with the ASS
compose engine on small synthetic inputs, compared with stored results.

- talking-head: an 8 s clip with a tone and two pauses, a fixed transcript (no transcription engine runs),
  speech cuts, captions and a cover prepended as the first second.
- slideshow: three photos, a crossfade and a cut effect, a hook title, a stamp and bundled music.

Checked: duration ±0.1 s, loudness ±1 LU, QC without issues, no warnings (so nothing was fetched over the
network: SFX are banned and the npm registry points nowhere), and SSIM >= 0.90 for frames at fixed output
times (allows font hinting and encoder differences between macOS and Linux, catches wrong cuts or missing
overlays). Regenerate after an intended visual change:

    cd core && NVE_UPDATE_GOLDEN=1 ../.venv/bin/python -m pytest -q tests/test_golden.py
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

GOLDEN = Path(__file__).parent / "golden"
UPDATE = os.environ.get("NVE_UPDATE_GOLDEN") == "1"
SSIM_MIN = 0.90


def _has_libass() -> bool:
    if not shutil.which("ffmpeg"):
        return False
    r = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True)
    return " subtitles " in r.stdout


pytestmark = pytest.mark.skipif(not _has_libass(), reason="needs ffmpeg with libass")


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


@pytest.fixture
def offline_ws(tmp_path, monkeypatch):
    """A workspace pinned to the ASS engine, with no home cache."""
    from nve import resources
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(resources, "_FAILED", {})
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "studio.json").write_text(json.dumps({"engines": {"compose": "ass"}}))
    return ws


def _ctx(ws, prj):
    from nve.engines import Ctx
    from nve.env import doctor
    ctx = Ctx(env=doctor(ws), workspace=ws)
    ctx.project = prj
    return ctx


def _no_sfx(sb):
    """No sound effects in the golden render (ADR 055: "*" bans every SFX, cue or file)."""
    sb.setdefault("style", {})["ban_sfx"] = ["*"]


def _save_and_render(prj, ctx, sb):
    from nve import stages
    prj.storyboard_path.write_text(json.dumps(sb, ensure_ascii=False), encoding="utf-8")
    ctx.storyboard = sb
    ref = stages.refresh(prj, ctx)
    assert not ref.get("lint"), ref.get("lint")
    return stages.render(prj, ctx, force=True)


def _ssim(a: Path, b: Path) -> float:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(a), "-i", str(b), "-lavfi", "ssim", "-f", "null", "-"],
                       capture_output=True, text=True)
    return float(re.search(r"All:([\d.]+)", r.stderr).group(1))


def _check(name: str, res: dict, times: list[float], tmp_path: Path):
    final = Path(res["final"])
    qc = res["qc"]
    assert res["engine"] == "ass" and res["warnings"] == [], res["warnings"]
    assert qc["issues"] == [], qc["issues"]
    gdir = GOLDEN / name
    frames = {}
    for t in times:
        out = tmp_path / f"{name}_{t:.2f}.png"
        ff("-i", final, "-ss", f"{t}", "-frames:v", "1", out)   # output seeking: frame-accurate
        frames[t] = out
    if UPDATE:
        gdir.mkdir(parents=True, exist_ok=True)
        for old in gdir.glob("*.jpg"):
            old.unlink()
        for t, f in frames.items():
            ff("-i", f, "-q:v", "3", gdir / f"t{t:.2f}.jpg")
        (gdir / "expected.json").write_text(json.dumps(
            {"duration": qc["duration"], "lufs": qc["lufs"], "size": [qc["width"], qc["height"]],
             "times": times}, indent=2) + "\n")
        pytest.skip(f"golden {name} updated")
    exp = json.loads((gdir / "expected.json").read_text())
    assert exp["times"] == times
    assert [qc["width"], qc["height"]] == exp["size"]
    assert abs(qc["duration"] - exp["duration"]) <= 0.1, (qc["duration"], exp["duration"])
    assert abs(qc["lufs"] - exp["lufs"]) <= 1.0, (qc["lufs"], exp["lufs"])
    for t, f in frames.items():
        s = _ssim(f, gdir / f"t{t:.2f}.jpg")
        assert s >= SSIM_MIN, f"{name} frame at {t}s differs from the golden one (SSIM {s:.3f})"


def test_golden_talking_head(offline_ws, tmp_path):
    from nve import project, stages
    clip = tmp_path / "talk.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=8", "-f", "lavfi", "-i", "sine=f=220:d=8",
       "-af", "volume=enable='between(t,2.6,3.4)+between(t,5.6,6.2)':volume=0",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", clip)
    prj = project.create(offline_ws, [clip], name="talk")
    src = prj.meta["sources"][0]["id"]
    words, t = [], 0.2
    for w in "Xin chào các bạn hôm nay mình chia sẻ cách uống trà sữa không lo tăng cân nhé".split():
        t = 3.4 if 2.6 <= t < 3.4 else 6.2 if 5.6 <= t < 6.2 else t
        words.append({"text": w, "start": round(t, 2), "end": round(t + 0.35, 2), "type": "word"})
        t += 0.42
    tp = prj.p("analysis", "transcripts", f"{src}.json")
    tp.parent.mkdir(parents=True, exist_ok=True)
    tp.write_text(json.dumps({"engine": "scribe", "words": words}, ensure_ascii=False), encoding="utf-8")
    ctx = _ctx(offline_ws, prj)
    ing = stages.ingest(prj, ctx, language="vi")
    assert ing["suggested_strategy"] == "speech" and ing["sources"][0]["words"] == len(words)
    stages.plan_draft(prj, ctx)
    sb = prj.load_storyboard()
    sb["output"].update({"width": 360, "height": 640})
    sb["cover"] = {"at": 1.0, "text": "TRÀ SỮA *KHÔNG LO*", "prepend": True}
    _no_sfx(sb)
    res = _save_and_render(prj, ctx, sb)
    assert res["cut_engine"] == "ffmpeg" and res.get("cover_prepended_s") == 1.0 and Path(res["cover"]).exists()
    # ADR 051: the cover is joined by stream copy (the body is encoded once), scratch is freed after a clean QC
    assert res["cover_join"] == "copy"
    assert [x for x in res["cleaned"]["removed"] if x.startswith("segs_")] and not list(prj.p("work").glob("segs_*"))
    assert not list(prj.p("work").glob("*_body.mp4"))
    assert prj.p("work", "scripts").is_dir()
    left = stages.clean(prj)
    assert "cut.mp4" in left["removed"] and left["freed_mb"] > 0
    assert sorted(x.name for x in prj.p("work").iterdir()) == ["scripts"] and Path(res["final"]).exists()
    # B0 (1.0.16): every render writes its timing next to the video, names its input by sha256, says it in project.md
    from test_timing import check_timing_file
    tm = res["timing"]
    assert "error" not in tm and Path(tm["file"]) == prj.p("renders", "final_v1.timing.json")
    d = check_timing_file(Path(tm["file"]), "render", {"cut", "plan", "compose", "cover", "brand", "qc"})
    import hashlib
    assert d["input"]["sources"][0]["sha256"] == hashlib.sha256(prj.p(prj.meta["sources"][0]["path"]).read_bytes()).hexdigest()
    assert d["encode"] == {"cut": "libx264 crf 8 veryfast", "grade": d["encode"]["grade"], "compose": "libx264 crf 18 medium",
                           "cover_join": "copy", "final": "copy"}
    assert d["output"] == "final_v1.mp4" and d["video"]["duration"] == res["qc"]["duration"] and d["video"]["cover"]
    assert f"time: {tm['line']}" in prj.p("project.md").read_text()
    _check("talking-head", res, [0.5, 2.0, 4.75, 7.0], tmp_path)


def test_golden_slideshow(offline_ws, tmp_path):
    from nve import project, stages
    imgs = []
    for i, src in enumerate(["testsrc=s=720x1280", "smptebars=s=720x1280", "rgbtestsrc=s=720x1280"]):
        p = tmp_path / f"p{i}.png"
        ff("-f", "lavfi", "-i", src, "-frames:v", "1", p)
        imgs.append(p)
    prj = project.create(offline_ws, imgs, name="slides")
    ctx = _ctx(offline_ws, prj)
    ing = stages.ingest(prj, ctx)
    assert ing["suggested_strategy"] == "visual"
    stages.plan_draft(prj, ctx)
    sb = prj.load_storyboard()
    sb["output"].update({"width": 360, "height": 640})
    ids = [s["id"] for s in sb["sources"]]
    sb["tracks"]["video"] = [{"src": ids[0], "in": 0, "out": 2.0},
                             {"src": ids[1], "in": 0, "out": 2.0, "transition": "crossfade"},
                             {"src": ids[2], "in": 0, "out": 2.0, "transition": "zoom-punch"}]
    sb["tracks"]["overlay"] = [{"block": "core:hook.title", "start": 0.0, "end": 1.8, "props": {"text": "ẢNH *ĐẸP*|MỖI NGÀY"}},
                               {"block": "core:stamp.slam", "start": 3.0, "end": 4.6, "props": {"text": "GIẢM 50%"}}]
    sb["tracks"]["audio"] = [{"kind": "bgm", "asset": "lib:bgm/carefree", "volume": 0.9}]
    _no_sfx(sb)
    res = _save_and_render(prj, ctx, sb)
    assert any("Kevin MacLeod" in c for c in res.get("credits", []))
    _check("slideshow", res, [0.8, 2.0, 3.8, 5.5], tmp_path)
