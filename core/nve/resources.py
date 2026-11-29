"""Large resources fetched on demand (models first), listed in <install>/resources.json. Every edition
(ADR 044; was Newbie only in 1.0.0).

Each entry pins a git repo folder and the SHA-256 of every file. Fetching uses only github.com (git), so it
works on the claude.ai Free sandbox where Hugging Face, release assets, LFS and raw.githubusercontent.com are
blocked:

    git clone --depth 1 --filter=blob:none --sparse <repo>    (no file contents yet)
    git sparse-checkout set <path>                             (downloads only that folder)

and falls back to a plain shallow clone when the server or git cannot do partial clones. Big files are stored
as <50 MB parts and joined here.

An entry with "npm" instead of "repo" takes a folder out of a pinned npm package tarball (ADR 047): assets whose
licence allows use but not standalone redistribution (Pixabay SFX) are fetched from the package that publishes
them, never stored in nve's repos. A matching copy already in the local npx cache is used first (no network);
otherwise the tarball comes from registry.npmjs.org over plain HTTPS (no Node needed) and its sha512 integrity is
checked before anything is extracted. The result is cached in ~/.cache/nve/<id>/<version> (one sandbox = one chat
on claude.ai, so there the cache lasts one conversation; on a computer it lasts).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import time
import urllib.request
from pathlib import Path

from nve.paths import INSTALL_ROOT, NveError
from nve.util import log, retry_once

CATALOG = INSTALL_ROOT / "resources.json"
NPM_REGISTRY = "https://registry.npmjs.org"
_FAILED: dict[str, str] = {}   # resources that could not be fetched in this process: do not try again


def catalog() -> dict:
    try:
        return {k: v for k, v in json.loads(CATALOG.read_text()).items() if not k.startswith("_")}
    except (OSError, ValueError):
        return {}


def entry(rid: str) -> dict:
    e = catalog().get(rid)
    if not e:
        raise NveError(f"Unknown resource '{rid}' (not in resources.json)")
    return e


def cache_dir(rid: str) -> Path:
    return Path.home() / ".cache" / "nve" / rid / entry(rid)["version"]


def is_cached(rid: str) -> bool:
    try:
        d = cache_dir(rid)
    except NveError:
        return False
    return (d / ".verified").exists()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _git(args: list[str], cwd: Path | None = None, timeout: float = 1200) -> None:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "git failed").strip()[-200:])


def _clone(repo: str, path: str, dst: Path) -> str:
    """Sparse partial clone of one folder; plain shallow clone if that is not possible. Returns the method."""
    shutil.rmtree(dst, ignore_errors=True)
    try:
        _git(["clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", repo, str(dst)])
        _git(["sparse-checkout", "set", path], cwd=dst)
        if (dst / path).is_dir():
            return "sparse"
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        log(f"partial clone not possible ({str(e)[:80]}); cloning the whole repo")
    shutil.rmtree(dst, ignore_errors=True)
    _git(["clone", "-q", "--depth", "1", repo, str(dst)])
    return "full"


def _npx_copy(pkg: str, version: str) -> Path | None:
    """The package folder in the local npx cache (~/.npm/_npx/*/node_modules/<pkg>) when it is that version."""
    for pj in sorted((Path.home() / ".npm" / "_npx").glob(f"*/node_modules/{pkg}/package.json")):
        try:
            if json.loads(pj.read_text()).get("version") == version:
                return pj.parent
        except (OSError, ValueError):
            continue
    return None


def _npm(npm: dict, dst: Path) -> str:
    """Put the package's `path` folder into dst/<path>. Returns the method ("npx-cache" or "npm")."""
    shutil.rmtree(dst, ignore_errors=True)
    inner = npm["path"].removeprefix("package/")
    local = _npx_copy(npm["package"], npm["version"])
    if local and (local / inner).is_dir():
        shutil.copytree(local / inner, dst / npm["path"])
        return "npx-cache"
    base = os.environ.get("NVE_NPM_REGISTRY") or NPM_REGISTRY
    url = f"{base}/{npm['package']}/-/{npm['package'].split('/')[-1]}-{npm['version']}.tgz"
    dst.mkdir(parents=True)
    tgz = dst / "package.tgz"
    req = urllib.request.Request(url, headers={"User-Agent": "nve-studio resources"})
    with urllib.request.urlopen(req, timeout=120) as r, open(tgz, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    algo, _, want = npm["integrity"].partition("-")
    h = hashlib.new(algo)
    with open(tgz, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if base64.b64encode(h.digest()).decode() != want:
        raise NveError(f"{url}: integrity mismatch")
    prefix = npm["path"].rstrip("/") + "/"
    with tarfile.open(tgz) as t:
        members = [m for m in t.getmembers() if m.isfile() and m.name.startswith(prefix)]
        t.extractall(dst, members=members, filter="data")
    tgz.unlink()
    return "npm"


def fetch(rid: str) -> Path:
    """Folder with the verified files of resource `rid` (fetched once, then cached)."""
    e = entry(rid)
    dst = cache_dir(rid)
    if (dst / ".verified").exists():
        return dst
    if rid in _FAILED:
        raise NveError(_FAILED[rid])
    npm = e.get("npm")
    where = (f"npm {npm['package']}@{npm['version']}" if npm
             else os.environ.get("NVE_RESOURCES_REPO") or e["repo"])
    t0 = time.time()
    tmp = dst.parent / f".{e['version']}.clone"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    holder = {}

    def attempt():
        holder["method"] = _npm(npm, tmp) if npm else _clone(where, e["path"], tmp)
    try:
        retry_once(attempt, f"fetch {rid}")
    except Exception as err:  # noqa: BLE001
        shutil.rmtree(tmp, ignore_errors=True)
        _FAILED[rid] = f"could not fetch {rid} from {where} (twice): {err}"
        raise NveError(_FAILED[rid]) from err
    src = tmp / (npm["path"] if npm else e["path"])
    files, joins = e["files"], e.get("join", {})
    parts = {p for ps in joins.values() for p in ps}
    try:
        for name, digest in files.items():
            if name in joins:
                continue
            if not (src / name).exists() or _sha256(src / name) != digest:
                raise NveError(f"{rid}: {name} missing or checksum mismatch")
        shutil.rmtree(dst, ignore_errors=True)
        dst.mkdir(parents=True)
        for name in files:
            if name not in joins and name not in parts:
                shutil.copy2(src / name, dst / name)
        for name, ps in joins.items():
            with open(dst / name, "wb") as out:
                for p in ps:
                    with open(src / p, "rb") as f:
                        shutil.copyfileobj(f, out, 1 << 22)
            if _sha256(dst / name) != files[name]:
                raise NveError(f"{rid}: joined {name} checksum mismatch")
    except NveError:
        shutil.rmtree(dst, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    (dst / ".verified").write_text(json.dumps({"version": e["version"], "method": holder.get("method"),
                                               "seconds": round(time.time() - t0, 1)}) + "\n")
    log(f"{rid} {e['version']} ready ({holder.get('method')}, {time.time() - t0:.0f}s)")
    return dst
