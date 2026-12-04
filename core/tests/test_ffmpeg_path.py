"""Homebrew ffmpeg-full (keg-only, the build with libass) is put first on PATH by the launcher (ADR 053)."""
import os
import subprocess

import pytest

from nve.paths import INSTALL_ROOT

BIN = INSTALL_ROOT / "skills" / "nve" / "bin"
pytestmark = pytest.mark.skipif(os.name == "nt", reason="bash launcher test")


@pytest.fixture
def keg(tmp_path):
    d = tmp_path / "ffmpeg-full" / "bin"
    d.mkdir(parents=True)
    for tool in ("ffmpeg", "ffprobe"):
        f = d / tool
        f.write_text('#!/bin/sh\necho "ffmpeg version 99.0-keg"\n[ "$1" = "-hide_banner" ] && echo " .. subtitles  V->V  Render text subtitles"\nexit 0\n')
        f.chmod(0o755)
    return d


def _bash(script, env):
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, check=True).stdout


def test_keg_goes_first_on_path_once(keg):
    env = {"PATH": "/usr/bin:/bin", "NVE_FFMPEG_DIR": str(keg), "HOME": str(keg.parent)}
    out = _bash(f'. "{BIN}/ffmpeg-path.sh"; nve_ffmpeg_path; nve_ffmpeg_path; command -v ffmpeg; echo "$PATH"', env)
    found, path = out.split()
    assert found == str(keg / "ffmpeg")
    assert path.split(":").count(str(keg)) == 1 and path.endswith("/usr/bin:/bin")


def test_no_keg_leaves_path_alone(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "NVE_FFMPEG_DIR": str(tmp_path / "none"), "HOME": str(tmp_path)}
    out = _bash(f'. "{BIN}/ffmpeg-path.sh"; nve_ffmpeg_path || echo none; echo "$PATH"', env)
    if not any(os.path.exists(f"{p}/ffmpeg-full/bin/ffmpeg") for p in ("/opt/homebrew/opt", "/usr/local/opt")):
        assert out.split() == ["none", "/usr/bin:/bin"]


def test_launcher_runs_nve_with_the_keg_ffmpeg(keg, tmp_path):
    env = {**os.environ, "NVE_FFMPEG_DIR": str(keg), "HOME": str(tmp_path / "home")}
    r = subprocess.run([str(BIN / "nve"), "doctor"], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert "ffmpeg 99.0-keg" in r.stdout, r.stdout + r.stderr


def test_doctor_says_how_to_get_libass():
    from nve.env import format_report
    d = {"nve_version": "x", "runtime": "local", "edition": {"tier": "standard"}, "level": "L0", "node": None,
         "opencv": False, "tools": {"ffmpeg": "9.0.2", "libass": False}, "keys": {"elevenlabs": False, "heygen": None}}
    assert "brew install ffmpeg-full" in format_report(d)
    d["tools"]["libass"] = True
    assert "ffmpeg-full" not in format_report(d)
