"""The whisper model mirror on GitHub (nve.resources): sparse fetch, joined parts, checksums."""


def test_resources_sparse_fetch_join_and_checksums(tmp_path, monkeypatch):
    import hashlib
    import json
    import shutil
    import subprocess

    import pytest
    from nve import resources
    from nve.paths import NveError
    blob = bytes(range(256)) * 100
    repo = tmp_path / "res"
    d = repo / "thing" / "v1"
    d.mkdir(parents=True)
    (repo / "other").mkdir()
    (repo / "other" / "big.bin").write_bytes(b"z" * 5000)
    parts = {"model.bin.part-aa": blob[:10000], "model.bin.part-ab": blob[10000:]}
    for n, b in parts.items():
        (d / n).write_bytes(b)
    (d / "config.json").write_text("{}")
    sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
    files = {n: sha(b) for n, b in parts.items()}
    files.update({"config.json": sha(b"{}"), "model.bin": sha(blob)})
    cat = tmp_path / "resources.json"
    cat.write_text(json.dumps({"thing": {"version": "v1", "repo": f"file://{repo}", "path": "thing/v1",
                                         "join": {"model.bin": sorted(parts)}, "files": files}}))
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
    g("init", "-q"); g("add", "-A"); g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "m")
    monkeypatch.setattr(resources, "CATALOG", cat)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    out = resources.fetch("thing")
    assert (out / "model.bin").read_bytes() == blob and (out / "config.json").exists() and resources.is_cached("thing")
    assert not (out / "model.bin.part-aa").exists()
    shutil.rmtree(out)
    (d / "model.bin.part-ab").write_bytes(b"x" + blob[10001:])
    g("commit", "-qam", "bad")
    with pytest.raises(NveError):
        resources.fetch("thing")


def test_faster_whisper_uses_git_mirror_when_hugging_face_is_blocked(monkeypatch):
    from nve.engines import Ctx
    from nve.engines import transcribe as T
    monkeypatch.delenv("NVE_WHISPER_MODEL", raising=False)
    monkeypatch.setattr(T.resources, "is_cached", lambda rid: False)
    blocked = lambda net: T.FasterWhisper._model_blocked(Ctx(env={"network": net}, workspace=None))  # noqa: E731
    assert blocked({"huggingface.co": True}) is None
    assert blocked({"huggingface.co": False, "github.com": True}) is None          # mirror serves it
    assert "blocked" in blocked({"huggingface.co": False, "github.com": False})
    monkeypatch.setattr(T, "_mirror", lambda: False)
    assert "blocked" in blocked({"huggingface.co": False, "github.com": True})


# ---- npm-package resources (ADR 047): assets nve may use but never ships, e.g. the Pixabay SFX ----

def _npm_setup(tmp_path, monkeypatch, *, corrupt=False):
    import base64
    import hashlib
    import io
    import json
    import tarfile

    from nve import resources
    sounds = {"pop.mp3": b"POP" * 50, "whoosh.mp3": b"WH" * 80}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, data in {**{f"package/dist/sfx/{n}": b for n, b in sounds.items()},
                           "package/package.json": b'{"version": "1.2.3"}', "package/other.txt": b"x"}.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    tgz = buf.getvalue()
    reg = tmp_path / "registry" / "pkg" / "-"
    reg.mkdir(parents=True)
    (reg / "pkg-1.2.3.tgz").write_bytes(tgz if not corrupt else tgz[:-1] + b"!")
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(tgz).digest()).decode()
    cat = tmp_path / "resources.json"
    cat.write_text(json.dumps({"sfx-test": {
        "version": "pkg-1.2.3", "npm": {"package": "pkg", "version": "1.2.3", "integrity": integrity,
                                         "path": "package/dist/sfx"},
        "files": {n: hashlib.sha256(b).hexdigest() for n, b in sounds.items()}}}))
    monkeypatch.setattr(resources, "CATALOG", cat)
    monkeypatch.setattr(resources, "_FAILED", {})
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NVE_NPM_REGISTRY", f"file://{tmp_path / 'registry'}")
    return resources, sounds


def test_npm_resource_fetch_checks_integrity_and_extracts_one_folder(tmp_path, monkeypatch):
    resources, sounds = _npm_setup(tmp_path, monkeypatch)
    out = resources.fetch("sfx-test")
    assert {p.name for p in out.iterdir()} == {"pop.mp3", "whoosh.mp3", ".verified"}
    assert (out / "pop.mp3").read_bytes() == sounds["pop.mp3"] and resources.is_cached("sfx-test")
    assert '"npm"' in (out / ".verified").read_text()


def test_npm_resource_with_bad_integrity_fails_once_and_is_not_retried(tmp_path, monkeypatch):
    import pytest
    from nve.paths import NveError
    resources, _ = _npm_setup(tmp_path, monkeypatch, corrupt=True)
    with pytest.raises(NveError, match="twice"):
        resources.fetch("sfx-test")
    assert not resources.is_cached("sfx-test")
    calls = []
    monkeypatch.setattr(resources, "_npm", lambda *a: calls.append(a))
    with pytest.raises(NveError):
        resources.fetch("sfx-test")     # remembered for this process: no second download
    assert calls == []


def test_npm_resource_prefers_the_npx_cache(tmp_path, monkeypatch):
    resources, sounds = _npm_setup(tmp_path, monkeypatch)
    pkg = tmp_path / "home" / ".npm" / "_npx" / "abc" / "node_modules" / "pkg"
    (pkg / "dist" / "sfx").mkdir(parents=True)
    (pkg / "package.json").write_text('{"version": "1.2.3"}')
    for n, b in sounds.items():
        (pkg / "dist" / "sfx" / n).write_bytes(b)
    monkeypatch.setenv("NVE_NPM_REGISTRY", "file:///nonexistent")
    out = resources.fetch("sfx-test")
    assert '"npx-cache"' in (out / ".verified").read_text()


def test_sfx_listed_without_download_and_fetched_on_first_use(tmp_path, monkeypatch):
    from nve import assets
    resources, sounds = _npm_setup(tmp_path, monkeypatch)
    monkeypatch.setitem(assets.RESOURCE_PACKS, "sfx", ["sfx-test"])
    assert {"pop", "whoosh"} <= set(assets.list_assets("sfx", None))
    assert not resources.is_cached("sfx-test")
    p = assets.resolve("lib:sfx/pop")
    assert p.read_bytes() == sounds["pop.mp3"] and resources.is_cached("sfx-test")


def test_shipped_catalog_pins_the_pixabay_sfx():
    """Every SFX the core blocks and transitions name comes from the pinned npm resource, not from git."""
    import json
    import re

    from nve import resources
    from nve.paths import INSTALL_ROOT
    e = resources.catalog()["sfx-pixabay"]
    assert e["npm"]["package"] == "hyperframes" and e["npm"]["integrity"].startswith("sha512-")
    names = {n.rsplit(".", 1)[0] for n in e["files"]}
    used = set()
    for f in list((INSTALL_ROOT / "blocks").rglob("*.json")) + [INSTALL_ROOT / "core/nve/transitions.py"]:
        used |= set(re.findall(r"lib:sfx/([\w-]+)", f.read_text(encoding="utf-8")))
    assert used and used <= names, used - names
    assert not list((INSTALL_ROOT / "packs" / "sfx").glob("*.mp3")), "Pixabay files must not be in git"
