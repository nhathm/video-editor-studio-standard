"""Asset lookup. An asset ref is one of:
    lib:<type>/<name>     searched in: workspace custom/ -> workspace library/ -> asset catalogs (ADR 054:
                          the Pro library for Pro, nve-resources, then the packs bundled in the install) ->
                          packs/<type> folders without a catalog. The old Pixabay SFX names are aliases in the
                          CC0 library (ADR 054 section 7; the npm Pixabay source is gone).
    emoji:<codepoint>     animated emoji (Lottie JSON)
    <relative path>       relative to the project folder
    <absolute path>
Missing Noto emoji are downloaded into the workspace library when the network allows.
"""
from __future__ import annotations

import urllib.request
from pathlib import Path

from nve import assetlib
from nve.paths import INSTALL_ROOT, NveError
from nve.util import log

EXTS = {"sfx": (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"), "bgm": (".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac"),
        "broll": (".mp4", ".mov", ".m4v", ".webm", ".mkv"), "img": (".png", ".jpg", ".jpeg", ".webp"),
        "font": (".ttf", ".otf", ".woff2"), "lottie": (".json",)}
# Bundled folders that have no catalog yet (catalog types are found through nve.assetlib).
PACK_DIRS = {"img": ["img"]}
NOTO_URL = "https://fonts.gstatic.com/s/e/notoemoji/latest/{cp}/lottie.json"


def _search(dirs: list[Path], name: str, exts: tuple[str, ...]) -> Path | None:
    for d in dirs:
        for ext in ("",) + exts:
            p = d / f"{name}{ext}"
            if p.is_file():
                return p
            if p.is_dir():  # library/<type>/<name>/<file>
                files = [f for f in p.iterdir() if f.suffix.lower() in exts]
                if files:
                    return files[0]
    return None


def _workspace_dirs(typ: str, workspace: Path | None) -> list[Path]:
    return [workspace / "custom" / typ, workspace / "library" / typ] if workspace else []


def _pack_dirs(typ: str) -> list[Path]:
    return [INSTALL_ROOT / "packs" / d for d in PACK_DIRS.get(typ, [])]


def resolve(ref: str, project_dir: Path | None = None, workspace: Path | None = None) -> Path:
    if ref.startswith("lib:"):
        typ, _, name = ref[4:].partition("/")
        exts = EXTS.get(typ, ())
        p = _search(_workspace_dirs(typ, workspace), name, exts)
        if p:
            return p
        if typ in assetlib.LIB_TYPES:
            p = assetlib.resolve(f"{typ}/{name}")   # raises NveError when its pack cannot be fetched
            if p:
                return p
        p = _search(_pack_dirs(typ), name, exts)
        if p:
            return p
        raise NveError(f"Asset not found: {ref}")
    if ref.startswith("emoji:"):
        return emoji(ref[6:], workspace)
    p = Path(ref)
    if not p.is_absolute() and project_dir:
        p = project_dir / p
    if p.exists():
        return p
    raise NveError(f"Asset not found: {ref}")


def emoji(cp: str, workspace: Path | None) -> Path:
    cp = cp.lower().replace("u+", "")
    if workspace and (workspace / "library" / "emoji-noto" / f"{cp}.json").exists():
        return workspace / "library" / "emoji-noto" / f"{cp}.json"
    p = assetlib.resolve(f"emoji/{cp}")
    if p:
        return p
    if not workspace:
        raise NveError(f"Noto emoji {cp} not bundled and no workspace to download into.")
    dest = workspace / "library" / "emoji-noto" / f"{cp}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(NOTO_URL.format(cp=cp), timeout=20) as r:
            dest.write_bytes(r.read())
        log(f"downloaded Noto emoji {cp} into the library (CC BY 4.0)")
        return dest
    except Exception as e:
        raise NveError(f"Noto emoji {cp} unavailable ({e}). It may have no animated version: pick another emoji.") from e


def list_assets(typ: str, workspace: Path | None, detail: bool = False):
    if detail and typ == "bgm":
        return bgm_catalog(workspace)
    if detail and typ == "sfx":
        return sfx_catalog(workspace)
    if detail and typ in ("emoji", "lottie"):
        return emoji_catalog(workspace)
    names: set[str] = set()
    for d in _workspace_dirs(typ, workspace) + _pack_dirs(typ):
        if d.is_dir():
            for f in d.iterdir():
                if f.suffix.lower() in EXTS.get(typ, ()) or f.is_dir():
                    names.add(f.stem)
    if typ in assetlib.LIB_TYPES:
        names |= assetlib.names(typ)
    return sorted(names)


def _origin(a: dict) -> str:
    who = a["source"].get("author") or a["source"].get("url", "")
    return f"{who} ({a['license']['id']}, {a['library']})"


def sfx_catalog(workspace: Path | None) -> list[dict]:
    """Every usable sound effect: catalog entries with roles/tags, then workspace and on-demand names."""
    out = [{"ref": f"lib:sfx/{a['id'].split('/', 1)[1]}", "concept": a.get("concept"), "roles": a.get("roles", []),
            "tags": a.get("tags", []), "duration": a.get("duration"), "intensity": a.get("intensity"),
            "source": _origin(a),
            "credit_required": bool(a.get("attribution"))} for a in assetlib.find("sfx")]
    seen = {x["ref"] for x in out}
    for n in list_assets("sfx", workspace):
        if f"lib:sfx/{n}" not in seen and not assetlib.lookup(f"sfx/{n}"):
            out.append({"ref": f"lib:sfx/{n}", "concept": None, "roles": [], "tags": [], "duration": None,
                        "intensity": None, "source": "library or on demand", "credit_required": False})
    return out


def emoji_catalog(workspace: Path | None, category: str | None = None) -> list[dict]:
    """Every animated emoji usable without a download: codepoint (what the stamp `emoji` prop takes), name, Noto
    category and tags. Other Noto codepoints still work; they are downloaded into the workspace on first use."""
    out = [{"codepoint": a["codepoint"], "name": a.get("name"), "category": a.get("category"),
            "tags": [t for t in a.get("tags", []) if t != "noto"], "source": _origin(a),
            "credit_required": bool(a.get("attribution"))} for a in assetlib.find("emoji")]
    seen = {x["codepoint"] for x in out}
    if workspace and (workspace / "library" / "emoji-noto").is_dir():
        for f in sorted((workspace / "library" / "emoji-noto").glob("*.json")):
            if f.stem not in seen:
                out.append({"codepoint": f.stem, "name": None, "category": None, "tags": [],
                            "source": "workspace library (Noto, CC BY 4.0)", "credit_required": True})
    if category:
        out = [x for x in out if x["category"] == category]
    return sorted(out, key=lambda x: (x["category"] or "~", x["name"] or x["codepoint"]))


def bgm_catalog(workspace: Path | None) -> list[dict]:
    """Every music track of the shipped libraries with its mood tags, source and whether a credit line is required.
    The user's saved tracks are listed apart (`nve assets list bgm --mine`, ADR 056): offered, never auto-picked."""
    out = [{"ref": f"lib:bgm/{a['id'].split('/', 1)[1]}", "title": a.get("title", a["id"]), "mood": a.get("mood", []),
            "tempo": a.get("tempo"), "bpm": a.get("bpm"), "energy": a.get("energy"), "duration": a.get("duration"),
            "source": _origin(a), "credit_required": bool(a.get("attribution"))} for a in assetlib.find("bgm")]
    return out


def fetch_bgm(ctx, intent: str, name: str | None = None) -> dict:
    """HeyGen catalog (needs Node + `npx hyperframes auth login`): search by mood, save into
    <workspace>/library/bgm/<name>/ with meta.json. Free catalog tracks, ~28 s, used under the account's terms."""
    import json
    import os
    import re
    import shutil
    from nve.env import HYPERFRAMES_VERSION
    from nve.util import run
    if not ctx.workspace:
        raise NveError("No workspace.")
    if not ctx.env.get("node"):
        raise NveError("HeyGen music needs Node >= 22 (not available here). Use a bundled track: nve assets list bgm")
    tmp = ctx.workspace / ".nve" / "media"
    tmp.mkdir(parents=True, exist_ok=True)
    from nve.env import npx
    r = npx(ctx.env["node"], ["media-use", "resolve", "--type", "bgm", "--intent", intent, "--project", str(tmp), "--json"],
            timeout=600)
    text = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        if re.search(r"auth|login|unauthor", text, re.I):
            raise NveError("Not signed in to HeyGen. Run yourself: npx hyperframes@0.9.23 auth login")
        raise NveError("HeyGen search failed: " + text.strip().splitlines()[-1][:200] if text.strip() else "HeyGen search failed")
    files = sorted((tmp / ".media" / "audio" / "bgm").glob("*.*"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise NveError("HeyGen returned no track for that mood; try other words.")
    src = files[-1]
    slug = name or re.sub(r"[^a-z0-9]+", "-", intent.lower()).strip("-")[:30] or "track"
    dest = ctx.workspace / "library" / "bgm" / f"heygen-{slug}"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest / src.name)
    meta = {"title": f"HeyGen: {intent}", "mood": [intent], "source": "HeyGen catalog (account terms; do not redistribute)",
            "credit": None, "intent": intent}
    (dest / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    return {"ref": f"lib:bgm/heygen-{slug}", "file": str(dest / src.name), "note": "~28 s track: nve loops it to the video length."}
