"""Pipeline stages S1-S9. Each stage reads/writes files in the project folder, so any stage can be
re-run on its own and the skill can resume a project in a new session."""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import shutil
from pathlib import Path

from nve import compose_plan, encode, registry, storyboard as SB, taste, timeline, timing
from nve.engines import Ctx, chain, run_capability
from nve.engines import denoise
from nve.paths import NveError
from nve.project import Project
from nve.util import dump_json, duration, log, media_info, run

LABELS_VI = {"cut_strategy": {"speech": "theo lời nói", "visual": "theo hình", "beat": "theo nhịp nhạc", "hybrid": "kết hợp"}}


def _elevenlabs_reachable(ctx: Ctx) -> bool:
    """False when doctor's network check found api.elevenlabs.io blocked (claude.ai without the allowlist)."""
    return ((ctx.env or {}).get("network") or {}).get("api.elevenlabs.io") is not False


def _better_transcripts(ctx: Ctx) -> str:
    """What to offer for a better transcript. On claude.ai Free no domain can be added, so ElevenLabs is out of
    reach there: never send that user to the allowlist (a 1.0.13 chat told a Free user to add api.elevenlabs.io)."""
    if _elevenlabs_reachable(ctx):
        return ("Offer: `nve connect elevenlabs` (Scribe, best for Vietnamese and noisy audio), then `nve ingest` "
                "again.")
    return ("ElevenLabs is blocked in this sandbox: do not suggest a key or adding a domain (the claude.ai Free plan "
            "cannot add domains); mention the allowlist only if the user says they are on Claude Pro or higher. "
            "Offer captions from the words the user pastes instead.")


# ───────────────────────── S1 ingest ─────────────────────────
def ingest(prj: Project, ctx: Ctx, language: str | None = None, transcribe: str = "auto") -> dict:
    meta = prj.meta
    out = {"sources": [], "language": language}
    for s in meta["sources"]:
        path = prj.p(s["path"])
        info = media_info(path)
        info["id"] = s["id"]
        info["rel"] = s["path"]
        # once here, then cached: render timings name their input by it (same file = comparable timings)
        info["sha256"] = timing.file_sha256(path, prj.p("analysis", "hashes.json"))
        tpath = prj.p("analysis", "transcripts", f"{s['id']}.json")
        if info["kind"] == "video" and info["has_audio"] and transcribe != "no":
            if tpath.exists():
                info["transcript"] = f"analysis/transcripts/{s['id']}.json"
            else:
                try:
                    res = run_capability("transcribe", {"src": str(path), "out": str(tpath), "work": str(prj.p("work")),
                                                        "language": language}, ctx)
                    info["transcript"] = f"analysis/transcripts/{s['id']}.json"
                    info["transcript_engine"] = res["engine"]
                except NveError as e:
                    info["transcript_error"] = str(e)
                    log(f"no transcript for {s['id']}: {e}")
        if info["kind"] == "video" and info["has_audio"] and transcribe != "no" and tpath.exists():
            _retry_on_denoised(prj, ctx, s, tpath, language, info)
        if info.get("transcript"):
            eng = _transcript_engine(prj.p(info["transcript"]))
            info.setdefault("transcript_engine", eng)
            info["needs_review"] = eng != "scribe"
            sp = timeline.silences_path(prj.p(info["transcript"]))
            if eng != "scribe" and not sp.exists():
                dump_json(sp, [[round(a, 3), round(b, 3)] for a, b in silences(path)])
        if info["kind"] in ("video", "image"):
            info["greenscreen"] = detect_greenscreen(path, info)
        if info["kind"] == "video" and info["has_audio"]:
            info["loudness_lufs"] = loudness(path)
            info["noise"] = denoise.measure_noise(path)
        words = timeline.load_words(prj.p(info["transcript"])) if info.get("transcript") else []
        if info["kind"] == "video" and info["has_audio"] and not words:
            # no transcript engine worked, or the one that ran heard no words (noise, music, a quiet voice):
            # estimate speech from the audio and keep its pauses for cutting. An empty transcript must not
            # read as "this clip has no speech" (that turned a noisy talking clip into a mute-audio question).
            if info.pop("transcript", None):   # an empty transcript would make plan drop the clip
                info["transcript_empty"] = True
            sp = prj.p("analysis", "transcripts", f"{s['id']}.silences.json")
            holes = silences(path)
            dump_json(sp, [[round(a, 3), round(b, 3)] for a, b in holes])
            voiced = info["duration"] - sum(b - a for a, b in holes)
            info["speech_ratio"] = round(voiced / info["duration"], 2) if info["duration"] else 0.0
            info["speech_estimated_from"] = "audio (no transcript: no captions, cuts on pauses only)"
            info["words"] = 0
            info["needs_review"] = False
            out["sources"].append(info)
            continue
        # speaking time = runs of words with short gaps, so natural pauses between words count as speech
        talk = sum(b - a for a, b in timeline.speech_ranges(words, info["duration"], 0.6, 0, 0, drop_fillers=False))
        info["words"] = len(words)
        info["speech_ratio"] = round(talk / info["duration"], 2) if info["duration"] else 0.0
        out["sources"].append(info)
    vids = [x for x in out["sources"] if x["kind"] == "video"]
    tot = sum(x["duration"] for x in vids) or 1
    ratio = sum(x["speech_ratio"] * x["duration"] for x in vids) / tot
    images = sum(1 for x in out["sources"] if x["kind"] == "image")
    out["speech_ratio"] = round(ratio, 2)
    out["suggested_strategy"] = "speech" if ratio >= 0.6 else ("hybrid" if ratio >= 0.25 else "visual")
    if images and not vids:
        out["suggested_strategy"] = "visual"
    quiet = [x for x in out["sources"] if x["kind"] == "video" and x.get("has_audio") and x.get("speech_ratio", 0) < 0.3]
    if quiet:
        out["ask_mute_audio"] = [{"source": x["id"], "loudness_lufs": x.get("loudness_lufs"),
                                  "noisy": (x.get("loudness_lufs") or -99) > -30} for x in quiet]
        out["hint_mute_audio"] = ("These clips have no speech. Ask the user whether to drop their own sound "
                                  "(sources[].audio = \"mute\") and let the music carry the video.")
    gs = [x["id"] for x in out["sources"] if (x.get("greenscreen") or {}).get("likely")]
    if gs:
        out["greenscreen_sources"] = gs
        out["hint_greenscreen"] = ("Green screen detected: plan draft turns on style.key and a default background. "
                                   "Look at a frame: if text on products reads backwards (front camera), set output.flip.")
    noisy = [x["id"] for x in out["sources"] if (x.get("noise") or {}).get("noisy")]
    if noisy:
        out["denoise_sources"] = noisy
        out["hint_denoise"] = (
            "Background noise measured on " + ", ".join(noisy) + ": plan draft sets sources[].denoise = \"reduce\" "
            "(clear voice, background about 18 dB quieter, some air kept). Say so in one line when you show the plan; "
            "do not ask. The user may switch a clip to \"remove\" (background out, e.g. when music goes over it) or "
            "\"off\" (original sound).")
    lost = [x for x in out["sources"] if x.get("transcript_error") or x.get("transcript_empty")]
    if lost:
        out["transcript_missing"] = [{"source": x["id"], "engine": x.get("transcript_engine"),
                                      "error": x.get("transcript_error"), "speech_ratio_estimated": x["speech_ratio"],
                                      "loudness_lufs": x.get("loudness_lufs")} for x in lost]
        out["hint_transcript"] = (
            "No usable transcript for " + ", ".join(x["id"] for x in lost) + ". Tell the user in one line, with the "
            "engine error if there is one: captions and word-level cuts need a transcript, so the edit cuts on pauses "
            "only. Sound is heard on speech_ratio_estimated of the clip: if that clip is someone talking, the speech "
            "engine could not make out the words (noise, music, a quiet or distant voice). " + _better_transcripts(ctx)
            + " Do not retry other engines by hand and do not write a transcript yourself. If the clip is not "
            "someone talking (B-roll, music), say nothing about it and ask whether to mute its sound instead.")
    if any(x.get("needs_review") for x in out["sources"]):
        out["next"] = ("Transcript came from whisper: proof-read it before planning "
                       "(`nve transcript show`, write the corrections file, `nve transcript check`)."
                       + ("" if _elevenlabs_reachable(ctx) else " " + _better_transcripts(ctx)))
    out["suggested_template"] = {"speech": "core:talking-head", "hybrid": "core:talking-head", "visual": "core:product-ad"}[out["suggested_strategy"]]
    dump_json(prj.p("analysis", "ingest.json"), out)
    prj.log("ingest", [f"{x['id']}: {x['kind']} {x.get('width', '')}x{x.get('height', '')} {x['duration']}s"
                       f"{' HDR' if x.get('hdr') else ''}, speech {int(x['speech_ratio'] * 100)}%"
                       f"{', transcript ' + x.get('transcript_engine', 'cached') if x.get('transcript') else ''}"
                       for x in out["sources"]] + [f"suggested cut strategy: {out['suggested_strategy']}"])
    return out


def loudness(path: Path) -> float | None:
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "ebur128", "-f", "null", "-"], check=False)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr or "")
    return float(m[-1]) if m else None


def detect_greenscreen(path: Path, info: dict) -> dict:
    """Share of strongly green pixels in the frame border (top band + sides) on 3 frames. A green
    screen fills the border; a green shirt or plant does not. Also samples the screen colour."""
    import numpy as np
    from PIL import Image
    tmp = path.parent.parent / "work" / "gs"
    tmp.mkdir(parents=True, exist_ok=True)
    times = [0.0] if info["kind"] == "image" else [info["duration"] * f for f in (0.2, 0.5, 0.8)]
    ratios, cols = [], []
    for k, t in enumerate(times):
        p = tmp / f"{path.stem}_{k}.png"
        seek = [] if info["kind"] == "image" else ["-ss", f"{t:.2f}"]   # ffmpeg 7 returns no frame for -ss 0 on a still
        run(["ffmpeg", "-v", "error", "-y", *seek, "-i", str(path), "-frames:v", "1", "-vf", "scale=270:-2", str(p)])
        a = np.asarray(Image.open(p).convert("RGB")).astype(np.int16)
        h, w = a.shape[:2]
        border = np.concatenate([a[: h // 6].reshape(-1, 3), a[:, : w // 8].reshape(-1, 3), a[:, -w // 8:].reshape(-1, 3)])
        r, g, b = border[:, 0], border[:, 1], border[:, 2]
        m = (g > r + 25) & (g > b + 25) & (g > 60)
        ratios.append(float(m.mean()))
        if m.any():
            cols.append(np.median(border[m], axis=0))
    ratio = round(sum(ratios) / len(ratios), 2)
    out = {"border_green": ratio, "likely": ratio >= 0.35}
    if cols and out["likely"]:
        c = np.median(np.array(cols), axis=0).astype(int)
        out["screen"] = "#{:02X}{:02X}{:02X}".format(*c)
    return out


def silences(path: Path, noise_db: float | None = None, min_d: float = 0.4) -> list[tuple[float, float]]:
    """Pauses measured on the audio. Without noise_db, pick the loudest threshold that still calls
    at most ~30 % of the clip silent (adapts to room noise)."""
    def detect(db: float) -> list[tuple[float, float]]:
        r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af",
                 f"silencedetect=noise={db}dB:d={min_d}", "-f", "null", "-"], check=False)
        st = [max(0.0, float(x)) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr or "")]
        en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr or "")]
        return list(zip(st, en))
    if noise_db is not None:
        return detect(noise_db)
    total = duration(path) or 1
    best: list[tuple[float, float]] = []
    for db in (-45, -40, -36, -32, -28, -25):
        h = detect(db)
        if sum(e - s for s, e in h) / total > 0.30:
            break
        best = h
    return best


# ───────────────────────── transcript review (L0 / whisper) ─────────────────────────
def _transcript_engine(path: Path) -> str:
    try:
        return json.loads(path.read_text()).get("engine") or "scribe"
    except Exception:
        return "unknown"


def transcript_show(prj: Project, src: str | None = None) -> list[dict]:
    """Numbered words, one line per phrase, for Claude to proof-read."""
    res = []
    for s in prj.meta["sources"]:
        if src and s["id"] != src:
            continue
        t = prj.p("analysis", "transcripts", f"{s['id']}.json")
        if not t.exists():
            continue
        words = timeline.load_raw_words(t)
        cp = timeline.corrections_path(t)
        fixes = json.loads(cp.read_text()).get("fixes", []) if cp.exists() else []
        lines, cur = [], []
        for i, w in enumerate(words):
            cur.append(f"{i}:{timeline.clean_text(w['text'])}")
            gap = i + 1 < len(words) and words[i + 1]["start"] - w["end"] > 0.35
            if gap or w["text"].rstrip()[-1:] in ".?!" or len(cur) >= 14 or i + 1 == len(words):
                lines.append(f"[{words[i - len(cur) + 1]['start']:.1f}s] " + " ".join(cur))
                cur = []
        eng = _transcript_engine(t)
        res.append({"source": s["id"], "engine": eng, "needs_review": eng != "scribe",
                    "corrections_file": str(cp.relative_to(prj.path)), "existing_fixes": len(fixes), "lines": lines})
    return res


def transcript_check(prj: Project, ctx: Ctx) -> dict:
    out = {}
    for s in prj.meta["sources"]:
        t = prj.p("analysis", "transcripts", f"{s['id']}.json")
        cp = timeline.corrections_path(t)
        if not cp.exists():
            continue
        try:
            fixes = json.loads(cp.read_text()).get("fixes", [])
        except json.JSONDecodeError as e:
            raise NveError(f"{cp.name} is not valid JSON: {e}") from e
        words, problems = timeline.apply_corrections(timeline.load_raw_words(t), fixes)
        out[s["id"]] = {"fixes": len(fixes), "applied": len(fixes) - len(problems), "problems": problems}
    if prj.storyboard_path.exists():
        refresh(prj, ctx)
    prj.log("transcript review", [f"{k}: {v['applied']}/{v['fixes']} fixes applied" for k, v in out.items()])
    return out


# ───────────────────────── visual analysis (shots) ─────────────────────────
def _edge_score(img) -> float:
    from PIL import ImageFilter, ImageStat
    g = img.convert("L").resize((270, int(270 * img.height / img.width)))
    return round(ImageStat.Stat(g.filter(ImageFilter.FIND_EDGES)).var[0], 1)


def _cut_points(path: Path, src: dict, threshold: float) -> tuple[list[float], list[str]]:
    """Shot boundaries of one video: nve.analyze.shots (jump cuts, flashes, fades), else ffmpeg's scene score."""
    from nve.analyze import shots as AS
    try:
        sh = AS.shots_of(str(path), src.get("fps") or 30.0)
        if sh:
            return [x["start"] for x in sh] + [src["duration"]], [x["transition_in"] for x in sh]
    except Exception as e:  # noqa: BLE001 - any decode problem: fall back to ffmpeg
        log(f"shot detector failed on {path.name} ({e}); using ffmpeg scene detection")
    r = run(["ffmpeg", "-hide_banner", "-i", str(path), "-vf", f"select='gt(scene,{threshold})',showinfo",
             "-an", "-f", "null", "-"], check=False)
    cuts = [float(m) for m in re.findall(r"pts_time:([\d.]+)", r.stderr or "")]
    return [0.0] + [c for c in cuts if 0.3 < c < src["duration"] - 0.3] + [src["duration"]], []


def analyze_shots(prj: Project, threshold: float = 0.3) -> dict:
    """Split every video source into shots and score them, then build a contact sheet Claude can
    look at to choose moments (visual cut strategy)."""
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    ing = json.loads(prj.p("analysis", "ingest.json").read_text())
    tmp = prj.p("work", "shots")
    tmp.mkdir(parents=True, exist_ok=True)
    shots = []
    for s in ing["sources"]:
        if s["kind"] == "image":
            shots.append({"id": f"{s['id']}", "src": s["id"], "in": 0.0, "out": 3.0, "image": True})
            continue
        if s["kind"] != "video":
            continue
        bounds, kinds = _cut_points(prj.p(s["rel"]), s, threshold)
        for k, (a, b) in enumerate(zip(bounds, bounds[1:])):
            if b - a >= 0.4:
                shots.append({"id": f"{s['id']}{k + 1}", "src": s["id"], "in": round(a, 2), "out": round(b, 2),
                              **({"cut_in": kinds[k]} if kinds and kinds[k] != "start" else {})})
    thumbs = []
    for sh in shots:
        src = next(x for x in ing["sources"] if x["id"] == sh["src"])
        times = [0.0] if sh.get("image") else [sh["in"] + (sh["out"] - sh["in"]) * f for f in (0.15, 0.5, 0.85)]
        imgs = []
        for j, t in enumerate(times):
            p = tmp / f"{sh['id']}_{j}.jpg"
            seek = [] if sh.get("image") else ["-ss", f"{t:.2f}"]   # ffmpeg 7: -ss 0 on a still gives no frame
            run(["ffmpeg", "-v", "error", "-y", *seek, "-i", str(prj.p(src["rel"])), "-frames:v", "1",
                 "-vf", "scale=360:-2", str(p)])
            imgs.append(Image.open(p).convert("RGB"))
        sharp = [_edge_score(im) for im in imgs]
        bright = [ImageStat.Stat(im.convert("L")).mean[0] for im in imgs]
        motion = (ImageStat.Stat(ImageChops.difference(imgs[0], imgs[-1]).convert("L")).mean[0] if len(imgs) > 1 else 0)
        sh.update({"sharpness": round(min(sharp), 1), "brightness": round(sum(bright) / len(bright)),
                   "motion": round(motion, 1), "t_frames": [round(t, 2) for t in times]})
        sh["flags"] = [f for f, c in (("blurry", min(sharp) < 60), ("dark", sh["brightness"] < 45),
                                      ("overexposed", sh["brightness"] > 215), ("static", motion < 2 and len(imgs) > 1)) if c]
        thumbs.append((sh, imgs))
    # contact sheet: one row per shot, 3 frames + label
    if thumbs:
        tw = 240
        th = max(int(tw * im.height / im.width) for _, ims in thumbs for im in ims)
        rows = []
        for sh, ims in thumbs:
            row = Image.new("RGB", (tw * 3 + 260, th + 8), (24, 24, 28))
            for j, im in enumerate(ims):
                row.paste(im.resize((tw, int(tw * im.height / im.width))), (j * tw, 4))
            d = ImageDraw.Draw(row)
            d.text((tw * 3 + 10, 10), f"{sh['id']}  {sh['in']:.1f}-{sh['out']:.1f}s", fill=(255, 230, 120))
            d.text((tw * 3 + 10, 30), f"sharp {sh['sharpness']}  light {sh['brightness']}", fill=(220, 220, 220))
            d.text((tw * 3 + 10, 50), f"motion {sh['motion']}", fill=(220, 220, 220))
            if sh["flags"]:
                d.text((tw * 3 + 10, 70), ", ".join(sh["flags"]), fill=(255, 120, 120))
            rows.append(row)
        per = 8
        sheets = []
        for k in range(0, len(rows), per):
            chunk = rows[k:k + per]
            sheet = Image.new("RGB", (chunk[0].width, sum(r.height for r in chunk)), (0, 0, 0))
            y = 0
            for r_ in chunk:
                sheet.paste(r_, (0, y))
                y += r_.height
            p = prj.p("analysis", f"shots_sheet_{k // per + 1}.jpg")
            sheet.save(p, quality=85)
            sheets.append(str(p.relative_to(prj.path)))
    else:
        sheets = []
    res = {"shots": shots, "sheets": sheets}
    dump_json(prj.p("analysis", "shots.json"), res)
    return res


# ───────────────────────── S3 plan ─────────────────────────
def output_fps(src: float, vfr: bool = False) -> int:
    """The source's frame rate family (audit A-05): 23.976/24 -> 24, 25 -> 25, 29.97/30 -> 30; 48/50/60 -> half
    (short-form apps play 30 at most). Unknown -> 30. A phone's variable frame rate averages low (20 fps in dim
    light) but it is a 30 fps clip that dropped frames -> 30."""
    if vfr or not src or src <= 0:
        return 30
    while src > 31:
        src /= 2
    return min((24, 25, 30), key=lambda f: abs(f - src))


def plan_draft(prj: Project, ctx: Ctx, template_id: str | None = None, strategy: str | None = None,
               overwrite: bool = False) -> dict:
    if prj.storyboard_path.exists() and not overwrite:
        raise NveError("storyboard.json already exists. Edit it, or pass --overwrite to start a new draft.")
    ing_p = prj.p("analysis", "ingest.json")
    if not ing_p.exists():
        raise NveError("Run `nve ingest` first.")
    ing = json.loads(ing_p.read_text())
    strategy = strategy or ing["suggested_strategy"]
    template_id = template_id or ing["suggested_template"]
    tpl = registry.resolve(template_id, "template", ctx.workspace)
    d = tpl.get("defaults", {})
    o = {**d.get("output", {})}
    first_vid = next((x for x in ing["sources"] if x["kind"] == "video"), None)
    if not o.get("fps"):
        o["fps"] = output_fps(first_vid["fps"], bool(first_vid.get("vfr"))) if first_vid else 30
    sources = [{"id": x["id"], "path": x["rel"], "kind": x["kind"], **({"transcript": x["transcript"]} if x.get("transcript") else {}),
                **({"denoise": "reduce"} if (x.get("noise") or {}).get("noisy") else {})}
               for x in ing["sources"] if x["kind"] in ("video", "image")]
    video = []
    if strategy in ("speech", "hybrid"):
        cfg = tpl.get("cut", {})
        for x in ing["sources"]:
            if x["kind"] == "video" and x.get("transcript"):
                rs = timeline.speech_ranges(timeline.load_words(prj.p(x["transcript"])), x["duration"],
                                            cfg.get("gap", 0.45), cfg.get("pad_in", 0.12), cfg.get("pad_out", 0.20))
                sp = timeline.silences_path(prj.p(x["transcript"]))
                if sp.exists():
                    # whisper stretches words over pauses: also cut the pauses measured on the audio
                    holes = [h for h in json.loads(sp.read_text()) if h[1] - h[0] >= cfg.get("gap", 0.45)]
                    rs = timeline.subtract(rs, holes)
                video += [{"src": x["id"], "in": a, "out": b} for a, b in rs]
            elif x["kind"] == "video" and prj.p("analysis", "transcripts", f"{x['id']}.silences.json").exists():
                holes = [h for h in json.loads(prj.p("analysis", "transcripts", f"{x['id']}.silences.json").read_text())
                         if h[1] - h[0] >= cfg.get("gap", 0.45)]
                rs = timeline.subtract([[0.0, x["duration"]]], holes)
                video += [{"src": x["id"], "in": a, "out": b, "note": "cut on pauses (no transcript)"} for a, b in rs]
            elif x["kind"] == "video":
                video.append({"src": x["id"], "in": 0.0, "out": x["duration"], "note": "no speech found: whole clip"})
            elif x["kind"] == "image":
                video.append({"src": x["id"], "in": 0.0, "out": 2.5, "note": "photo"})
    else:
        shots = analyze_shots(prj)["shots"]
        lo, hi = tpl.get("cut", {}).get("shot_min", 1.5), tpl.get("cut", {}).get("shot_max", 3.5)
        for sh in shots:
            if sh.get("flags") and set(sh["flags"]) & {"blurry", "dark", "overexposed"}:
                continue
            length = min(hi, max(lo, (sh["out"] - sh["in"]) * 0.6))
            mid = (sh["in"] + sh["out"]) / 2
            a = max(sh["in"], mid - length / 2)
            video.append({"src": sh["src"], "in": round(a, 2), "out": round(min(sh["out"], a + length), 2),
                          "note": f"shot {sh['id']} (draft pick, check the contact sheet)"})
    style = json.loads(json.dumps(d.get("style", {})))
    gsrc = [x for x in ing["sources"] if (x.get("greenscreen") or {}).get("likely")]
    if gsrc:
        from nve.background import DEFAULT as BG_DEFAULT
        style["key"] = {"enabled": True, "screen": gsrc[0]["greenscreen"].get("screen", "#1D754E")}
        style.setdefault("background", dict(BG_DEFAULT))
        style.setdefault("person", {"scale": 0.9, "y": 0.0})
        o.setdefault("flip", False)
    sb = {"schema": "nve.storyboard/1", "project": prj.meta.get("name", prj.path.name), "template": template_id,
          "cut_strategy": strategy, "brief": "", "output": o, "style": style, "sources": sources,
          "tracks": {"video": video, "overlay": [], "audio": list(d.get("audio", []))},
          "text_fixes": dict(tpl.get("text_fixes", {})), "engines": {}, "gates": {"plan": None, "preview": None, "final": None}}
    applied = []
    if ctx.workspace:
        applied = taste.apply_defaults(sb, taste.rules_for(taste.load(ctx.workspace), template_id, tpl.get("_chain")))
        if applied:
            ctx.notes.append("taste applied: " + "; ".join(applied))
    errs = SB.validate(sb)
    if errs:
        raise NveError("Draft storyboard is invalid:\n" + "\n".join(errs))
    dump_json(prj.storyboard_path, sb)
    refresh(prj, ctx)
    prj.log("plan draft", [f"template {template_id}, cut strategy {strategy}, {len(video)} ranges"]
            + ([f"taste: {'; '.join(applied)}"] if applied else []))
    return sb


def refresh(prj: Project, ctx: Ctx) -> dict:
    """Validate the storyboard, recompute output-timeline words, rewrite storyboard.md."""
    sb = prj.load_storyboard()
    errs = SB.validate(sb)
    if errs:
        raise NveError("storyboard.json is invalid:\n" + "\n".join(errs))
    reopened = _sync_gates(prj, sb)
    words = SB.words_out(prj.path, sb)
    dump_json(prj.p("analysis", "words_out.json"), words)
    prj.p("storyboard.md").write_text(SB.to_markdown(prj.path, sb, LABELS_VI), encoding="utf-8")
    o = sb["output"]
    dur = timeline.total_duration(sb["tracks"]["video"], o.get("speed", 1.0), o["fps"])
    lines = caption_lines(sb, words, dur, ctx)
    if lines:
        with prj.p("storyboard.md").open("a", encoding="utf-8") as f:
            f.write("\n## Caption lines\n\n" + "\n".join(f"{k + 1}. {x}" for k, x in enumerate(lines)) + "\n")
    res = {"duration": dur, "words": len(words), "overlays": len(sb["tracks"].get("overlay", [])),
           "caption_lines": lines, "lint": SB.lint(sb, dur), "taste_warnings": taste_warnings(sb, dur, ctx)}
    if reopened:
        res["gates_reopened"] = reopened
        res["hint_gates"] = (f"The storyboard changed after the user approved {', '.join(reopened)}: show the change "
                             "(and a new preview) and ask again before rendering.")
    return res


def _sync_gates(prj: Project, sb: dict) -> list[str]:
    """Reopen gates whose storyboard changed since approval (ADR 061); saves the storyboard when anything moved."""
    before = json.dumps(sb.get("gates"), sort_keys=True), json.dumps(sb.get(SB.HASH_KEY), sort_keys=True)
    reopened = SB.sync_gates(sb)
    if (json.dumps(sb.get("gates"), sort_keys=True), json.dumps(sb.get(SB.HASH_KEY), sort_keys=True)) != before:
        dump_json(prj.storyboard_path, sb)
    if reopened:
        prj.log("gates reopened", [f"storyboard changed after approval: {', '.join(reopened)}"])
    return reopened


def caption_lines(sb: dict, words: list[dict], dur: float, ctx: Ctx) -> list[str]:
    """The caption groups as they will be shown, so Claude (and the user at G1) can check every line is a whole idea."""
    cap = (sb.get("style") or {}).get("caption") or {}
    if not words or cap.get("block") in (None, "none"):
        return []
    try:
        blk = registry.resolve(cap["block"], "block", ctx.workspace)
    except NveError:
        return []
    p = compose_plan._props(blk, {k: v for k, v in cap.items() if k != "block"})
    gs = compose_plan.caption_groups(words, p["group_min"], p["group_max"], dur, set(), cap.get("phrases"))
    W = sb["output"]["width"]
    variant = blk.get("variant", "pill")
    side, pad = (70 if variant == "pill" else 86) * W / 1080, (28 * W / 1080 if variant == "pill" else 0)
    font = {"caption": "Montserrat", **((sb.get("style") or {}).get("font") or {})}["caption"]
    compose_plan.set_line_breaks(gs, font, int(W * p["size"]), (W - 2 * side - 2 * pad) * 0.97)
    return [" ".join(w["text"] + (" /" if w.get("br") else "") for w in g["words"]) for g in gs]


def taste_warnings(sb: dict, duration: float, ctx: Ctx) -> list[str]:
    if not ctx.workspace:
        return []
    try:
        chain = registry.resolve(sb["template"], "template", ctx.workspace).get("_chain")
    except NveError:
        chain = None
    return taste.check(sb, duration, ctx.workspace, chain)


# ───────────────────────── S5-S8 cut + compose ─────────────────────────
def denoised_audio(prj: Project, ctx: Ctx, src: dict, mode: str) -> tuple[str, str] | None:
    """(path, engine) of a source's sound with the background lowered ("reduce") or removed ("remove"), made once by
    the denoise socket and cached in analysis/denoise/ until the source, the mode or the engine chain changes.
    None when no denoise engine could do it: the clip keeps its original sound and a note says so (ADR 062)."""
    path = prj.p(src["path"])
    out = prj.p("analysis", "denoise", f"{src['id']}.{mode}.wav")
    meta = out.with_suffix(".json")
    st = path.stat()
    sig = {"mode": mode, "attn_db": denoise.ATTN_DB[mode], "src_size": st.st_size, "src_mtime": int(st.st_mtime),
           "chain": chain("denoise", ctx)}
    try:
        old = json.loads(meta.read_text())
    except (OSError, ValueError):
        old = {}
    if out.exists() and old.get("sig") == sig:
        return str(out), old["engine"]
    try:
        res = run_capability("denoise", {"src": str(path), "out": str(out), "work": str(prj.p("work")), "mode": mode}, ctx)
    except NveError as e:
        msg = f"denoise {src['id']}: no engine could clean the sound, kept the original ({str(e).splitlines()[0][:160]})"
        log(msg)
        ctx.notes.append(msg)
        return None
    dump_json(meta, {"sig": sig, "engine": res["engine"], "seconds": res.get("seconds")})
    log(f"denoise {src['id']} ({mode}) with {res['engine']}: {res.get('seconds', '?')}s")
    return str(out), res["engine"]


def _retry_on_denoised(prj: Project, ctx: Ctx, src: dict, tpath: Path, language: str | None, info: dict) -> None:
    """A transcript with no words (whisper often hears nothing, or only a made-up sentence, in a noisy clip): run the
    transcript once more on the denoised sound. On the eval clip IMG_3367 this turned 0 words into a usable transcript
    (docs/notes/denoise-eval.md); the original sound stays the first try because denoising does not help whisper
    every time. Done once per transcript: the retried file says `"audio": "denoised"`."""
    try:
        data = json.loads(tpath.read_text())
    except (OSError, ValueError):
        return
    if data.get("audio") == "denoised" or any(w.get("type", "word") == "word" for w in data.get("words", [])):
        return
    got = denoised_audio(prj, ctx, src, "reduce")
    if not got:
        return
    try:
        res = run_capability("transcribe", {"src": got[0], "out": str(tpath), "work": str(prj.p("work")),
                                            "language": language}, ctx)
    except NveError as e:
        log(f"transcript retry on the denoised sound of {src['id']} failed: {e}")
        return
    data = json.loads(tpath.read_text())
    data.update(audio="denoised", denoise_engine=got[1])
    tpath.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    info["transcript"] = f"analysis/transcripts/{src['id']}.json"
    info["transcript_engine"] = res["engine"]
    info["transcript_audio"] = "denoised"
    log(f"{src['id']}: no words on the original sound; {res.get('words', 0)} words on the denoised sound")


def _segments(prj: Project, sb: dict, xfades: list | None = None) -> list[dict]:
    o = sb["output"]
    infos = {s["id"]: s for s in json.loads(prj.p("analysis", "ingest.json").read_text())["sources"]}
    srcs = {s["id"]: s for s in sb["sources"]}
    segs = timeline.segments(sb["tracks"]["video"], o.get("speed", 1.0), o["fps"])
    from nve import transitions
    fps = o["fps"]
    for t in transitions.resolve(sb, segs)[0]:
        if t["family"] != "xfade":
            continue
        k = max(2, int(round(t["duration"] * fps / 2)) * 2)   # even frame count: half on each side of the cut
        segs[t["i"] - 1]["pad_out"] = segs[t["i"] - 1].get("pad_out", 0) + k // 2
        segs[t["i"]]["pad_in"] = segs[t["i"]].get("pad_in", 0) + k // 2
        if xfades is not None:
            xfades.append({"i": t["i"], "frames": k, "xfade": t["xfade"]})
    from nve import compose_plan, effects
    for s, fx in zip(segs, effects.resolve(sb, segs, fps, compose_plan.font_path)):
        s["fx"] = fx
    for s in segs:
        info = infos.get(s["src"], {})
        muted = s.get("mute") or s.get("hold") or srcs[s["src"]].get("audio") == "mute"
        s.update({"path": str(prj.p(srcs[s["src"]]["path"])), "kind": info.get("kind", srcs[s["src"]].get("kind", "video")),
                  "hdr": info.get("hdr", False), "has_audio": info.get("has_audio", False) and not muted})
    return segs


def cut(prj: Project, ctx: Ctx, proxy: bool = False) -> dict:
    sb = prj.load_storyboard()
    o, st = sb["output"], sb.get("style", {})
    W, H = (o["width"] // 2 // 2 * 2, o["height"] // 2 // 2 * 2) if proxy else (o["width"], o["height"])
    name = "proxy" if proxy else "cut"
    xfades: list = []
    job = {"segments": _segments(prj, sb, xfades), "xfades": xfades, "width": W, "height": H, "fps": o["fps"], "look": st.get("look", "none"),
           "skin": bool(st.get("skin")), "proxy": proxy, "work": str(prj.p("work", f"segs_{name}")),
           "out": str(prj.p("work", f"{name}.mp4"))}
    job["flip"] = bool(o.get("flip"))
    sw = timing.Stopwatch()
    with sw.step("denoise"):
        used = _denoise_segments(prj, ctx, sb, job["segments"])
    with sw.step("segments"):
        res = run_capability("cut", job, ctx)
    if used:
        res["denoise"] = used
    words = SB.words_out(prj.path, sb)
    dump_json(prj.p("work", "words.json"), words)
    res["duration"] = duration(Path(res["out"]))
    key = st.get("key") or {}
    if key.get("enabled"):
        person = prj.p("work", f"person_{name}.webm")
        kjob = {"src": res["out"], "out": str(person), "width": W, "height": H, "fps": o["fps"],
                "screen": key.get("screen"), "mode": key.get("mode") or "chroma"}
        with sw.step("key"):
            res["person"], res["key_engine"] = str(person), _key_cached(kjob, ctx)
    res["phases"] = sw.steps
    res["encode"] = encode.describe(encode.PROXY if proxy else encode.INTERMEDIATE)
    return res


def _denoise_segments(prj: Project, ctx: Ctx, sb: dict, segs: list[dict]) -> dict:
    """Point each segment of a source with `denoise` "reduce"/"remove" at that source's denoised sound
    (segment["audio_path"]); the cut reads the sound from there and the picture from the clip. Returns
    {source: {"mode", "engine"}} for the sources that got it."""
    srcs = {s["id"]: s for s in sb["sources"]}
    used: dict = {}
    for seg in segs:
        src = srcs.get(seg["src"]) or {}
        mode = src.get("denoise")
        if mode not in denoise.ATTN_DB or not seg.get("has_audio") or seg.get("kind") != "video":
            continue
        if seg["src"] not in used:
            got = denoised_audio(prj, ctx, src, mode)
            used[seg["src"]] = {"mode": mode, "engine": got[1], "path": got[0]} if got else None
        if used[seg["src"]]:
            seg["audio_path"] = used[seg["src"]]["path"]
    return {k: {"mode": v["mode"], "engine": v["engine"]} for k, v in used.items() if v}


def _key_cached(kjob: dict, ctx: Ctx) -> str:
    """Run the key, or reuse the last one when the cut picture and the key settings are unchanged: a storyboard
    edit that only touches the background, the person's size or the text must not wait minutes for the matte again."""
    import hashlib
    h = hashlib.sha256()
    with open(kjob["src"], "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    sig = {k: v for k, v in kjob.items() if k not in ("src", "out")}
    sig["src_sha256"] = h.hexdigest()
    sig["chain"] = chain("key", ctx)
    meta = Path(kjob["out"]).with_suffix(".json")
    try:
        old = json.loads(meta.read_text())
    except (OSError, ValueError):
        old = {}
    if Path(kjob["out"]).exists() and old.get("sig") == sig:
        log(f"key: reusing {Path(kjob['out']).name} (cut and key settings unchanged)")
        return old["engine"]
    kres = run_capability("key", kjob, ctx)
    dump_json(meta, {"sig": sig, "engine": kres["engine"]})
    return kres["engine"]


def _render_plan(prj: Project, ctx: Ctx, cut_path: Path, scale: float = 1.0, person: str | None = None) -> dict:
    sb = prj.load_storyboard()
    sbx = json.loads(json.dumps(sb))
    if scale != 1.0:
        sbx["output"] = {**sb["output"], "width": int(sb["output"]["width"] * scale) // 2 * 2,
                         "height": int(sb["output"]["height"] * scale) // 2 * 2}
    words = json.loads(prj.p("work", "words.json").read_text())
    return compose_plan.build(sbx, words, cut_path, duration(cut_path), prj.path, ctx.workspace, person)


def _engine_timing(c: dict, res: dict) -> tuple[dict, dict]:
    """The encoders and the per-phase seconds of the cut and compose engines, for the timing file."""
    enc = {"cut": c.get("encode"), "grade": c.get("graded_with"), "compose": res.get("encode")}
    return enc, {"cut": c.get("phases") or {}, "compose": res.get("phases") or {}}


def preview(prj: Project, ctx: Ctx, times: list[float] | None = None) -> dict:
    sw = timing.Stopwatch()
    sb = prj.load_storyboard()
    _sync_gates(prj, sb)
    if not (sb.get("gates") or {}).get("plan"):
        log("note: the plan gate is not approved yet; this preview is for discussion")
    with sw.step("cut"):
        c = cut(prj, ctx, proxy=True)
    with sw.step("plan"):
        plan = _render_plan(prj, ctx, Path(c["out"]), scale=0.5, person=c.get("person"))
    if not times:
        times = []
        for ov in sorted(sb["tracks"].get("overlay", []), key=lambda x: x["start"]):
            times.append(round(min(ov["end"] - 0.05, ov["start"] + 0.55), 2))
        caps = (plan.get("captions") or {}).get("groups", [])
        if caps:
            g = caps[len(caps) // 2]
            times.append(round((g["start"] + g["end"]) / 2, 2))
        if not times:
            times = [round(plan["duration"] * f, 2) for f in (0.1, 0.4, 0.7, 0.95)]
    times = sorted({t for t in times if 0 <= t < plan["duration"]})[:12]
    sd = prj.p("preview", "stills")
    if sd.exists():
        shutil.rmtree(sd)
    with sw.step("compose"):
        res = run_capability("compose", {"plan": plan, "work": str(prj.p("work", "preview")), "snapshot_at": times,
                                         "snapshot_dir": str(sd)}, ctx)
    stills, labels = [Path(p) for p in res["stills"]], list(times)
    if (sb.get("cover") or {}).get("text"):
        with sw.step("cover"):
            cj = make_cover(prj, ctx, plan, sb, prj.p("preview", "cover.jpg"), "work/preview_cover")
        if cj:
            stills, labels = [cj] + stills, ["cover"] + labels
    with sw.step("sheet"):
        sheet = make_sheet(stills, labels, prj.p("preview", "sheet.jpg"))
    sw.stop()
    enc, phases = _engine_timing(c, res)
    tm = timing.write(prj.p("preview", "timing.json"), "preview", sw, prj=prj, ctx=ctx, sb=sb, plan=plan,
                      engine=res["engine"], encode=enc, duration=plan["duration"], phases=phases, output="preview")
    log(tm["line"])
    prj.log("preview", [f"engine {res['engine']}, {len(times)} stills at {', '.join(f'{t:.1f}s' for t in times)}",
                        f"time: {tm['line']}"] + ctx.notes)
    return {"sheet": str(sheet), "stills": res["stills"], "times": times, "engine": res["engine"], "warnings": plan["warnings"],
            "taste_warnings": taste_warnings(sb, plan["duration"], ctx), "timing": tm}


def _label_font(size: int = 16):
    """A font with Vietnamese marks for contact-sheet labels (PIL's default font draws "ẢNH BÌA" as boxes)."""
    from PIL import ImageFont
    from nve import assetlib
    f = assetlib.font_file("Be Vietnam Pro", ("SemiBold", "Bold"))
    try:
        return ImageFont.truetype(str(f), size) if f else ImageFont.load_default()
    except OSError:
        return ImageFont.load_default()


def make_sheet(stills: list[Path], times: list[float], out: Path) -> Path:
    from PIL import Image, ImageDraw
    ims = [Image.open(p).convert("RGB") for p in stills]
    if not ims:
        raise NveError("No preview stills were produced.")
    tw = 360
    th = int(tw * ims[0].height / ims[0].width)
    cols = min(4, len(ims))
    rows = math.ceil(len(ims) / cols)
    sheet = Image.new("RGB", (cols * tw, rows * (th + 28)), (20, 20, 24))
    d = ImageDraw.Draw(sheet)
    font = _label_font()
    for k, (im, t) in enumerate(zip(ims, times)):
        x, y = (k % cols) * tw, (k // cols) * (th + 28)
        sheet.paste(im.resize((tw, th)), (x, y + 28))
        label = "ẢNH BÌA (cover)" if t == "cover" else f"{int(t // 60)}:{t % 60:05.2f}"
        d.text((x + 8, y + 4), f"{k + 1}. {label}", fill=(255, 220, 90), font=font)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=88)
    return out


def _cover_plan(plan: dict, cover: dict, ws: Path | None) -> dict:
    """Same picture as the video at cover.at, without captions/cards/sound, plus the cover title."""
    import copy
    from nve import assets
    p = copy.deepcopy(plan)
    t = float(cover.get("at", 0.5))
    p.update({"captions": None, "cards": [], "walls": [], "hooks": [], "frames": [], "transitions": [], "sfx": [], "bgm": None,
              "warnings": []})
    emoji = []
    for cp in ([cover["emoji"]] if isinstance(cover.get("emoji"), str) else cover.get("emoji", [])):
        try:
            emoji.append({"cp": cp, "path": str(assets.emoji(cp, ws))})
        except NveError as e:
            p["warnings"].append(str(e))
    p["stamps"] = [{"i": 900, "block": "core:stamp.slam", "start": max(0.0, t - 0.6), "end": t + 0.6,
                    "props": {"text": cover["text"], "alt": cover.get("alt", True), "scale": cover.get("scale", 1.25)},
                    "top": int(p["H"] * cover.get("top", 0.12)), "emoji": emoji}]
    p["duration"] = round(min(plan["duration"], t + 0.7), 3)
    return p


def make_cover(prj: Project, ctx: Ctx, plan: dict, sb: dict, out_jpg: Path, work: str) -> Path | None:
    cover = sb.get("cover") or {}
    if not cover.get("text"):
        return None
    t = float(cover.get("at", 0.5))
    if t >= plan["duration"]:
        raise NveError(f"cover.at ({t}s) is after the end of the video ({plan['duration']}s)")
    cp = _cover_plan(plan, cover, ctx.workspace)
    sd = prj.p(work, "cover_still")
    if sd.exists():
        shutil.rmtree(sd)
    res = run_capability("compose", {"plan": cp, "work": str(prj.p(work)), "snapshot_at": [t], "snapshot_dir": str(sd)}, ctx)
    from PIL import Image
    Image.open(res["stills"][0]).convert("RGB").save(out_jpg, quality=93)
    return out_jpg


def prepend_cover(cover_jpg: Path, video: Path, out: Path, W: int, H: int, fps: int, seconds: float) -> str:
    """Put the cover as a still at the start (silent), so it is the first thing seen and the feed thumbnail.
    The cover is encoded as a short clip with the body's codec parameters and joined by stream copy, so the
    body is not encoded a second time (ADR 051). Returns "copy", or "reencode" when that was not possible."""
    from nve import encode
    clip = out.with_name(out.stem + ".cover_clip.mp4")
    try:
        if encode.still_clip(cover_jpg, seconds, video, clip) and encode.concat_copy([clip, video], out):
            return "copy"
    finally:
        clip.unlink(missing_ok=True)
    fc = (f"[0:v]scale={W}:{H},fps={fps},{encode.TO_709},setsar=1[c];[2:v]fps={fps},{encode.TO_709},setsar=1[m];"
          f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo[ca];[2:a]aformat=sample_rates=48000:channel_layouts=stereo[ma];"
          f"[c][ca][m][ma]concat=n=2:v=1:a=1[v][a]")
    run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-t", f"{seconds:.3f}", "-i", str(cover_jpg),
         "-f", "lavfi", "-t", f"{seconds:.3f}", "-i", "anullsrc=r=48000:cl=stereo", "-i", str(video),
         "-filter_complex", fc, "-map", "[v]", "-map", "[a]", *encode.FINAL, *encode.AAC, "-movflags", "+faststart", str(out)])
    return "reencode"


WORK_KEEP = {"scripts"}   # Claude's one-off code for this project (cli: "projects/<p>/work/scripts/")


def _size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def clean(prj: Project, only_segments: bool = False) -> dict:
    """Delete scratch in work/ (cut segments, proxies, WAVs, the motion project, preview scratch).
    Never touches renders/, analysis/, source/, preview/, storyboard.json or work/scripts/. Everything
    removed is rebuilt by the next preview or render."""
    work = prj.p("work")
    if not work.exists():
        return {"removed": [], "freed_mb": 0.0}
    items = [x for x in work.iterdir() if x.name not in WORK_KEEP]
    if only_segments:
        items = [x for x in items if x.is_dir() and x.name.startswith("segs_")]
    freed, removed = 0, []
    for x in sorted(items):
        freed += _size(x)
        shutil.rmtree(x) if x.is_dir() and not x.is_symlink() else x.unlink()
        removed.append(x.name)
    return {"removed": removed, "freed_mb": round(freed / 1e6, 1)}


def render(prj: Project, ctx: Ctx, force: bool = False, phone: bool = False) -> dict:
    sw = timing.Stopwatch()
    sb = prj.load_storyboard()
    reopened = _sync_gates(prj, sb)
    if reopened and not force:
        raise NveError(f"The storyboard changed after the user approved it ({', '.join(reopened)} reopened). Show "
                       "the change, run `nve preview`, and approve again; or pass --force if the user said to render "
                       "right away.")
    gates = sb.get("gates") or {}
    if not force and not gates.get("plan"):
        raise NveError("The plan is not approved yet (gate G1). Approve with `nve approve plan`, or pass --force "
                       "if the user said to render right away.")
    if not force and not gates.get("preview"):
        raise NveError("The preview is not approved yet (gate G2). Run `nve preview`, then `nve approve preview`; "
                       "or pass --force if the user said to render right away.")
    with sw.step("cut"):
        c = cut(prj, ctx)
    with sw.step("plan"):
        plan = _render_plan(prj, ctx, Path(c["out"]), person=c.get("person"))
    name = prj.next_render_name()
    out = prj.p("renders", f"{name}.mp4")
    snap = prj.p("renders", f"{name}.storyboard.json")   # what this version was made from (`nve diff`)
    dump_json(snap, sb)
    cover = sb.get("cover") or {}
    body = prj.p("work", f"{name}_body.mp4") if cover.get("prepend") and cover.get("text") else out
    with sw.step("compose"):
        res = run_capability("compose", {"plan": plan, "work": str(prj.p("work")), "out": str(body)}, ctx)
    result = {"final": str(out), "storyboard": str(snap), "storyboard_hash": SB.content_hash(sb), "engine": res["engine"], "cut_engine": c["engine"], "key_engine": c.get("key_engine"),
              **({"denoise": c["denoise"]} if c.get("denoise") else {}),
              "warnings": plan["warnings"], "notes": list(ctx.notes)}
    enc, phases = _engine_timing(c, res)
    with sw.step("cover"):
        cj = make_cover(prj, ctx, plan, sb, prj.p("renders", f"{name}_cover.jpg"), "work/cover")
        if not cj:   # a cover from an earlier version is not needed any more (a copy of the cut, hundreds of MB)
            shutil.rmtree(prj.p("work", "cover"), ignore_errors=True)
        if cj:
            result["cover"] = str(cj)
            if body != out:
                o = sb["output"]
                result["cover_join"] = prepend_cover(cj, body, out, o["width"], o["height"], o["fps"], float(cover.get("seconds", 1.0)))
                result["cover_prepended_s"] = float(cover.get("seconds", 1.0))
                enc["cover_join"] = "copy" if result["cover_join"] == "copy" else encode.describe(encode.FINAL)
        if body != out and out.exists():
            body.unlink(missing_ok=True)
    with sw.step("brand"):
        holes = encode.audio_gaps(out)
        if holes:   # brand fills them; in nve's own render they are a bug worth seeing, not hiding
            result["warnings"].append("audio timestamps jumped at " + ", ".join(f"{a}s (+{g}s)" for a, g in holes[:3])
                                      + "; filled with silence, the sound after it may be late by that much")
        result["colour_fix"] = encode.brand(out)   # "ok" | "untagged" (labelled) | "convert" (re-encoded)
    enc["final"] = encode.describe(encode.FINAL) if result["colour_fix"] == "convert" else "copy"
    if phone:
        with sw.step("phone"):
            ph = prj.p("renders", f"{name}_phone.mp4")
            vphone = ["-c:v", "libx264", "-crf", "24", "-preset", "medium", "-pix_fmt", "yuv420p", *encode.BT709]
            run(["ffmpeg", "-v", "error", "-y", "-i", str(out), *vphone, "-c:a", "aac", "-b:a", "160k",
                 "-movflags", "+faststart", str(ph)])
            encode.brand(ph, "160k")
            result["phone"] = str(ph)
            enc["phone"] = encode.describe(vphone)
    from nve import licences
    with sw.step("qc"):
        plans = [plan] + ([_cover_plan(plan, cover, ctx.workspace)] if cj else [])
        used = licences.used(plans, sb, prj.path, ctx.workspace)
        credit_lines = licences.credits(used, plan.get("credits"))
        result["qc"] = qc(prj, out, sb, assets=used)
    if not result["qc"]["issues"]:   # the segments are only needed to redo this render: free the disk
        result["cleaned"] = clean(prj, only_segments=True)
    if credit_lines:
        cf = prj.p("renders", f"{name}.credits.txt")
        cf.write_text("\n".join(credit_lines) + "\n", encoding="utf-8")
        result["credits"] = credit_lines
        result["credits_note"] = "Paste these lines into the post description (license requirement)."
    if result["qc"]["warnings"]:
        result["licence_warnings"] = result["qc"]["warnings"]
    sw.stop()
    result["timing"] = timing.write(prj.p("renders", f"{name}.timing.json"), "render", sw, prj=prj, ctx=ctx, sb=sb,
                                    plan=plan, engine=res["engine"], encode=enc, duration=result["qc"]["duration"],
                                    phases=phases, output=out.name)
    log(result["timing"]["line"])
    prj.log(f"render {name}", [f"compose engine {res['engine']}, cut engine {c['engine']}",
                               f"cover: {'prepended ' if result.get('cover_prepended_s') else ''}{result.get('cover', 'none')}",
                               f"QC: {result['qc']['summary']}", f"time: {result['timing']['line']}"]
            + plan["warnings"] + ctx.notes)
    return result


# ───────────────────────── S9 QC ─────────────────────────
QC_BLACK_S = 1.0      # black picture this long is a defect (audit A-02)
QC_FREEZE_S = 2.0     # a video range standing still this long (photos, freezes and the cover excluded)
QC_SILENCE_S = 3.0    # no sound this long (the silent prepended cover excluded)
QC_DURATION_TOL = 0.25


def _spans(text: str, start: str, end: str, total: float) -> list[list[float]]:
    """[start, end] pairs from ffmpeg detect filters' log lines; a span still open at the end runs to `total`."""
    out, cur = [], None
    for m in re.finditer(rf"({start}|{end})\s*[:=]\s*(-?[\d.]+)", text):
        if re.fullmatch(start, m.group(1)):
            cur = float(m.group(2))
        elif cur is not None:
            out.append([round(cur, 2), round(float(m.group(2)), 2)])
            cur = None
    if cur is not None:
        out.append([round(cur, 2), round(total, 2)])
    return out


def _uncovered(span: list[float], covered: list[list[float]]) -> float:
    """Seconds of `span` outside every `covered` span."""
    a, b = span
    inside, end = 0.0, a
    for c0, c1 in sorted(covered):
        lo, hi = max(c0, end), min(c1, b)
        if hi > lo:
            inside += hi - lo
            end = hi
    return round(b - a - inside, 3)


def planned(sb: dict) -> dict:
    """What the storyboard says the render should be: length (with the prepended cover), fps, size, and the
    output spans that are meant to stand still (cover, photos, freeze frames)."""
    o = sb["output"]
    segs = timeline.segments(sb["tracks"]["video"], o.get("speed", 1.0), o["fps"]) if sb["tracks"]["video"] else []
    cover = sb.get("cover") or {}
    lead = float(cover.get("seconds", 1.0)) if cover.get("prepend") and cover.get("text") else 0.0
    kinds = {s["id"]: s.get("kind", "video") for s in sb["sources"]}
    still = ([[0.0, lead]] if lead else []) + [
        [lead + s["out_start"], lead + s["out_start"] + s["out_dur"]] for s in segs
        if s.get("hold") or kinds.get(s["src"]) == "image"]
    return {"duration": round(lead + sum(s["out_dur"] for s in segs), 3), "fps": o["fps"], "width": o["width"],
            "height": o["height"], "still": still, "silent": [[0.0, lead]] if lead else []}


def qc(prj: Project | None, video: Path, sb: dict | None = None, assets: list[dict] | None = None) -> dict:
    """Technical checks of a rendered file against its plan, plus the licence of every asset it uses
    (`assets`, from render; a re-run keeps the list of the last QC of this file). Without a project (`nve
    finish` on a file made elsewhere) there is no plan to compare with and the report goes next to the file."""
    from nve import licences
    old = prj.p("renders", f"{video.stem}.qc.json") if prj else video.with_name(f"{video.stem}.qc.json")
    if assets is None and old.exists():
        assets = json.loads(old.read_text()).get("assets")
    snap = video.with_name(f"{video.stem}.storyboard.json")
    if snap.exists():   # the storyboard this render was made from, not the one edited since (ADR 061)
        sb = json.loads(snap.read_text())
    info = media_info(video)
    total = info["duration"]
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video),
             "-vf", f"scale=270:-2,blackdetect=d={QC_BLACK_S}:pic_th=0.98,freezedetect=n=-60dB:d={QC_FREEZE_S}",
             "-af", f"ebur128=peak=true,silencedetect=n=-50dB:d={QC_SILENCE_S}", "-f", "null", "-"], check=False)
    log_ = r.stderr or ""
    tail = log_[-1500:]
    lufs = re.search(r"I:\s+(-?[\d.]+) LUFS", tail)
    peak = re.search(r"Peak:\s+(-?[\d.]+) dBFS", tail)
    res = {"duration": total, "width": info.get("width"), "height": info.get("height"), "fps": info.get("fps"),
           "codec": info.get("codec"), "has_audio": info["has_audio"], "size_mb": round(video.stat().st_size / 1e6, 1),
           "lufs": float(lufs.group(1)) if lufs else None, "true_peak": float(peak.group(1)) if peak else None,
           "black": _spans(log_, "black_start", "black_end", total),
           "frozen": _spans(log_, "lavfi.freezedetect.freeze_start", "lavfi.freezedetect.freeze_end", total),
           "silent": _spans(log_, "silence_start", "silence_end", total), "issues": [], "warnings": []}
    plan = planned(sb) if sb else None
    if plan:
        res["planned"] = {k: plan[k] for k in ("duration", "fps", "width", "height")}
        if sb:
            res["storyboard_hash"] = SB.content_hash(sb)
        if (res["width"], res["height"]) != (plan["width"], plan["height"]):
            res["issues"].append(f"size {res['width']}x{res['height']} != planned {plan['width']}x{plan['height']}")
        if abs(total - plan["duration"]) > QC_DURATION_TOL:
            res["issues"].append(f"length {total}s != planned {plan['duration']}s")
        if res["fps"] and abs(res["fps"] - plan["fps"]) > 0.05:
            res["issues"].append(f"{res['fps']} fps != planned {plan['fps']} fps")
    if res["codec"] not in ("h264", "hevc"):
        res["issues"].append(f"video codec {res['codec']} (phones and apps expect H.264)")
    for a, b in res["black"]:
        res["issues"].append(f"black picture {a}-{b}s")
    for a, b in res["frozen"]:
        if _uncovered([a, b], plan["still"] if plan else []) >= QC_FREEZE_S:
            res["issues"].append(f"picture frozen {a}-{b}s")
    for a, b in res["silent"]:
        if _uncovered([a, b], plan["silent"] if plan else []) >= QC_SILENCE_S:
            res["issues"].append(f"no sound {a}-{b}s")
    if not res["has_audio"]:
        res["issues"].append("no audio stream")
    from nve import encode
    for a, g in encode.audio_gaps(video)[:3]:
        res["issues"].append(f"audio timestamps jump {g}s at {a}s (sound runs early in QuickTime and on phones)")
    v = encode.probe(video).get("video") or {}
    res["colour"] = f"{v.get('pix_fmt')} {v.get('color_range')}/{v.get('color_space')}/{v.get('color_primaries')}"
    if encode.colour(v) != "ok":
        res["issues"].append(f"colour {res['colour']} is not BT.709 tv range")
    if res["lufs"] is not None and not -16.5 <= res["lufs"] <= -12.5:
        res["issues"].append(f"loudness {res['lufs']} LUFS (target -14)")
    if res["true_peak"] is not None and res["true_peak"] > -1.0:
        res["issues"].append(f"true peak {res['true_peak']} dBTP (limit -1)")
    if assets is not None:
        res["assets"] = assets
        res["warnings"] = licences.warnings(assets)
    res["summary"] = (f"{res['duration']}s {res['width']}x{res['height']} {res['fps']} fps {res['size_mb']} MB, "
                      f"{res['lufs']} LUFS, peak {res['true_peak']}") + (f", ISSUES: {'; '.join(res['issues'])}" if res["issues"] else ", OK") \
        + (f", {len(res['warnings'])} licence warning(s)" if res["warnings"] else "")
    dump_json(old, res)
    return res


def finish(src: Path, out: Path | None = None, prj: Project | None = None) -> dict:
    """The last step of `nve render` (`encode.brand`: BT.709 tv-range colour, holes in the audio timestamps
    filled, FFmpeg traces replaced by nve's) and its QC, for a video made outside `nve render`, e.g. by a
    channel script. Writes `out` (default `<name>_nve.mp4` next to it); the original is never touched."""
    from nve import encode
    src = Path(src).resolve()
    if not src.is_file():
        raise NveError(f"{src} is not a file")
    out = Path(out).resolve() if out else src.with_name(f"{src.stem}_nve.mp4")
    if out == src:
        raise NveError("nve finish writes a new file; give an output path other than the input")
    info = encode.probe(src)
    if not info.get("video"):
        raise NveError(f"{src.name} has no video stream")
    before = {"colour": encode.colour(info["video"]), "audio_gaps": encode.audio_gaps(src)}
    shutil.copy2(src, out)
    verdict = encode.brand(out)
    if encode.frames(out) != encode.frames(src):
        out.unlink(missing_ok=True)
        raise NveError(f"finishing {src.name} lost frames; the original is unchanged")
    return {"final": str(out), "source": str(src), "before": before, "colour_fix": verdict,
            "audio_gaps_filled": len(before["audio_gaps"]), "qc": qc(prj, out)}


def diff(prj: Project, a: str, b: str | None = None) -> dict:
    """What changed between two rendered versions, or between a version and the current storyboard."""
    na, sa = prj.storyboard_of(a)
    nb, sbb = prj.storyboard_of(b)
    changes = SB.diff(sa, sbb)
    return {"from": na, "to": nb, "from_hash": SB.content_hash(sa), "to_hash": SB.content_hash(sbb),
            "same": not changes, "changes": changes}


def approve(prj: Project, gate: str, reopen: bool = False) -> dict:
    sb = prj.load_storyboard()
    SB.set_gate(sb, gate, None if reopen else dt.datetime.now().isoformat(timespec="minutes"))
    dump_json(prj.storyboard_path, sb)
    refresh(prj, Ctx(env={}, workspace=None))
    prj.log(f"gate {gate} {'reopened' if reopen else 'approved'}", [])
    return sb["gates"]
