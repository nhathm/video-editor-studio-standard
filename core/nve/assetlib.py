"""Asset libraries in the `nve.assets/1` catalog format (ADR 054). The only module that reads asset catalogs.

Sources, first match wins:
    1. asset repos listed in resources.json ("kind": "assets"), in file order; an entry with "edition": "<feature>"
       is used only when `edition.has(feature)` (the Pro library: "pro_assets")
    2. the packs bundled in the install (packs/catalog.json), so nve renders with no network

Listing and searching read catalogs only. A remote catalog is fetched once and cached (pinned by SHA-256 in
resources.json); its files are fetched pack by pack the first time one is used. A source that cannot be reached is
skipped for the rest of the process with one log line.

Asset ids are "<type>/<name>" with type sfx, bgm, font or emoji. `lib:<type>/<name>` refs and the aliases a catalog
lists resolve here (`lib:lottie/…` = emoji).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from nve import edition
from nve.paths import INSTALL_ROOT, NveError
from nve.util import log

SCHEMA = "nve.assets/1"
SCHEMA_PATH = Path(__file__).parent / "schema" / "assets.schema.json"
BUNDLED = INSTALL_ROOT / "packs" / "catalog.json"
LIB_TYPES = {"sfx": "sfx", "bgm": "bgm", "font": "font", "lottie": "emoji", "emoji": "emoji"}


@dataclass
class Source:
    name: str                      # resources.json id, or "bundled"
    root: Path | None              # folder the catalog's file paths are relative to (remote: the cache)
    data: dict
    remote: bool = False
    _alias: dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        for aid, a in self.data["assets"].items():
            typ = aid.split("/", 1)[0]
            for al in a.get("aliases", []):
                self._alias.setdefault(f"{typ}/{al}", aid)

    def get(self, aid: str) -> tuple[str, dict] | None:
        aid = aid if aid in self.data["assets"] else self._alias.get(aid, "")
        return (aid, self.data["assets"][aid]) if aid else None


_cache: dict[str, list[Source]] = {}


def reset() -> None:
    """Forget loaded catalogs (tests, or after resources.json changed)."""
    _cache.clear()


def validate(data: dict) -> list[str]:
    try:
        import jsonschema
    except ImportError:
        return [] if data.get("schema") == SCHEMA and isinstance(data.get("assets"), dict) else ["not nve.assets/1"]
    v = jsonschema.Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    return [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in v.iter_errors(data)]


def _load_remote(rid: str, e: dict, fetch: bool) -> Source | None:
    from nve import resources
    if fetch:
        f = resources.assets_catalog(rid)
    else:
        f = Path.home() / ".cache" / "nve" / rid / f"catalog-{e['sha256'][:16]}.json"
        f = f if f.exists() else None
    if not f:
        return None
    data = json.loads(f.read_text(encoding="utf-8"))
    errs = validate(data)
    if errs:
        log(f"{rid}: catalog is not {SCHEMA} ({errs[0]}); skipped")
        return None
    return Source(rid, resources.assets_files_root(rid), data, remote=True)


def sources(fetch: bool = True) -> list[Source]:
    """Usable sources in lookup order. fetch=False: only catalogs already on disk (no network)."""
    key = "fetch" if fetch else "local"
    if key in _cache:
        return _cache[key]
    from nve import resources
    out: list[Source] = []
    for rid, e in resources.asset_sources().items():
        feat = e.get("edition")
        if feat and not edition.has(feat):
            continue
        s = _load_remote(rid, e, fetch)
        if s:
            out.append(s)
    if BUNDLED.exists():
        out.append(Source("bundled", BUNDLED.parent, json.loads(BUNDLED.read_text(encoding="utf-8"))))
    _cache[key] = out
    return out


def _norm(ref: str) -> str:
    typ, _, name = ref.partition("/")
    return f"{LIB_TYPES.get(typ, typ)}/{name}"


def lookup(aid: str) -> tuple[Source, str, dict] | None:
    """(source, canonical id, asset) for an id or alias such as "sfx/whoosh" or "lottie/1f525"."""
    aid = _norm(aid)
    for s in sources():
        hit = s.get(aid)
        if hit:
            return s, hit[0], hit[1]
    return None


def file_path(s: Source, asset: dict, key: str = "main") -> Path:
    """Local path of one file of an asset, fetching its pack first when the source is remote."""
    if key not in asset["files"]:
        raise NveError(f"asset has no '{key}' file")
    if s.remote:
        from nve import resources
        files = [f for a in s.data["assets"].values() if a["pack"] == asset["pack"] for f in a["files"].values()]
        if sum(f.get("bytes", 0) for f in files) > resources.WHOLE_PACK_MAX:   # big pack (music): this asset only
            resources.assets_files(s.name, {f["path"]: f["sha256"] for f in asset["files"].values()})
        else:
            resources.assets_pack(s.name, asset["pack"], {f["path"]: f["sha256"] for f in files})
    return s.root / asset["files"][key]["path"]


def resolve(aid: str) -> Path | None:
    hit = lookup(aid)
    if not hit:
        return None
    s, _, a = hit
    return file_path(s, a)


def find(typ: str, roles: list[str] | None = None, tags: list[str] | None = None,
         mood: list[str] | None = None) -> list[dict]:
    """Assets of a type matching every role and tag given and any mood given; shadowed ids appear once."""
    typ = LIB_TYPES.get(typ, typ)
    seen: set[str] = set()
    out = []
    for s in sources():
        for aid, a in s.data["assets"].items():
            if a["type"] != typ or aid in seen or a.get("deprecated"):
                continue
            seen.add(aid)
            if roles and not set(roles) <= set(a.get("roles", [])):
                continue
            if tags and not set(tags) <= set(a.get("tags", [])):
                continue
            if mood and not set(mood) & set(a.get("mood", [])):
                continue
            out.append({"id": aid, "library": s.name, **{k: v for k, v in a.items() if k != "files"}})
    return out


def names(typ: str) -> set[str]:
    """Names usable after lib:<type>/ (ids and aliases), without fetching any file."""
    typ = LIB_TYPES.get(typ, typ)
    out: set[str] = set()
    for s in sources():
        for aid, a in s.data["assets"].items():
            if a["type"] == typ:
                out.add(aid.split("/", 1)[1])
                out.update(a.get("aliases", []))
    return out


def font_dir(family: str) -> Path | None:
    """Folder holding a font family's files (fetched when remote). Both compose engines read fonts from here."""
    key = family.replace(" ", "")
    hit = lookup(f"font/{key}")
    if not hit:
        for s in sources():
            for aid, a in s.data["assets"].items():
                if a["type"] == "font" and a.get("family", "").lower() == family.lower():
                    hit = (s, aid, a)
                    break
            if hit:
                break
    if not hit:
        return None
    s, _, a = hit
    k = next((k for k in ("Regular", "Bold", "Black", "variable") if k in a["files"]), next(iter(a["files"])))
    return file_path(s, a, k).parent


def font_file(family: str, styles: tuple[str, ...] = ("Black", "Bold")) -> Path | None:
    """The first static style found (default: the heaviest), else any .ttf of the family."""
    d = font_dir(family)
    if not d:
        return None
    for style in styles:
        f = d / f"{family.replace(' ', '')}-{style}.ttf"
        if f.exists():
            return f
    files = sorted(d.glob("*.ttf"))
    return files[0] if files else None


def asset_for_path(path: str | Path) -> tuple[str, dict] | None:
    """(id, asset) for a file that came from a catalog (no network: only catalogs already loaded or cached)."""
    p = Path(path).resolve()
    for s in sources(fetch=False):
        root = s.root.resolve()
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        for aid, a in s.data["assets"].items():
            if any(f["path"] == rel for f in a["files"].values()):
                return aid, a
    return None


def credits(paths: list[str | Path]) -> list[str]:
    """Attribution lines for the catalog assets among `paths`, in order, without repeats."""
    out: list[str] = []
    for p in paths:
        hit = asset_for_path(p)
        line = hit[1].get("attribution") if hit else None
        if line and line not in out:
            out.append(line)
    return out
