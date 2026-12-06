"""The licence of every asset a render uses (audit E4-01 / D-03): music, sound effects, voice-overs and emoji,
on the video and on its cover. QC lists them in `renders/final_vN.qc.json` and warns on `unknown`; the credit
lines go to `renders/final_vN.credits.txt`."""
from __future__ import annotations

import json
from pathlib import Path

NOTO = "Emoji: Google Noto (CC BY 4.0)"
FREE = {"CC0-1.0", "own", "personal"}   # no credit line needed


def _storyboard_entries(sb: dict, project_dir: Path, ws: Path | None) -> dict[str, dict]:
    """Resolved file path -> the storyboard audio entry that put it there (it may carry `license` / `credit`)."""
    from nve import assets
    from nve.paths import NveError
    out = {}
    for a in (sb.get("tracks") or {}).get("audio", []):
        if a.get("asset"):
            try:
                out[str(assets.resolve(a["asset"], project_dir, ws).resolve())] = a
            except NveError:
                pass
    return out


def _record(path: str, kind: str, entries: dict[str, dict], project_dir: Path, ws: Path | None) -> dict:
    from nve import assetlib
    p = Path(path)
    rec = {"kind": kind, "file": p.name}
    hit = assetlib.asset_for_path(p)
    e = entries.get(str(p.resolve())) or {}
    meta = p.parent / "meta.json"
    if hit:
        aid, a = hit
        rec.update({"id": aid, "license": (a.get("license") or {}).get("id", "unknown"), "credit": a.get("attribution")})
    elif e.get("license"):
        rec.update({"license": e["license"], "credit": e.get("credit")})
    elif kind != "emoji" and meta.exists():
        m = json.loads(meta.read_text(encoding="utf-8"))
        lic = m.get("license")
        rec.update({"license": (lic.get("id") if isinstance(lic, dict) else lic) or "unknown", "credit": m.get("credit")})
    elif kind == "emoji" and ws and p.parent == ws / "library" / "emoji-noto":
        rec.update({"license": "CC-BY-4.0", "credit": NOTO})
    elif kind == "voice" and _inside(p, project_dir):
        rec.update({"license": "own", "credit": None})   # the user's recording or a voice made for this video
    else:
        rec.update({"license": "unknown", "credit": e.get("credit")})
    return rec


def _inside(p: Path, d: Path) -> bool:
    try:
        p.resolve().relative_to(d.resolve())
        return True
    except ValueError:
        return False


def used(plans: list[dict], sb: dict, project_dir: Path, ws: Path | None) -> list[dict]:
    """One record per distinct file used by these compose plans (the video's, then the cover's)."""
    entries = _storyboard_entries(sb, project_dir, ws)
    seen, out = set(), []
    for plan in plans:
        files = ([(plan["bgm"]["path"], "music")] if plan.get("bgm") else []) \
            + [(x["path"], "voice" if x.get("kind") == "voice" else "sfx") for x in plan.get("sfx", [])] \
            + [(e["path"], "emoji") for s in plan.get("stamps", []) for e in (s.get("emoji") or []) if e.get("path")]
        for path, kind in files:
            if path not in seen:
                seen.add(path)
                out.append(_record(path, kind, entries, project_dir, ws))
    return out


def warnings(records: list[dict]) -> list[str]:
    out = []
    for r in records:
        if r["license"] == "unknown":
            out.append(f"{r['kind']} {r['file']}: licence unknown; the user must own the rights or have permission "
                       "to post it (put `license` and `credit` on its storyboard audio entry when known)")
        elif r["license"] not in FREE and r["license"].startswith("CC-BY") and not r.get("credit"):
            out.append(f"{r['kind']} {r['file']}: {r['license']} needs a credit line and none is known")
    return out


def credits(records: list[dict], first: list[str] | None = None) -> list[str]:
    out = list(first or [])
    for r in records:
        if r.get("credit") and r["license"] not in FREE and r["credit"] not in out:
            out.append(r["credit"])
    return out
