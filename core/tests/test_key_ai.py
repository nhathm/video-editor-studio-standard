"""Pro key engines (nve.engines.key_ai): IBK green-screen keyer, matte refinement, mode routing, edition gate."""
import json
import shutil
import subprocess

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from nve import edition  # noqa: E402
from nve import engines as E  # noqa: E402
from nve.engines import key_ai, vision  # noqa: E402
from nve.paths import INSTALL_ROOT  # noqa: E402

SCREEN = (29, 117, 78)


def _green_frame(h=320, w=180):
    """Uneven green screen (brighter at the top) with a dark 'person' block and a soft edge on its right side."""
    f = np.zeros((h, w, 3), np.float32)
    shade = np.linspace(1.15, 0.85, h)[:, None]
    f[:] = np.array(SCREEN, np.float32) * shade[..., None]
    person = np.zeros((h, w), np.uint8)
    person[80:, 50:130] = 255
    f[80:, 50:130] = (60, 45, 40)
    # a half-transparent hair edge: 50 % person colour, 50 % screen
    f[80:, 130:136] = 0.5 * np.array((60, 45, 40)) + 0.5 * f[80:, 130:136]
    return f.clip(0, 255).astype(np.uint8), cv2.GaussianBlur(person, (0, 0), 3)


def test_ibk_keys_screen_out_and_keeps_the_person():
    f, matte = _green_frame()
    st = key_ai.IbkState(SCREEN)
    out = key_ai.ibk_frame(f, matte, st, cv2, np, 0.25)
    a = out[..., 3]
    assert a[200, 90] > 245            # inside the person: solid
    assert a[30, 20] < 5 and a[200, 10] < 5   # screen, also where it is darker
    edge = a[200, 131:135]
    assert 40 < edge.mean() < 230      # the soft edge stays soft
    r, g, b = (out[200, 131:135, i].astype(int) for i in range(3))
    assert (g <= np.maximum(r, b) + 1).all()   # despilled
    assert st.plate is not None and st.n == 1


def test_ibk_without_a_person_returns_an_empty_frame():
    f, _ = _green_frame()
    out = key_ai.ibk_frame(f, np.zeros(f.shape[:2], np.uint8), key_ai.IbkState(SCREEN), cv2, np, 0.25)
    assert out[..., 3].max() == 0


def test_ibk_smooths_the_edge_over_still_frames():
    f, matte = _green_frame()
    st = key_ai.IbkState(SCREEN)
    key_ai.ibk_frame(f, matte, st, cv2, np, 0.25)
    first = st.prev_a.copy()
    key_ai.ibk_frame(f, matte, st, cv2, np, 0.25)
    assert np.abs(st.prev_a - first).max() < 0.05


def test_refine_matte_drops_regions_outside_the_allowed_area():
    f = np.full((200, 120, 3), 128, np.uint8)
    m = np.zeros((200, 120), np.uint8)
    m[100:, 40:80] = 255    # the person
    m[10:30, 5:25] = 255    # a toy on a shelf the AI picked up
    allow = np.zeros_like(m)
    allow[100:, 40:80] = 255
    out = key_ai.refine_matte(f, m, key_ai.MatteState(), cv2, np, 0.25, allow)
    assert out[150, 60, 3] > 240 and out[20, 15, 3] < 10
    assert (out[..., :3] == f).all()   # plain background: colours untouched


def test_largest_region_keeps_one_blob():
    m = np.zeros((100, 100), np.uint8)
    m[40:90, 30:70] = 255
    m[5:10, 5:10] = 255
    out = key_ai.largest_region(cv2, np, m)
    assert out[60, 50] == 255 and out[7, 7] == 0


def test_work_size_caps_the_short_side():
    assert key_ai._work_size(1080, 1920) == (540, 960)
    assert key_ai._work_size(360, 640) == (360, 640)


def test_key_chain_puts_the_pro_engines_first():
    chain = json.loads((INSTALL_ROOT / "engines.json").read_text())["chains"]["key"]
    assert chain.index("ibk") < chain.index("keyfill") < chain.index("greenkey")
    assert chain.index("matanyone2") < chain.index("vision") < chain.index("hfmatte")


def _fake(eid, modes):
    class Eng(E.Engine):
        id, capability = eid, "key"

        def run(self, job, ctx):
            return {"out": job["out"], "frames": 1}
    Eng.modes = modes
    return Eng


@pytest.mark.parametrize("mode,winner", [(None, "chroma1"), ("chroma", "chroma1"), ("matte", "matte1")])
def test_router_runs_only_engines_of_the_job_mode(monkeypatch, tmp_path, mode, winner):
    engs = [_fake("matte1", ("matte",)), _fake("chroma1", ("chroma",))]
    monkeypatch.setattr(E, "_registry", lambda: {f"key.{e.id}": e for e in engs})
    (tmp_path / "engines.json").write_text(json.dumps({"chains": {"key": ["matte1", "chroma1"]}}))
    monkeypatch.setattr(E, "INSTALL_ROOT", tmp_path)
    ctx = E.Ctx(env={}, workspace=None)
    job = {"src": "a.mp4", "out": "b.webm", "width": 8, "height": 8, "fps": 30, **({"mode": mode} if mode else {})}
    assert E.run_capability("key", job, ctx)["engine"] == winner
    assert ctx.notes == []   # an engine of the other mode is not a fallback worth a note


def test_ai_key_engines_need_the_pro_edition(monkeypatch):
    monkeypatch.setattr(edition, "has", lambda f: False)
    ctx = E.Ctx(env={"opencv": True, "node": {"bin_dir": "/x"}}, workspace=None)
    for cls in key_ai.ENGINES:
        ok, why = cls().available(ctx)
        assert not ok and why.code == "not_installed"


def test_other_editions_skip_the_ai_engines_without_a_note(monkeypatch, tmp_path):
    """Standard / Premium: a green-screen render must not say 'skipped ibk (Pro edition)'."""
    class Plain(E.Engine):
        id, capability, modes = "plain", "key", ("chroma",)

        def run(self, job, ctx):
            return {"out": job["out"], "frames": 1}
    monkeypatch.setattr(edition, "has", lambda f: False)
    monkeypatch.setattr(E, "_registry", lambda: {"key.ibk": key_ai.Ibk, "key.plain": Plain})
    (tmp_path / "engines.json").write_text(json.dumps({"chains": {"key": ["ibk", "plain"]}}))
    monkeypatch.setattr(E, "INSTALL_ROOT", tmp_path)
    ctx = E.Ctx(env={"opencv": True}, workspace=None)
    res = E.run_capability("key", {"src": "a", "out": "b", "width": 8, "height": 8, "fps": 30}, ctx)
    assert res["engine"] == "plain" and ctx.notes == []


def test_vision_needs_macos(monkeypatch):
    monkeypatch.setattr(vision.sys, "platform", "linux")
    assert "macOS" in vision.unavailable()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_constant_rate_passes_a_constant_rate_file_through(tmp_path):
    v = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x64:r=30:d=1", "-pix_fmt", "yuv420p",
                    str(v)], check=True)
    assert key_ai.constant_rate(str(v), 30, tmp_path) == str(v)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_constant_rate_retimes_a_variable_rate_file(tmp_path):
    v = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x64:r=30:d=2", "-vf",
                    "select='not(mod(n\\,3))+lt(n\\,20)',setpts=N/30/TB*(1+gt(N\\,20))", "-fps_mode", "vfr",
                    "-pix_fmt", "yuv420p", str(v)], check=True)
    out = key_ai.constant_rate(str(v), 30, tmp_path)
    if out == str(v):
        pytest.skip("ffmpeg wrote this test file at a constant rate")
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=r_frame_rate,avg_frame_rate", "-of", "csv=p=0",
                        out], capture_output=True, text=True).stdout.strip().split(",")
    assert r[0] == r[1] == "30/1"
