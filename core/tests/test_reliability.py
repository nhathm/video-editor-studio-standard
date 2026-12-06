"""1.0.14 reliability bundle (audit 01 "Now"): gates bound to storyboard content, saved storyboards per render
and `nve diff`, extended QC, credits and the licence list, small fixes."""
import json
from pathlib import Path

import pytest

from nve import storyboard as SB


def _sb():
    return {"schema": "nve.storyboard/1", "template": "core:talking-head", "cut_strategy": "speech",
            "output": {"width": 1080, "height": 1920, "fps": 30},
            "sources": [{"id": "a", "path": "source/x.mov"}],
            "tracks": {"video": [{"src": "a", "in": 0, "out": 2}], "overlay": []}}


# ── A-03: gates and versions bound to content ──
def test_hash_ignores_gate_bookkeeping():
    a = _sb()
    h = SB.content_hash(a)
    SB.set_gate(a, "plan", "t1")
    assert SB.content_hash(a) == h and a[SB.HASH_KEY]["plan"] == h
    a["tracks"]["video"][0]["out"] = 3
    assert SB.content_hash(a) != h


def test_change_after_approval_reopens_gates():
    sb = _sb()
    SB.set_gate(sb, "plan", "t1")
    SB.set_gate(sb, "preview", "t2")
    assert SB.sync_gates(sb) == []
    sb["tracks"]["video"][0]["out"] = 1.5
    assert SB.sync_gates(sb) == ["plan", "preview"]
    assert sb["gates"] == {"plan": None, "preview": None, "final": None} and sb[SB.HASH_KEY] == {}


def test_approving_preview_approves_the_plan_it_shows():
    sb = _sb()
    SB.set_gate(sb, "plan", "t1")
    sb["brief"] = "changed after G1"
    SB.sync_gates(sb)
    SB.set_gate(sb, "preview", "t2")
    assert sb["gates"]["plan"] == "t2" and sb["gates"]["preview"] == "t2"
    assert SB.sync_gates(sb) == []


def test_legacy_gates_without_hash_are_kept():
    sb = _sb()
    sb["gates"] = {"plan": "2026-12-01T10:00", "preview": None, "final": None}
    assert SB.sync_gates(sb) == [] and sb["gates"]["plan"] and sb[SB.HASH_KEY]["plan"] == SB.content_hash(sb)
    assert SB.validate(sb) == []


def test_diff_paths():
    a, b = _sb(), _sb()
    b["tracks"]["video"].append({"src": "a", "in": 3, "out": 4})
    b["output"]["fps"] = 25
    b["brief"] = "x"
    SB.set_gate(b, "plan", "t")
    d = {c["path"]: c for c in SB.diff(a, b)}
    assert d["output.fps"] == {"path": "output.fps", "from": 30, "to": 25}
    assert d["tracks.video[1]"]["to"]["in"] == 3 and "from" not in d["brief"]
    assert not any(p.startswith(("gates", SB.HASH_KEY)) for p in d)


def test_render_refuses_after_change_and_diff_versions(tmp_path, monkeypatch):
    """Project level: refresh reopens, render refuses, saved storyboards are compared by `diff`."""
    from nve import project, stages
    from nve.engines import Ctx
    from nve.paths import NveError
    ws = tmp_path / "ws"
    prj_dir = ws / "projects" / "p"
    for d in project.SUBDIRS:
        (prj_dir / d).mkdir(parents=True, exist_ok=True)
    (prj_dir / "project.json").write_text(json.dumps({"name": "p", "sources": []}))
    prj = project.Project(prj_dir)
    sb = _sb()
    SB.set_gate(sb, "plan", "t1"); SB.set_gate(sb, "preview", "t2")
    prj.storyboard_path.write_text(json.dumps(sb))
    sb["tracks"]["video"][0]["out"] = 1.0
    prj.storyboard_path.write_text(json.dumps(sb))
    ctx = Ctx(env={}, workspace=None)
    with pytest.raises(NveError, match="changed after the user approved"):
        stages.render(prj, ctx)
    assert prj.load_storyboard()["gates"]["preview"] is None
    # two saved versions, then diff
    v1 = _sb()
    (prj.p("renders", "final_v1.storyboard.json")).write_text(json.dumps(v1))
    v2 = _sb(); v2["output"]["fps"] = 25
    (prj.p("renders", "final_v2.storyboard.json")).write_text(json.dumps(v2))
    d = stages.diff(prj, "v1", "final_v2")
    assert d["from"] == "final_v1" and d["to"] == "final_v2" and not d["same"]
    assert [c["path"] for c in d["changes"]] == ["output.fps"]
    assert stages.diff(prj, "1", "v1")["same"]
    with pytest.raises(NveError, match="No saved storyboard for final_v9"):
        stages.diff(prj, "v9")


# ── A-02: extended QC ──
def _prj(tmp_path):
    from nve import project
    d = tmp_path / "ws" / "projects" / "p"
    for s in project.SUBDIRS:
        (d / s).mkdir(parents=True, exist_ok=True)
    (d / "project.json").write_text(json.dumps({"name": "p", "sources": []}))
    return project.Project(d)


def _ff(*args):
    import subprocess
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


@pytest.fixture
def qc_clip(tmp_path):
    """9 s: 1.5 s black, 3 s moving, 3 s frozen frame, 1.5 s moving; sound for 4 s then 5 s of silence."""
    out = tmp_path / "ws" / "projects" / "p" / "renders" / "final_v1.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    fc = ("color=black:s=320x568:r=30:d=1.5[b];testsrc2=s=320x568:r=30:d=3[m];"
          "testsrc2=s=320x568:r=30:d=0.04,loop=loop=90:size=1,setpts=N/30/TB[f];"
          "testsrc2=s=320x568:r=30:d=1.5[e];[b][m][f][e]concat=n=4:v=1:a=0,format=yuv420p[v];"
          "sine=f=330:d=4,apad=whole_dur=9[a]")
    _ff("-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-c:a", "aac", "-t", "9", out)
    return out


def test_qc_finds_black_frozen_silent_and_length(tmp_path, qc_clip):
    from nve import stages
    prj = _prj(tmp_path)
    sb = _sb()
    sb["output"].update({"width": 320, "height": 568})
    sb["tracks"]["video"] = [{"src": "a", "in": 0, "out": 6}]     # planned 6 s, rendered 9 s
    res = stages.qc(prj, qc_clip, sb)
    joined = " ".join(res["issues"])
    assert res["black"] and res["black"][0][0] == 0 and "black picture 0" in joined
    assert any(a >= 4.0 and b - a >= 2.5 for a, b in res["frozen"]) and "picture frozen" in joined
    assert any(a >= 3.5 for a, _ in res["silent"]) and "no sound" in joined
    assert "length 9.0" in joined and "planned 6.0s" in joined
    assert res["planned"]["fps"] == 30 and "fps !=" not in joined
    assert json.loads(prj.p("renders", "final_v1.qc.json").read_text())["frozen"] == res["frozen"]


def test_qc_freeze_on_a_photo_is_fine_and_saved_storyboard_wins(tmp_path, qc_clip):
    from nve import stages
    prj = _prj(tmp_path)
    sb = _sb()
    sb["output"].update({"width": 320, "height": 568})
    sb["sources"] = [{"id": "a", "path": "source/x.mov"}, {"id": "p", "path": "source/p.jpg", "kind": "image"}]
    # the frozen 4.5-7.5 s is a photo; a saved storyboard next to the render wins over the one passed in
    sb["tracks"]["video"] = [{"src": "a", "in": 0, "out": 4.5}, {"src": "p", "in": 0, "out": 3}, {"src": "a", "in": 5, "out": 6.5}]
    qc_clip.with_name("final_v1.storyboard.json").write_text(json.dumps(sb))
    res = stages.qc(prj, qc_clip, _sb())
    joined = " ".join(res["issues"])
    assert res["frozen"] and "picture frozen" not in joined
    assert "length" not in joined and res["storyboard_hash"] == SB.content_hash(sb)
    assert stages._uncovered([0.0, 1.0], [[0.0, 1.0]]) == 0 and stages._uncovered([0.0, 4.0], [[0.0, 1.0]]) == 3.0


# ── E4-01 / D-03: credits and the licence list ──
def test_licences_cover_emoji_project_music_and_unknown(tmp_path, monkeypatch):
    from nve import assetlib, licences
    ws = tmp_path / "ws"
    prj = ws / "projects" / "p"
    noto = ws / "library" / "emoji-noto" / "1f525.json"
    cat_sfx = tmp_path / "cat" / "whoosh.m4a"
    for f in (noto, cat_sfx, prj / "assets" / "bgm_exit.wav", prj / "assets" / "clip.mp3", prj / "voice" / "vo1.wav",
              prj / "assets" / "music" / "song" / "song.m4a"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    (prj / "assets" / "music" / "song" / "meta.json").write_text(json.dumps(
        {"license": "unknown", "credit": "Music from: Song (https://youtu.be/x)"}))
    monkeypatch.setattr(assetlib, "asset_for_path", lambda p: ("sfx/whoosh", {"license": {"id": "CC-BY-4.0"},
                        "attribution": "Whoosh by A (CC BY 4.0)"}) if Path(p).name == "whoosh.m4a" else None)
    sb = _sb()
    sb["tracks"]["audio"] = [{"kind": "bgm", "asset": "assets/bgm_exit.wav", "license": "CC-BY-4.0",
                              "credit": "Exit the Premises, Kevin MacLeod (incompetech.com), CC BY 4.0"},
                             {"kind": "sfx", "asset": "assets/clip.mp3", "at": 1}]
    body = {"bgm": {"path": str(prj / "assets" / "bgm_exit.wav")},
            "sfx": [{"path": str(cat_sfx)}, {"path": str(prj / "assets" / "clip.mp3")},
                    {"path": str(prj / "voice" / "vo1.wav"), "kind": "voice"}], "stamps": []}
    cover = {"stamps": [{"emoji": [{"cp": "1f525", "path": str(noto)}]}]}
    recs = licences.used([body, cover], sb, prj, ws)
    by = {r["file"]: r for r in recs}
    assert by["bgm_exit.wav"]["license"] == "CC-BY-4.0" and by["whoosh.m4a"]["id"] == "sfx/whoosh"
    assert by["clip.mp3"]["license"] == "unknown" and by["vo1.wav"]["license"] == "own"
    assert by["1f525.json"] == {"kind": "emoji", "file": "1f525.json", "license": "CC-BY-4.0", "credit": licences.NOTO}
    lines = licences.credits(recs)
    assert lines == ["Exit the Premises, Kevin MacLeod (incompetech.com), CC BY 4.0", "Whoosh by A (CC BY 4.0)",
                     licences.NOTO]
    warn = licences.warnings(recs)
    assert len(warn) == 1 and "clip.mp3: licence unknown" in warn[0]
    # music taken from a link: licence unknown, its credit line still goes out
    song = licences.used([{"bgm": {"path": str(prj / "assets" / "music" / "song" / "song.m4a")}}], _sb(), prj, ws)
    assert song[0]["license"] == "unknown" and licences.credits(song) == ["Music from: Song (https://youtu.be/x)"]
    assert SB.validate(sb) == []


def test_qc_keeps_the_asset_list_on_a_rerun(tmp_path, qc_clip):
    from nve import stages
    prj = _prj(tmp_path)
    recs = [{"kind": "music", "file": "a.mp3", "license": "unknown", "credit": None}]
    first = stages.qc(prj, qc_clip, None, assets=recs)
    assert first["assets"] == recs and "licence unknown" in first["warnings"][0] and "licence warning" in first["summary"]
    again = stages.qc(prj, qc_clip)
    assert again["assets"] == recs and again["warnings"] == first["warnings"]


# ── C-06: the hook finds a Python on every OS ──
def _guard(payload: dict, path: str) -> int:
    import os
    import subprocess
    from nve.paths import INSTALL_ROOT
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(INSTALL_ROOT), "PATH": path}
    env.pop("NVE_DEV", None)
    return subprocess.run(["/bin/bash", str(INSTALL_ROOT / "hooks" / "guard.sh")], input=json.dumps(payload),
                          text=True, env=env, capture_output=True).returncode


def test_hook_runs_through_the_launcher_with_python_or_without(tmp_path):
    import sys
    from nve.paths import INSTALL_ROOT
    hooks = json.loads((INSTALL_ROOT / "hooks" / "hooks.json").read_text())
    cmd = hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert cmd.startswith("bash ") and "guard.sh" in cmd and "python3" not in cmd
    bad = {"tool_name": "Write", "tool_input": {"file_path": str(INSTALL_ROOT / "core" / "x.py")}}
    # only "python" on PATH (Windows): still blocks
    only = tmp_path / "bin"
    only.mkdir()
    (only / "python").symlink_to(sys.executable)
    assert _guard(bad, str(only)) == 2
    assert _guard({"tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "x.py")}}, str(only)) == 0
    # no Python at all: lets the call through instead of failing every tool call
    assert _guard(bad, str(tmp_path / "none")) == 0


# ── C-02 / E7-02: fewer permission prompts, rule numbers ──
def test_skill_allows_its_cli_and_avoids_scary_shell():
    import re
    from nve.paths import INSTALL_ROOT
    skill = INSTALL_ROOT / "skills" / "nve"
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    head = re.match(r"---\n(.*?)\n---\n", text, re.S).group(1)
    allowed = next(l for l in head.splitlines() if l.startswith("allowed-tools: "))
    assert 'Bash("${CLAUDE_SKILL_DIR}/bin/nve" *)' in allowed and "nve-setup" in allowed
    assert "nve guides" in text and "`nve where`" in text
    for md in [skill / "SKILL.md", *sorted((skill / "references").glob("*.md"))]:
        body = md.read_text(encoding="utf-8")
        assert not re.search(r"```(?:bash|sh)?\n[^`]*\bfor \w+ in\b", body), f"{md.name}: shell loop for the user to allow"
        assert "find / " not in body.replace("(no `find /`", ""), md.name
    rules = [int(n) for n in re.findall(r"^(\d+)\. ", text.split("## Hard rules", 1)[1].split("\n## ", 1)[0], re.M)]
    assert rules == list(range(1, len(rules) + 1)), rules


def test_guides_lists_first_lines(tmp_path):
    from nve import cli
    assert cli.guides(tmp_path) == []
    (tmp_path / "pro" / "skills").mkdir(parents=True)
    (tmp_path / "pro" / "skills" / "b.md").write_text("# B\n" + "x\n" * 20)
    (tmp_path / "pro" / "skills" / "a.md").write_text("# A guide\nwhen: y\n")
    g = cli.guides(tmp_path, lines=3)
    assert [x["file"].rsplit("/", 1)[-1] for x in g] == ["a.md", "b.md"] and g[1]["head"] == "# B\nx\nx"


# ── small fixes: A-05, B-13, E6-02, C-15 ──
def test_output_fps_follows_the_source():
    from nve.stages import output_fps
    assert [output_fps(f) for f in (23.976, 24, 25, 29.97, 30, 50, 59.94, 60, 120, 0)] == [24, 24, 25, 30, 30, 25, 30, 30, 30, 30]
    assert output_fps(20.2, vfr=True) == 30 and output_fps(24, vfr=True) == 30   # phone VFR: a 30 fps clip with drops
    from nve.paths import INSTALL_ROOT
    for t in (INSTALL_ROOT / "templates" / "core").glob("*/template.json"):
        assert "fps" not in json.loads(t.read_text()).get("defaults", {}).get("output", {}), t


def test_doctor_checks_drive_on_the_computer(monkeypatch):
    from nve import drive, env
    monkeypatch.setattr(drive, "find_rclone", lambda: "/usr/bin/rclone")
    monkeypatch.setattr(drive, "status", lambda: {"ready": False, "reason": "not signed in"})
    assert env.drive_state("claude-code", True) == "not signed in" and env.drive_state("shell", True) == "not signed in"
    assert env.drive_state("cloud", True) is None and env.drive_state("claude-code", False) is None


def test_sheet_label_draws_vietnamese(tmp_path):
    from PIL import Image
    from nve import stages
    still = tmp_path / "s.jpg"
    Image.new("RGB", (90, 160), (0, 0, 0)).save(still)
    font = stages._label_font()
    assert hasattr(font, "path") and "BeVietnam" in font.path
    # a missing glyph draws as the same box for every letter: Ả and B would come out the same width
    assert font.getbbox("Ả")[2] != font.getbbox("W")[2]
    assert stages.make_sheet([still, still], ["cover", 1.5], tmp_path / "sheet.jpg").exists()


def test_labels_keep_english_terms():
    from nve import effects, transitions
    assert transitions.XFADE["crossfade"]["label"]["vi"] == "Crossfade" and transitions.XFADE["wipe"]["label"]["vi"] == "Wipe"
    labels = {k: v["label"]["vi"] for k, v in effects.EFFECTS.items()} if hasattr(effects, "EFFECTS") else {}
    if labels:
        assert labels["focus-lines"] == "Focus lines" and labels["burst"] == "Burst"
