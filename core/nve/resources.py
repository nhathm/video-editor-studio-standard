"""Large resources fetched on demand (models first), listed in <install>/resources.json. Every edition
(ADR 044; was Newbie only in 1.0.0).

Each entry pins a git repo folder and the SHA-256 of every file. Fetching uses only github.com (git), so it
works on the claude.ai Free sandbox where Hugging Face, release assets, LFS and raw.githubusercontent.com are
blocked:

    git clone --depth 1 --filter=blob:none --sparse <repo>    (no file contents yet)
    git sparse-checkout set <path>                             (downloads only that folder)

and falls back to a plain shallow clone when the server or git cannot do partial clones. Big files are stored
as <50 MB parts and joined here.

The result is cached in ~/.cache/nve/<id>/<version> (one sandbox = one chat on claude.ai, so there the cache lasts
one conversation; on a computer it lasts). (Until ADR 054 section 7, an "npm" entry fetched the Pixabay SFX from an
npm package; that source is gone, the CC0 library replaces it.)

Entries with "kind": "assets" are asset libraries in the `nve.assets/1` layout (ADR 054): see the functions at
the end, used only by `nve.assetlib`.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from nve.paths import INSTALL_ROOT, NveError
from nve.util import log, retry_once

CATALOG = INSTALL_ROOT / "resources.json"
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


def _clone(repo: str, path: str | list[str], dst: Path) -> str:
    """Sparse partial clone of one folder, or of a list of single files (only their blobs are downloaded); plain
    shallow clone if that is not possible. Returns the method."""
    shutil.rmtree(dst, ignore_errors=True)
    try:
        _git(["clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", repo, str(dst)])
        if isinstance(path, list):
            _git(["sparse-checkout", "set", "--no-cone", *(f"/{p}" for p in path)], cwd=dst)
            if all((dst / p).is_file() for p in path):
                return "sparse"
        else:
            _git(["sparse-checkout", "set", path], cwd=dst)
            if (dst / path).is_dir():
                return "sparse"
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        log(f"partial clone not possible ({str(e)[:80]}); cloning the whole repo")
    shutil.rmtree(dst, ignore_errors=True)
    _git(["clone", "-q", "--depth", "1", repo, str(dst)])
    return "full"


def fetch(rid: str) -> Path:
    """Folder with the verified files of resource `rid` (fetched once, then cached)."""
    e = entry(rid)
    dst = cache_dir(rid)
    if (dst / ".verified").exists():
        return dst
    if rid in _FAILED:
        raise NveError(_FAILED[rid])
    where = os.environ.get("NVE_RESOURCES_REPO") or e["repo"]
    t0 = time.time()
    tmp = dst.parent / f".{e['version']}.clone"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    holder = {}

    def attempt():
        holder["method"] = _clone(where, e["path"], tmp)
    try:
        retry_once(attempt, f"fetch {rid}")
    except Exception as err:  # noqa: BLE001
        shutil.rmtree(tmp, ignore_errors=True)
        _FAILED[rid] = f"could not fetch {rid} from {where} (twice): {err}"
        raise NveError(_FAILED[rid]) from err
    src = tmp / e["path"]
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


# ---- asset libraries (ADR 054): entries with "kind": "assets" ----
# nve pins the catalog's SHA-256; the catalog pins every file. Packs are fetched folder by folder, on first use,
# with the same sparse partial clone as above, and cached in ~/.cache/nve/<id>/files/<pack>/.

def asset_sources() -> dict[str, dict]:
    return {k: v for k, v in catalog().items() if v.get("kind") == "assets"}


def _assets_repo(rid: str, e: dict) -> str:
    """Repo URL, overridable per source: assets-pro -> NVE_ASSETS_PRO_URL (tests, mirrors)."""
    return os.environ.get("NVE_" + rid.upper().replace("-", "_") + "_URL") or e["repo"]


def _assets_root(e: dict) -> str:
    return e.get("root", "assets").strip("/")


def _sparse_fetch(rid: str, folder: str | list[str], what: str) -> Path:
    """Sparse clone of one folder (or of a list of files) of an asset repo into a temp dir; returns the clone root.
    Remembers failures."""
    key = f"{rid}:{folder if isinstance(folder, str) else ','.join(folder)}"
    if key in _FAILED:
        raise NveError(_FAILED[key])
    e = entry(rid)
    repo = _assets_repo(rid, e)
    name = folder if isinstance(folder, str) else hashlib.sha256(key.encode()).hexdigest()[:12]
    tmp = Path.home() / ".cache" / "nve" / rid / f".{name.replace('/', '_')}.clone"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        retry_once(lambda: _clone(repo, folder, tmp), f"fetch {what}")
    except Exception as err:  # noqa: BLE001
        shutil.rmtree(tmp, ignore_errors=True)
        _FAILED[key] = f"could not fetch {what} from {repo} (twice): {err}"
        raise NveError(_FAILED[key]) from err
    return tmp


def assets_catalog(rid: str) -> Path | None:
    """The verified catalog file of asset source `rid`, from the cache, else fetched. None when it is not cached
    and cannot be fetched (offline): callers then skip that source."""
    e = entry(rid)
    want = e["sha256"]
    f = Path.home() / ".cache" / "nve" / rid / f"catalog-{want[:16]}.json"
    if f.exists() and _sha256(f) == want:
        return f
    try:
        tmp = _sparse_fetch(rid, str(Path(e["catalog"]).parent), f"{rid} catalog")
    except NveError as err:
        log(str(err))
        return None
    try:
        got = tmp / e["catalog"]
        if not got.exists() or _sha256(got) != want:
            _FAILED[f"{rid}:{Path(e['catalog']).parent}"] = f"{rid}: catalog {e['catalog']} missing or checksum mismatch"
            log(_FAILED[f"{rid}:{Path(e['catalog']).parent}"])
            return None
        f.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(got, f)
        return f
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def assets_files_root(rid: str) -> Path:
    """Where the files of asset source `rid` live once fetched: <root>/<pack>/... mirrors the repo's root."""
    return Path.home() / ".cache" / "nve" / rid / "files"


# A pack larger than this (sum of its files' catalog `bytes`) is fetched file by file, as assets are used, instead of
# at once: a music pack is ~100 MB, while a render uses one or two tracks.
WHOLE_PACK_MAX = 20_000_000


def assets_files(rid: str, files: dict[str, str]) -> Path:
    """Make sure these files (relative path -> SHA-256, from the catalog) are in the cache, fetching only the
    missing ones; return the files root. Used for packs over WHOLE_PACK_MAX."""
    root = assets_files_root(rid)
    missing = {rel: d for rel, d in files.items() if not (root / rel).exists()}
    if not missing:
        return root
    base = _assets_root(entry(rid))
    t0 = time.time()
    tmp = _sparse_fetch(rid, [f"{base}/{rel}" for rel in sorted(missing)], f"{rid} {', '.join(sorted(missing))}")
    try:
        for rel, digest in missing.items():
            src = tmp / base / rel
            if not src.exists() or _sha256(src) != digest:
                raise NveError(f"{rid}: {rel} missing or checksum mismatch")
        for rel in missing:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(tmp / base / rel, root / rel)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log(f"{rid}: fetched {len(missing)} file(s) ({time.time() - t0:.0f}s)")
    return root


def assets_pack(rid: str, pack: str, files: dict[str, str]) -> Path:
    """Make sure every file of `pack` (relative path -> SHA-256, from the catalog) is in the cache; return the files
    root. Fetches the pack folder once when something is missing."""
    root = assets_files_root(rid)
    marker = root / pack / ".verified"
    if marker.exists() and all((root / p).exists() for p in files):
        return root
    e = entry(rid)
    base = _assets_root(e)
    t0 = time.time()
    tmp = _sparse_fetch(rid, f"{base}/{pack}", f"{rid} pack {pack}")
    try:
        for rel, digest in files.items():
            src = tmp / base / rel
            if not src.exists() or _sha256(src) != digest:
                raise NveError(f"{rid}: {rel} missing or checksum mismatch")
        shutil.rmtree(root / pack, ignore_errors=True)
        for rel in files:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(tmp / base / rel, root / rel)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"files": len(files), "seconds": round(time.time() - t0, 1)}) + "\n")
    log(f"{rid} {pack} ready ({len(files)} files, {time.time() - t0:.0f}s)")
    return root
