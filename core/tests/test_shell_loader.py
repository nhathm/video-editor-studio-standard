"""The claude.ai loader block in shells/nve/SKILL.md (ADR 045), run for real against a small local git repo:
current tag when it runs, previous when it does not, the cached copy when GitHub is unreachable."""
import importlib.util
import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from nve.paths import INSTALL_ROOT

pytestmark = pytest.mark.skipif(not shutil.which("git") or not shutil.which("bash"), reason="needs git and bash")


def loader_block() -> str:
    text = (INSTALL_ROOT / "shells" / "nve" / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"```bash\n(   # nve loader.*?)\n   ```", text, re.S)
    assert m, "loader block not found in shells/nve/SKILL.md"
    return textwrap.dedent(m.group(1))


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   cwd=cwd, check=True, capture_output=True, text=True)


def set_channel(repo: Path, current: str, previous: str | None):
    git("checkout", "-q", "channel", cwd=repo)
    (repo / "channel.json").write_text(json.dumps({"current": current, "previous": previous}))
    git("add", "channel.json", cwd=repo)
    git("commit", "-q", "-m", f"channel {current}", cwd=repo)
    git("checkout", "-q", "main", cwd=repo)


@pytest.fixture
def origin(tmp_path):
    """Tags v1.0.1 and v1.0.2 run; v1.0.3 is broken (its nve exits 1). `stable` = v1.0.2."""
    repo = tmp_path / "origin"
    (repo / "skills/nve/bin").mkdir(parents=True)
    git("init", "-q", "-b", "main", cwd=repo)
    for v, ok in (("1.0.1", True), ("1.0.2", True), ("1.0.3", False)):
        body = f'echo "{v}"' if ok else "exit 1"
        (repo / "skills/nve/bin/nve").write_text(f"#!/usr/bin/env bash\n{body}\n")
        git("add", "-A", cwd=repo)
        git("commit", "-q", "-m", v, cwd=repo)
        git("tag", f"v{v}", cwd=repo)
        if v == "1.0.2":
            git("branch", "stable", cwd=repo)
    git("checkout", "-q", "--orphan", "channel", cwd=repo)
    git("rm", "-rq", "--cached", ".", cwd=repo)
    shutil.rmtree(repo / "skills")
    (repo / "channel.json").write_text(json.dumps({"current": "v1.0.2", "previous": "v1.0.1"}))
    git("add", "channel.json", cwd=repo)
    git("commit", "-q", "-m", "channel", cwd=repo)
    git("checkout", "-q", "-f", "main", cwd=repo)
    return repo


def run(url: str, dest: Path) -> str:
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(dest.parent),
           "NVE_URL": url, "NVE_REPO": str(dest)}
    r = subprocess.run(["bash", "-c", loader_block()], env=env, capture_output=True, text=True, timeout=60)
    return re.search(r"NVE_STATUS=(.*)", r.stdout).group(1).strip()


def version(dest: Path) -> str:
    return subprocess.run(["bash", str(dest / "skills/nve/bin/nve")], capture_output=True, text=True).stdout.strip()


def test_fresh_install_takes_the_current_tag(origin, tmp_path):
    dest = tmp_path / "r"
    assert run(f"file://{origin}", dest) == "ok v1.0.2"
    assert version(dest) == "1.0.2" and (tmp_path / "r.tag").read_text().strip() == "v1.0.2"
    assert not (tmp_path / "r.new").exists() and not (tmp_path / "r.channel").exists()


def test_same_tag_is_not_downloaded_again(origin, tmp_path):
    dest = tmp_path / "r"
    run(f"file://{origin}", dest)
    (dest / "marker").write_text("x")
    assert run(f"file://{origin}", dest) == "ok v1.0.2"
    assert (dest / "marker").exists()


def test_broken_release_falls_back_to_previous(origin, tmp_path):
    dest = tmp_path / "r"
    set_channel(origin, "v1.0.3", "v1.0.1")
    assert run(f"file://{origin}", dest) == "ok v1.0.1"
    assert version(dest) == "1.0.1"


def test_broken_release_keeps_the_working_copy(origin, tmp_path):
    dest = tmp_path / "r"
    run(f"file://{origin}", dest)
    (dest / "marker").write_text("x")
    set_channel(origin, "v1.0.3", "v1.0.2")
    assert run(f"file://{origin}", dest) == "ok v1.0.2"
    assert (dest / "marker").exists()


def test_unreachable_keeps_the_cached_copy(origin, tmp_path):
    dest = tmp_path / "r"
    run(f"file://{origin}", dest)
    assert run(f"file://{tmp_path / 'gone'}", dest) == "kept v1.0.2"
    assert version(dest) == "1.0.2"


def test_unreachable_without_a_copy_is_none(tmp_path):
    assert run(f"file://{tmp_path / 'gone'}", tmp_path / "r") == "none"


def test_repo_without_channel_uses_stable(origin, tmp_path):
    git("branch", "-D", "channel", cwd=origin)
    dest = tmp_path / "r"
    assert run(f"file://{origin}", dest) == "ok stable"
    assert version(dest) == "1.0.2"


# ---- build/release.py writes the channel branch without touching the working tree ----

def test_release_set_channel(origin):
    path = INSTALL_ROOT / "build" / "release.py"
    if not path.exists():
        pytest.skip("build/release.py is not part of this edition")
    spec = importlib.util.spec_from_file_location("build_release", path)
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)
    head = (origin / "skills/nve/bin/nve").read_text()
    release.set_channel(origin, "v1.0.3", "v1.0.2")
    assert release.read_channel(origin) == {"current": "v1.0.3", "previous": "v1.0.2"}
    assert (origin / "skills/nve/bin/nve").read_text() == head
    assert release.tags(origin)[:2] == ["v1.0.3", "v1.0.2"]
    with pytest.raises(SystemExit):
        release.set_channel(origin, "v9.9.9", None)
