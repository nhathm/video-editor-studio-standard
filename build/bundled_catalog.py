#!/usr/bin/env python3
"""Write packs/catalog.json (nve.assets/1, ADR 054) for the packs bundled in the install.

    python3 build/bundled_catalog.py          # rewrite packs/catalog.json
    python3 build/bundled_catalog.py --check  # exit 1 when it is out of date (the tests run this)

Sources: packs/bgm/bgm.json, packs/fonts/fonts.json, packs/emoji-noto/*.json (names in emoji-noto/emoji.json) and packs/LICENSES.json. Run it after
`nve fonts sync` or any change to a bundled pack. The resource repos write their own catalogs with their tools/.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKS = ROOT / "packs"
OUT = PACKS / "catalog.json"
OFL = {"id": "OFL-1.1", "url": "https://openfontlicense.org"}
CC_BY = {"id": "CC-BY-4.0", "url": "https://creativecommons.org/licenses/by/4.0/"}


def _file(p: Path) -> dict:
    return {"path": p.relative_to(PACKS).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            "bytes": p.stat().st_size}


def build() -> dict:
    assets: dict[str, dict] = {}
    bgm = json.loads((PACKS / "bgm" / "bgm.json").read_text(encoding="utf-8"))
    for key, t in sorted(bgm["tracks"].items()):
        f = next(p for p in sorted((PACKS / "bgm").glob(f"{key}.*")) if p.suffix != ".json")
        assets[f"bgm/{key}"] = {
            "type": "bgm", "pack": "bgm", "files": {"main": _file(f)}, "title": t["title"],
            "mood": t["mood"], "tempo": t.get("tempo"), "tags": ["kevin-macleod"],
            **{k: t[k] for k in ("bpm", "energy", "duration", "loudness", "loopable", "vocals") if k in t},
            "source": {"url": "https://incompetech.com", "author": "Kevin MacLeod", "title": t["title"]},
            "license": CC_BY, "attribution": bgm["credit_template"].format(title=t["title"])}
    fonts = json.loads((PACKS / "fonts" / "fonts.json").read_text(encoding="utf-8"))
    for fam in fonts["families"]:
        name = fam["family"].replace(" ", "")
        d = PACKS / "fonts" / name
        files = {}
        for p in sorted(d.glob("*")):
            if p.suffix == ".ttf":
                key = "variable" if "[" in p.name else p.stem.split("-", 1)[-1]
                files[key if key not in files else p.stem] = _file(p)
            elif p.name == "OFL.txt":
                files["license"] = _file(p)
        if not any(k != "license" for k in files):
            continue
        assets[f"font/{name}"] = {
            "type": "font", "pack": f"fonts/{name}", "files": files, "family": fam["family"], "vietnamese": True,
            "role": fam["role"], "tags": [fam["role"]],
            "source": {"url": f"https://github.com/google/fonts/tree/main/ofl/{fam['dir']}", "author": "Google Fonts"},
            "license": OFL, "attribution": None}
    index = json.loads((PACKS / "emoji-noto" / "emoji.json").read_text(encoding="utf-8"))["emoji"]
    for p in sorted((PACKS / "emoji-noto").glob("*.json")):
        if p.name == "emoji.json":
            continue
        cp = p.stem.lower()
        meta = index.get(cp) or sys.exit(f"packs/emoji-noto/emoji.json has no entry for {cp}")
        assets[f"emoji/{cp}"] = {
            "type": "emoji", "pack": "emoji-noto", "files": {"main": _file(p)}, "codepoint": cp, "format": "lottie",
            "name": meta["name"], "category": meta["category"], "tags": ["noto", *meta["tags"]],
            "source": {"url": f"https://fonts.gstatic.com/s/e/notoemoji/latest/{cp}/lottie.json", "author": "Google"},
            "license": CC_BY, "attribution": "Emoji: Google Noto (CC BY 4.0)"}
    packs: dict[str, dict] = {}
    for a in assets.values():
        s = packs.setdefault(a["pack"], {"bytes": 0, "files": 0})
        for f in a["files"].values():
            s["bytes"] += f["bytes"]
            s["files"] += 1
    return {"schema": "nve.assets/1", "source": "bundled", "tier": "free", "version": 1,
            "licenses_allowed": ["CC-BY-4.0", "OFL-1.1"], "packs": dict(sorted(packs.items())),
            "assets": dict(sorted(assets.items()))}


def render() -> str:
    return json.dumps(build(), ensure_ascii=False, indent=1) + "\n"


def main() -> None:
    text = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            sys.exit("packs/catalog.json is out of date: run python3 build/bundled_catalog.py")
        return
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(build()['assets'])} assets)")


if __name__ == "__main__":
    main()
