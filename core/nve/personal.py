"""The user's personal asset library (ADR 056): <workspace>/library/catalog.json in the nve.assets/1 format.

Files live under library/<type>/ and are found by name like before; the catalog adds what nve measured and what the
user said (roles, concept, mood, tags, source, licence). Nothing here is used without asking the user: the skill
saves only what the user ticked after a render, and offers saved items before using them (`nve assets list <type>
--mine`). The catalog never leaves the workspace.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
from pathlib import Path

from nve import assetlib, assetmeasure
from nve.paths import NveError
from nve.util import log

TYPES = ("sfx", "bgm", "broll", "img", "emoji")
EXTS = {"sfx": (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"),
        "bgm": (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".mp4", ".webm", ".mov"),
        "broll": (".mp4", ".mov", ".m4v", ".webm", ".mkv"),
        "img": (".png", ".jpg", ".jpeg", ".webp"),
        "emoji": (".json",)}
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
LICENSES = ["personal", "unknown", "CC0-1.0", "CC-BY-4.0", "CC-BY-3.0", "OFL-1.1", "Apache-2.0", "MIT"]


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def slug(text: str) -> str:
    """Short lowercase ASCII name: "Nhạc Vui Hay" -> "nhac-vui-hay"."""
    import unicodedata
    t = unicodedata.normalize("NFKD", text.lower().replace("đ", "d"))
    t = "".join(c for c in t if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return s[:48].strip("-") or "asset"


def load(ws: Path) -> dict:
    f = assetlib.personal_catalog_path(ws)
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    return {"schema": assetlib.SCHEMA, "source": assetlib.PERSONAL, "tier": "personal", "version": 1,
            "licenses_allowed": LICENSES, "assets": {}}


def _save(ws: Path, cat: dict) -> None:
    cat["version"] = int(cat.get("version", 0)) + 1
    cat["generated"] = dt.date.today().isoformat()
    cat["assets"] = dict(sorted(cat["assets"].items()))
    errs = assetlib.validate(cat)
    if errs:
        raise NveError("personal library entry is invalid: " + "; ".join(errs[:3]))
    f = assetlib.personal_catalog_path(ws)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(cat, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(f)
    assetlib.reset()


def _entry_files(lib: Path, files: dict[str, Path]) -> dict:
    return {k: {"path": p.relative_to(lib).as_posix(), "sha256": _sha(p), "bytes": p.stat().st_size}
            for k, p in files.items()}


def add(ws: Path, src: Path, typ: str, name: str | None = None, *, roles: list[str] | None = None,
        concept: str | None = None, mood: list[str] | None = None, tags: list[str] | None = None,
        title: str | None = None, source_url: str | None = None, license: str = "personal",
        attribution: str | None = None, replace: bool = False) -> dict:
    """Copy (music: level to -14 LUFS) one file into the personal library, measure it, record it. Returns the entry."""
    if typ not in TYPES:
        raise NveError(f"type must be one of {', '.join(TYPES)}")
    src = Path(src).expanduser()
    if not src.is_file():
        raise NveError(f"{src} not found")
    if src.suffix.lower() not in EXTS[typ]:
        raise NveError(f"{src.name}: a {typ} file is one of {', '.join(EXTS[typ])}")
    if license not in LICENSES:
        raise NveError(f"--license is one of {', '.join(LICENSES)}")
    if license.startswith("CC-BY") and not attribution:
        raise NveError("a CC BY file needs --attribution (the credit line its licence asks for)")
    name = name or slug(src.stem)
    if not NAME_RX.match(name):
        raise NveError("--name: lowercase letters, digits, '.', '_' or '-'")
    lib = ws / "library"
    aid = f"{typ}/{name}"
    cat = load(ws)
    if aid in cat["assets"] and not replace:
        raise NveError(f"{aid} is already in the personal library (use another --name, or --replace)")
    old = cat["assets"].get(aid)
    if old:
        for f in old["files"].values():
            (lib / f["path"]).unlink(missing_ok=True)
    dst = lib / typ / f"{name}{'.m4a' if typ == 'bgm' else src.suffix.lower()}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    entry: dict = {"type": typ, "pack": typ, "title": title or src.stem,
                   "source": {k: v for k, v in {"url": source_url or f"file:{src.name}", "title": title,
                                                "retrieved": dt.date.today().isoformat()}.items() if v},
                   "license": {"id": license}, "attribution": attribution, "tags": tags or []}
    if typ == "bgm":
        entry["loudness"] = assetmeasure.level_music(src, dst)
        entry["duration"] = assetmeasure.probe(dst).get("duration", 0.0)
        b = assetmeasure.bpm(dst)
        entry.update({"bpm": b or None, "energy": assetmeasure.energy(dst), "mood": mood or [],
                      "loopable": False, "vocals": False})
        if assetmeasure.tempo(b):
            entry["tempo"] = assetmeasure.tempo(b)
    else:
        shutil.copy2(src, dst)
        if typ == "sfx":
            entry.update({"duration": assetmeasure.probe(dst).get("duration", 0.0),
                          "loudness": assetmeasure.loudness(dst), "attack_ms": assetmeasure.attack_ms(dst),
                          "roles": roles or []})
            if concept:
                entry["concept"] = concept
        elif typ == "broll":
            entry.update({k: v for k, v in assetmeasure.probe(dst).items()
                          if k in ("duration", "width", "height", "fps", "has_audio")})
        elif typ == "img":
            entry.update({k: v for k, v in assetmeasure.probe(dst).items() if k in ("width", "height")})
        else:
            try:
                data = json.loads(dst.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            if not isinstance(data, dict) or "layers" not in data:
                dst.unlink()
                raise NveError(f"{src.name}: not a Lottie JSON")
            entry.update({"format": "lottie", "name": name})   # used by name in the stamp `emoji` prop
            if re.match(r"^[0-9a-f]{4,6}(_[0-9a-f]{4,6})*$", name):
                entry["codepoint"] = name
    if mood and typ != "bgm":
        entry["mood"] = mood
    entry["files"] = _entry_files(lib, {"main": dst})
    cat["assets"][aid] = entry
    _save(ws, cat)
    return {"id": aid, "ref": f"lib:{aid}", **{k: v for k, v in entry.items() if k != "files"},
            "path": str(dst)}


def remove(ws: Path, aid: str) -> dict:
    cat = load(ws)
    a = cat["assets"].pop(aid, None)
    if not a:
        raise NveError(f"{aid} is not in the personal library")
    for f in a["files"].values():
        (ws / "library" / f["path"]).unlink(missing_ok=True)
    _save(ws, cat)
    return {"removed": aid}


def migrate(ws: Path) -> list[str]:
    """Catalog library/bgm/<name>/ folders made before ADR 056 (HeyGen music with meta.json), in place. Files are not
    moved, so old storyboards keep resolving. The Noto emoji download cache (library/emoji-noto) is not a user
    resource and stays out."""
    lib = ws / "library"
    cat = load(ws)
    known = {f["path"] for a in cat["assets"].values() for f in a["files"].values()}
    added = []
    for d in sorted((lib / "bgm").glob("*/")) if (lib / "bgm").is_dir() else []:
        audio = next((f for f in sorted(d.iterdir()) if f.suffix.lower() in EXTS["bgm"]), None)
        aid = f"bgm/{d.name}"
        if not audio or aid in cat["assets"] or audio.relative_to(lib).as_posix() in known:
            continue
        meta = {}
        if (d / "meta.json").exists():
            try:
                meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            except ValueError:
                meta = {}
        info = assetmeasure.probe(audio)
        b = assetmeasure.bpm(audio)
        e = {"type": "bgm", "pack": "bgm", "title": meta.get("title", d.name), "mood": meta.get("mood", []),
             "source": {"url": "file:" + audio.name, "title": str(meta.get("source", ""))[:200] or d.name},
             "license": {"id": "unknown"}, "attribution": meta.get("credit"), "tags": [],
             "duration": info.get("duration", 0.0), "loudness": assetmeasure.loudness(audio), "bpm": b or None,
             "energy": assetmeasure.energy(audio), "loopable": False, "vocals": False,
             "files": _entry_files(lib, {"main": audio})}
        if assetmeasure.tempo(b):
            e["tempo"] = assetmeasure.tempo(b)
        cat["assets"][aid] = e
        added.append(aid)
    if added:
        _save(ws, cat)
        log(f"personal library: catalogued {', '.join(added)}")
    return added


def listing(ws: Path, typ: str) -> list[dict]:
    """Saved items of one type, for the assistant to OFFER (never to use without asking)."""
    migrate(ws)
    typ = assetlib.LIB_TYPES.get(typ, typ)
    out = []
    for a in assetlib.find(typ, personal=True):
        keep = ("title", "roles", "concept", "mood", "tags", "duration", "bpm", "tempo", "energy", "width", "height",
                "license")
        out.append({"ref": f"lib:{a['id']}", **{k: a[k] for k in keep if a.get(k) not in (None, [], "")},
                    "license": a["license"]["id"], "credit_required": bool(a.get("attribution"))})
    return out
