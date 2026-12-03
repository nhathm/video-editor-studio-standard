"""Music from a link (ADR 056 section 4), every edition.

    from_link    the whole soundtrack of a public video as the project's music: no separation from the voice,
                 levelled to -14 LUFS, credited with the video's title and link, licence unknown (the user decides)
    similar      the library tracks closest to that soundtrack (bpm, energy, length, mood words from the title and
                 description), the copyright-safe alternative

Both take a URL or a local audio/video file. The skill asks the user which one first, and asks before saving the
music to the personal library (`nve assets add`).
"""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from nve import assetlib, assetmeasure
from nve.download import fetch_audio, is_url
from nve.paths import NveError, project_dir
from nve.util import log
from nve.personal import slug

NOTICE = ("Music from YouTube/Facebook usually has an owner: the platform may mute or block a post that uses it. "
          "Using it is the user's choice.")


def _source(ws: Path, src: str, tmp: Path) -> tuple[Path, dict]:
    if is_url(src):
        log("downloading the video's audio")
        return fetch_audio(src, tmp)
    p = Path(src).expanduser()
    if not p.is_file():
        raise NveError(f"{src}: not a link and not a file")
    return p, {"title": p.stem}


def profile(audio: Path) -> dict:
    b = assetmeasure.bpm(audio)
    return {"duration": assetmeasure.probe(audio).get("duration"), "bpm": b or None, "tempo": assetmeasure.tempo(b),
            "energy": assetmeasure.energy(audio)}


def from_link(ws: Path, src: str, name: str | None = None, project: str | None = None) -> dict:
    """Put the soundtrack of `src` into projects/<project>/assets/music/<name>/ (or the workspace's inbox when no
    project) with a meta.json carrying the credit line that renders/<name>.credits.txt picks up."""
    with tempfile.TemporaryDirectory() as t:
        audio, info = _source(ws, src, Path(t))
        title = (info.get("title") or "music").strip()
        name = name or slug(title)
        base = project_dir(ws, project) / "assets" if project else ws / "inbox"
        d = base / "music" / name
        d.mkdir(parents=True, exist_ok=True)
        dst = d / f"{name}.m4a"
        loud = assetmeasure.level_music(audio, dst)
    url = info.get("webpage_url") or (src if is_url(src) else None)
    credit = f"Music from: {title}" + (f" ({url})" if url else "")
    meta = {"title": title, "source": url or f"file:{Path(src).name}", "license": "unknown", "credit": credit,
            "uploader": info.get("uploader"), **profile(dst), "loudness": loud}
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    rel = dst.relative_to(project_dir(ws, project)).as_posix() if project else str(dst)
    return {"asset": rel, "path": str(dst), **meta, "notice": NOTICE,
            "save_hint": f"after the render, ask whether to keep it: nve assets add bgm {dst} --name {name} "
                         f"--license unknown --source-url {url or 'file'} --attribution \"{credit}\""}


def _mood_words(info: dict) -> set[str]:
    text = f"{info.get('title') or ''} {info.get('description') or ''}".lower()
    return set(re.findall(r"[\wÀ-ỹ]+", text))


def _bpm_gap(a: float | None, b: float | None) -> float:
    if not a or not b:
        return 30.0
    return min(abs(a - b), abs(2 * a - b), abs(a - 2 * b))   # half/double tempo reads the same under a voice


def similar(ws: Path, src: str, project: str | None = None, top: int = 5) -> dict:
    """Library tracks (shipped libraries, never the personal one) closest to the soundtrack of `src`."""
    with tempfile.TemporaryDirectory() as t:
        audio, info = _source(ws, src, Path(t))
        prof = profile(audio)
    words = _mood_words(info)
    scored = []
    for a in assetlib.find("bgm"):
        mood = [m.lower() for m in a.get("mood", [])]
        hits = [m for m in mood if set(m.split()) <= words]
        score = (_bpm_gap(prof["bpm"], a.get("bpm")) + 12 * abs((a.get("energy") or 2) - prof["energy"])
                 - 8 * len(hits))
        scored.append((score, a, hits))
    scored.sort(key=lambda x: x[0])
    out = [{"ref": f"lib:{a['id']}", "title": a.get("title"), "bpm": a.get("bpm"), "energy": a.get("energy"),
            "mood": a.get("mood", []), "duration": a.get("duration"), "matched_mood": hits,
            "credit_required": bool(a.get("attribution"))} for _, a, hits in scored[:top]]
    return {"reference": {"title": info.get("title"), **prof}, "tracks": out}
