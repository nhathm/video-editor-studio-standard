"""Pinned Python dependencies (ADR 049): locks are complete, hashed and shipped; installs fall back cleanly."""
import json
import re
import subprocess
import sys

import pytest

from nve.paths import INSTALL_ROOT

CORE = INSTALL_ROOT / "core"
LOCKS = [CORE / "requirements.txt", CORE / "requirements-whisper.txt"]


def _pins(lock):
    """{package: [lines]} for every requirement line of a uv lock (continuations joined)."""
    text = lock.read_text(encoding="utf-8").replace("\\\n", " ")
    out = {}
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s;]+)", line)
        if m:
            out.setdefault(m.group(1).lower(), []).append(line)
    return out


@pytest.mark.parametrize("lock", LOCKS, ids=lambda p: p.name)
def test_every_pin_is_exact_and_hashed(lock):
    pins = _pins(lock)
    assert pins
    for name, lines in pins.items():
        for line in lines:
            assert "--hash=sha256:" in line, f"{name} has no hash in {lock.name}"


def _version_for(lock, name: str, py: str) -> str | None:
    """The version a lock installs for `name` on Python `py` (markers evaluated with packaging)."""
    from packaging.markers import Marker
    env = {"python_version": py, "python_full_version": py + ".0"}
    for line in _pins(lock).get(name, []):
        req = re.sub(r"\s*--hash=\S+", "", line).strip()
        spec, _, marker = req.partition(";")
        if not marker.strip() or Marker(marker.strip()).evaluate(env):
            return spec.strip().split("==")[1]
    return None


PYTHONS = ["3.10", "3.11", "3.12", "3.13", "3.14"]


def test_tested_versions_are_what_python_312_and_later_get():
    """requirements.in pins the versions the tests run on for Python >= 3.12; the lock must agree."""
    wanted = dict(re.findall(r'^([a-z0-9-]+)==([^\s;]+) ; python_version >= "3.12"', (CORE / "requirements.in").read_text(), re.M))
    assert wanted
    for name, version in wanted.items():
        for py in ("3.12", "3.13", "3.14"):
            assert _version_for(CORE / "requirements.txt", name, py) == version, (name, py)
        for py in ("3.10", "3.11"):
            assert _version_for(CORE / "requirements.txt", name, py), (name, py)


def test_whisper_lock_agrees_with_core_lock():
    """Installing faster-whisper never changes a core package's version."""
    names = set(re.findall(r"^([a-z0-9-]+)", (CORE / "requirements.in").read_text(), re.M))
    assert "faster-whisper" in _pins(CORE / "requirements-whisper.txt")
    for name in names:
        for py in PYTHONS:
            assert _version_for(CORE / "requirements.txt", name, py) == \
                _version_for(CORE / "requirements-whisper.txt", name, py), (name, py)


def test_every_edition_ships_the_locks():
    for f in (INSTALL_ROOT / "editions").glob("*.json"):
        inc = json.loads(f.read_text())["include"]
        assert "core/requirements.txt" in inc and "core/requirements-whisper.txt" in inc, f.name


def test_setup_installs_from_the_lock_with_a_fallback():
    s = (INSTALL_ROOT / "skills" / "nve" / "bin" / "nve-setup").read_text()
    assert '--require-hashes -r "$1"' in s and 'pinned "$NVE_ROOT/core/requirements.txt"' in s
    assert "--upgrade yt-dlp" not in s     # only `nve update-ytdlp` upgrades it, on request


def test_whisper_install_uses_the_lock_then_falls_back(monkeypatch):
    from nve.engines import transcribe as T
    calls = []

    class R:
        def __init__(self, code):
            self.returncode, self.stdout, self.stderr = code, "", "no matching distribution"

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return R(1 if "--require-hashes" in cmd else 0)
    monkeypatch.setattr(subprocess, "run", fake_run)
    T.FasterWhisper._install()
    assert "--require-hashes" in calls[0] and str(CORE / "requirements-whisper.txt") in calls[0]
    assert calls[1][-1] == "faster-whisper" and len(calls) == 2


def test_whisper_install_pinned_success_needs_one_call(monkeypatch):
    from nve.engines import transcribe as T
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: calls.append(cmd) or type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})())
    T.FasterWhisper._install()
    assert len(calls) == 1 and "--require-hashes" in calls[0] and calls[0][0] == sys.executable
