#!/usr/bin/env python3
"""Build the claude.ai (cloud) skill zips from editions/*.json.

    python3 build/pack.py cloud-pro        -> dist/nve-cloud-pro-<version>.zip
    python3 build/pack.py cloud-standard   -> dist/nve-cloud-standard-<version>.zip
    python3 build/pack.py cloud-free       -> dist/nve-cloud-free-<version>.zip

The zip holds ONE folder `nve/` that is self-contained: SKILL.md + references + bin at its root, and the
engine and data next to them (core/nve, templates, blocks, packs, engines.json [, pro]). nve's
INSTALL_ROOT resolves to that folder, exactly like the repo root locally.
Local editions need no build: the repo itself is the Claude Code plugin.
"""
from __future__ import annotations

import fnmatch
import json
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = ["__pycache__", "*.pyc", ".DS_Store", "tests", ".gitkeep"]
# claude.ai sandboxes usually lack Chrome, so the ASS engine renders: it only needs the static font
# instances. The variable fonts stay for HyperFrames when it is available.


def version() -> str:
    for line in (ROOT / "core" / "nve" / "__init__.py").read_text().splitlines():
        if line.startswith("__version__"):
            return line.split('"')[1]
    return "0.0.0"


def excluded(rel: str, patterns: list[str]) -> bool:
    """`exclude` entries are repo paths ("core/tests") or globs ("**/__pycache__")."""
    for pat in patterns:
        bare = pat[3:] if pat.startswith("**/") else None
        if rel == pat or rel.startswith(pat + "/") or fnmatch.fnmatch(rel, pat):
            return True
        if bare and any(fnmatch.fnmatch(part, bare) for part in rel.split("/")):
            return True
    return False


def copy(src: Path, dst: Path, exclude: list[str] = ()) -> None:
    if not src.exists():
        sys.exit(f"editions file lists {src.relative_to(ROOT)}, which does not exist")
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return

    def ignore(d: str, names: list[str]) -> set[str]:
        rel_dir = Path(d).resolve().relative_to(ROOT).as_posix()
        skip = set(shutil.ignore_patterns(*SKIP)(d, names))
        return skip | {n for n in names if excluded(f"{rel_dir}/{n}", list(exclude))}

    shutil.copytree(src, dst, ignore=ignore, dirs_exist_ok=True)


def strip_gated_resources(path: Path, tier: str) -> list[str]:
    """Drop the resources.json entries a public tier never reads (those with an "edition" gate, e.g. the Pro asset
    library, ADR 054), so a public bundle does not even name them. Returns the dropped ids."""
    if tier == "pro" or not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    gone = [k for k, v in data.items() if isinstance(v, dict) and v.get("edition")]
    if gone:
        path.write_text(json.dumps({k: v for k, v in data.items() if k not in gone}, ensure_ascii=False, indent=2)
                        + "\n", encoding="utf-8")
    return gone


def build(edition: str) -> Path:
    ed = json.loads((ROOT / "editions" / f"{edition}.json").read_text())
    if ed["runtime"] != "cloud":
        sys.exit(f"{edition} is a local edition: the git repo itself is the plugin, nothing to pack.")
    out = ROOT / "dist" / edition
    if out.exists():
        shutil.rmtree(out)
    skill = out / "nve"
    # editions/<edition>.json is the only file list (ADR 046). skills/nve goes to the bundle root
    # (SKILL.md, references/, bin/); everything else keeps its repo path.
    for item in ed["include"]:
        copy(ROOT / item, skill if item == "skills/nve" else skill / item, ed.get("exclude", []))
    strip_gated_resources(skill / "resources.json", ed["tier"])
    # leak check for the public editions (Standard, Free)
    if ed["tier"] != "pro":
        bad = [p for p in skill.rglob("*") if p.is_file() and ("pro/" in str(p.relative_to(skill)) or p.name == ".env")]
        if bad:
            sys.exit(f"{edition} bundle would contain private files: {bad[:5]}")
    (skill / "EDITION.json").write_text(json.dumps({"edition": edition, "tier": ed["tier"], "version": version()}, indent=2))
    zpath = ROOT / "dist" / f"nve-{edition}-{version()}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(out.rglob("*")):
            if p.is_file() and not any(fnmatch.fnmatch(part, pat) for part in p.parts for pat in SKIP):
                info = zipfile.ZipInfo.from_file(p, p.relative_to(out).as_posix())
                if p.name == "nve" and p.parent.name == "bin":
                    info.external_attr = 0o100755 << 16
                with p.open("rb") as f:
                    z.writestr(info, f.read(), zipfile.ZIP_DEFLATED)
    print(f"{zpath.relative_to(ROOT)}  {zpath.stat().st_size / 1e6:.1f} MB")
    return zpath


if __name__ == "__main__":
    for e in sys.argv[1:] or sorted(f.stem for f in (ROOT / "editions").glob("cloud-*.json")):
        build(e)
