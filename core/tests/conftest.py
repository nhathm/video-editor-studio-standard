"""Every test run checks the engine socket contracts (ADR 048), in this process and in `nve` subprocesses."""
import os

os.environ.setdefault("NVE_CHECK_CONTRACTS", "1")

import hashlib
import json
import subprocess

import pytest


@pytest.fixture
def asset_repo(tmp_path, monkeypatch):
    """Build local git repos in the nve-resources layout (ADR 054) and point nve's resources.json at them.

    make(sources) with sources = {rid: {"assets": {id: {"file": "sfx/v1/x.m4a", "data": b"..", **meta}},
    "edition": feature or None}}, in lookup order. Returns {rid: repo path}. HOME is a fresh folder (cache)."""
    from nve import assetlib, resources
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(resources, "_FAILED", {})
    assetlib.reset()

    def make(sources: dict) -> dict:
        cat_entries, repos = {}, {}
        for rid, spec in sources.items():
            repo = tmp_path / "repos" / rid
            assets = {}
            for aid, a in spec["assets"].items():
                a = dict(a)
                f, data = a.pop("file"), a.pop("data")
                (repo / "assets" / f).parent.mkdir(parents=True, exist_ok=True)
                (repo / "assets" / f).write_bytes(data)
                assets[aid] = {"type": aid.split("/")[0], "pack": f.rsplit("/", 1)[0],
                               "files": {a.pop("key", "main"): {"path": f, "sha256": hashlib.sha256(data).hexdigest()}},
                               "license": {"id": "CC0-1.0"}, "source": {"url": "https://example.test"},
                               "attribution": None, **a}
            cat = {"schema": "nve.assets/1", "source": rid, "version": 1, "assets": assets}
            cf = repo / "assets" / "catalog" / "v1.json"
            cf.parent.mkdir(parents=True, exist_ok=True)
            cf.write_text(json.dumps(cat))
            (repo / "other").mkdir(exist_ok=True)
            (repo / "other" / "big.bin").write_bytes(b"z" * 1000)
            g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
            g("init", "-q"); g("add", "-A"); g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "m")
            e = {"kind": "assets", "repo": f"file://{repo}", "catalog": "assets/catalog/v1.json",
                 "sha256": hashlib.sha256(cf.read_bytes()).hexdigest()}
            if spec.get("edition"):
                e["edition"] = spec["edition"]
            cat_entries[rid] = e
            repos[rid] = repo
        rj = tmp_path / "resources.json"
        rj.write_text(json.dumps(cat_entries))
        monkeypatch.setattr(resources, "CATALOG", rj)
        assetlib.reset()
        return repos
    yield make
    assetlib.reset()
