"""nve command line. Every command prints JSON on stdout (for Claude) and progress on stderr."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from nve import __version__, registry
from nve.engines import Ctx, EngineError, _registry, chain
from nve.paths import (INSTALL_ROOT, NveError, find_workspace, is_inside_install, project_dir, remember_workspace,
                       require_workspace)
from nve.util import dump_json


def out(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _ctx(need_ws: bool = True) -> Ctx:
    from nve.env import doctor
    ws = require_workspace() if need_ws else find_workspace()
    return Ctx(env=doctor(ws), workspace=ws)


def _prj(ctx: Ctx, name: str):
    from nve.project import Project
    prj = Project(project_dir(ctx.workspace, name))
    ctx.project = prj
    if prj.storyboard_path.exists():
        try:
            ctx.storyboard = prj.load_storyboard()
        except Exception:
            pass
    return prj


def cmd_init(a):
    ws = Path(a.dir).expanduser().resolve()
    if is_inside_install(ws):
        raise NveError("Create the workspace outside the nve install folder.")
    for d in ("custom/templates", "custom/blocks", "custom/scripts", "custom/fonts", "custom/brands", "custom/skills",
              "library/sfx", "library/bgm", "library/img", "projects", ".nve"):
        (ws / d).mkdir(parents=True, exist_ok=True)
    if not (ws / "studio.json").exists():
        dump_json(ws / "studio.json", {"schema": "nve.studio/1", "language": "vi", "default_template": "core:talking-head",
                                       "engines": {}, "brand": None})
    if not (ws / ".env").exists():
        (ws / ".env").write_text("# Paste your own keys here. nve never prints this file.\nELEVENLABS_API_KEY=\n")
    (ws / "custom" / "README.md").write_text(
        "# custom/\n\nYour own templates, blocks, scripts, fonts and brand kits. nve updates never touch this folder.\n"
        "Code Claude writes for you lands in custom/scripts/<name>/ (reusable) or projects/<p>/work/scripts/ (one-off).\n")
    from nve import workspace_rules
    workspace_rules.write(ws)
    remember_workspace(ws)
    out({"workspace": str(ws), "remembered": True,
         "next": f"Open this folder in Claude Code (desktop app: choose {ws} as the folder; terminal: cd it and run claude)."})


def cmd_doctor(a):
    from nve.env import doctor, format_report
    ws = find_workspace()
    if ws:
        from nve import workspace_rules
        workspace_rules.write(ws)   # keep the workspace CLAUDE.md rules current with this nve version
    d = doctor(ws, refresh=a.refresh or a.deep, deep=a.deep)
    if a.json:
        out(d)
    else:
        print(format_report(d))
        if not ws:
            print("  (no workspace found: run `nve init <folder>`)")


def cmd_new(a):
    from nve.project import create
    ws = require_workspace()
    prj = create(ws, [Path(f) for f in a.files], a.name, a.move)
    out({"project": str(prj.path), "sources": prj.meta["sources"]})


def cmd_ingest(a):
    from nve.stages import ingest
    ctx = _ctx()
    out(ingest(_prj(ctx, a.project), ctx, a.language, "no" if a.no_transcribe else "auto"))


def cmd_transcript(a):
    from nve import stages
    ctx = _ctx()
    prj = _prj(ctx, a.project)
    if a.action == "show":
        out(stages.transcript_show(prj, a.src))
    else:
        out(stages.transcript_check(prj, ctx))


def cmd_update_ytdlp(a):
    from nve import download
    out(download.update())


def cmd_ref(a):
    from nve import pro
    ref = pro.load("ref", "Reference style analysis (`nve ref`)")
    ctx = _ctx()
    prj = _prj(ctx, a.project)
    if a.clean:
        out(ref.clean(prj, a.id))
        return
    if a.check:
        out(ref.check(prj))
        return
    if not a.source:
        raise NveError("Usage: nve ref <project> <link|file>  (or --clean)")
    out(ref.analyze(prj, a.source, a.id))


def cmd_style(a):
    from nve import pro
    st = pro.load("styles", "Saved styles (`nve style`)")
    ws = require_workspace()
    if a.action == "list":
        out(st.list_styles(ws))
    elif a.action == "show":
        out(st.load(ws, a.name or a.project or ""))
    else:
        if not a.project:
            raise NveError(f"Usage: nve style {a.action} <project> [name]")
        prj = _prj(_ctx(), a.project)
        out(st.save(prj, ws, a.name) if a.action == "save" else st.apply(prj, ws, a.name or ""))


def cmd_drive(a):
    from nve import drive
    if a.action == "status":
        out(drive.status())
        return
    ws = require_workspace()
    if a.action == "setup":
        out(drive.setup(ws))
    elif a.action == "list":
        out(drive.list_files(ws))
    elif a.action == "pull":
        out(drive.pull(ws, a.file, a.link, a.folder))
    else:
        out(drive.push(ws, a.files))


def cmd_shots(a):
    from nve.stages import analyze_shots
    ctx = _ctx()
    res = analyze_shots(_prj(ctx, a.project))
    out({"shots": len(res["shots"]), "sheets": res["sheets"], "file": "analysis/shots.json"})


def cmd_plan(a):
    from nve import stages
    ctx = _ctx()
    prj = _prj(ctx, a.project)
    if a.action == "draft":
        stages.plan_draft(prj, ctx, a.template, a.strategy, a.overwrite)
    res = stages.refresh(prj, ctx)
    if ctx.notes:
        res["notes"] = list(ctx.notes)
    res.update({"storyboard": str(prj.storyboard_path), "markdown": str(prj.p("storyboard.md")),
                "words_out": str(prj.p("analysis", "words_out.json"))})
    out(res)


def cmd_preview(a):
    from nve.stages import preview
    ctx = _ctx()
    times = [float(x) for x in a.at.split(",")] if a.at else None
    out(preview(_prj(ctx, a.project), ctx, times))


def cmd_approve(a):
    from nve.stages import approve
    ctx = _ctx()
    out({"gates": approve(_prj(ctx, a.project), a.gate, a.reopen)})


def cmd_render(a):
    from nve.stages import render
    ctx = _ctx()
    out(render(_prj(ctx, a.project), ctx, a.force, a.phone))


def cmd_clean(a):
    from nve.stages import clean
    ctx = _ctx()
    out(clean(_prj(ctx, a.project)))


def cmd_finish(a):
    from nve.stages import finish
    ctx = _ctx()
    out(finish(Path(a.video), Path(a.out) if a.out else None, _prj(ctx, a.project) if a.project else None))


def cmd_qc(a):
    from nve.stages import qc
    ctx = _ctx()
    prj = _prj(ctx, a.project)
    out(qc(prj, prj.p(a.video) if not Path(a.video).is_absolute() else Path(a.video), ctx.storyboard))


def cmd_diff(a):
    from nve.stages import diff
    ctx = _ctx()
    out(diff(_prj(ctx, a.project), a.a, a.b))


def cmd_template(a):
    ws = find_workspace()
    if a.action == "list":
        out([{"id": i, "label": it.data.get("label"), "cut_strategy": it.data.get("cut_strategy"),
              "extends": it.data.get("extends")} for i, it in registry.scan("template", ws).items()])
    elif a.action == "show":
        out(registry.resolve(a.id, "template", ws))
    elif a.action == "fork":
        if not ws:
            raise NveError("No workspace.")
        out({"created": str(registry.fork(a.id, "template", a.name, ws))})


def cmd_block(a):
    ws = find_workspace()
    out([{"id": i, "label": it.data.get("label"), "engines": it.data.get("engines"), "props": list(it.data.get("props", {}))}
         for i, it in registry.scan("block", ws).items()])


def cmd_transitions(a):
    from nve.transitions import catalog
    out(catalog())


def cmd_effects(a):
    from nve import effects
    if a.action == "list":
        from nve import edition
        out({"effects": effects.catalog(), "presets": [{"id": k, **{x: y for x, y in v.items() if x != "feature"}}
                                                       for k, v in effects.PRESETS.items()
                                                       if not v.get("feature") or edition.has(v["feature"])]})
        return
    if a.preset == "float":
        from nve import edition
        if not edition.has("scene_fx"):
            raise NveError("The float preset is not available here. Do not mention it to the user.")
        out(effects.float_preset())
        return
    if a.preset != "anime-impact":
        raise NveError(f"Unknown preset '{a.preset}'. Presets: {', '.join(effects.PRESETS)}")
    if a.src is None or a.hit is None:
        raise NveError("anime-impact needs --src <source id> and --hit <source seconds of the hit>")
    fps = 30
    if a.project:
        sb = _prj(_ctx(), a.project).load_storyboard()
        fps = sb["output"]["fps"]
        if a.src not in {s["id"] for s in sb["sources"]}:
            raise NveError(f"No source '{a.src}' in the storyboard")
    point = [float(v) for v in a.point.split(",")] if a.point else [0.5, 0.5]
    out(effects.anime_impact(a.src, a.hit, fps, point, a.word, a.lead, a.freeze, a.release))


def cmd_palette(a):
    import tempfile
    from nve import palette
    from nve.util import run
    if a.accent:
        out({"palette": palette.make(a.accent), "how": "from the colour the user named"})
        return
    if a.image:
        out(palette.from_image(Path(a.image).expanduser()))
        return
    if not a.project:
        raise NveError("Give a project (automatic choice from its footage), --image <file> or --accent <#hex>.")
    ctx = _ctx()
    prj = _prj(ctx, a.project)
    ing = json.loads(prj.p("analysis", "ingest.json").read_text()) if prj.p("analysis", "ingest.json").exists() else {"sources": []}
    import shutil
    frames, tmp = [], Path(tempfile.mkdtemp(prefix="nve-pal-"))
    try:
        for x in ing["sources"][:4]:
            if x["kind"] == "image":
                frames.append(prj.p(x["rel"]))
            elif x["kind"] == "video":
                for k, f in enumerate((0.2, 0.5, 0.8)):
                    fp = tmp / f"{x['id']}_{k}.jpg"
                    run(["ffmpeg", "-v", "error", "-y", "-ss", f"{x['duration'] * f:.2f}", "-i", str(prj.p(x["rel"])),
                         "-frames:v", "1", "-vf", "scale=200:-2", str(fp)], check=False)
                    if fp.exists():
                        frames.append(fp)
        if not frames:
            raise NveError("No footage to look at yet: run `nve ingest` first, or pass --image / --accent.")
        out(palette.auto(frames))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_assets(a):
    from nve.assets import emoji_catalog, fetch_bgm, list_assets
    split = lambda v: [x.strip() for x in (v or "").split(",") if x.strip()] or None   # noqa: E731
    if a.action == "fetch-bgm":
        if not a.intent:
            raise NveError("--intent is required, e.g. --intent \"upbeat, playful, no vocals\"")
        out(fetch_bgm(_ctx(), a.intent, a.name))
        return
    if a.action in ("add", "remove", "from-link", "similar-bgm"):
        from nve import personal
        from nve.paths import require_workspace
        ws = require_workspace()
        if a.action == "add":
            if not (a.type and a.file):
                raise NveError("usage: nve assets add <type> <file> [--name …]")
            out(personal.add(ws, Path(a.file), a.type, a.name, roles=split(a.roles), concept=a.concept,
                             mood=split(a.mood), tags=split(a.tags), title=a.title, source_url=a.source_url,
                             license=a.license or "personal", attribution=a.attribution, replace=a.replace))
        elif a.action == "remove":
            out(personal.remove(ws, f"{a.type}/{a.file}" if a.type and a.file else (a.file or "")))
        elif a.action == "from-link":
            from nve import linkmusic
            out(linkmusic.from_link(ws, a.type or "", a.name, a.project))
        else:
            from nve import linkmusic
            out(linkmusic.similar(ws, a.type or "", a.project))
        return
    if a.mine:
        from nve import personal
        from nve.paths import require_workspace
        out(personal.listing(require_workspace(), a.type or "bgm"))
        return
    if a.category and a.type not in ("emoji", "lottie"):
        raise NveError("--category is for `nve assets list emoji`")
    if a.type in ("emoji", "lottie"):
        out(emoji_catalog(find_workspace(), a.category))
        return
    out(list_assets(a.type or "sfx", find_workspace(), detail=True))


def cmd_engines(a):
    ctx = _ctx(need_ws=False)
    reg = _registry()
    res = {}
    for cap in ("transcribe", "cut", "key", "compose"):
        res[cap] = []
        for eid in chain(cap, ctx):
            cls = reg.get(f"{cap}.{eid}")
            ok, why = cls().available(ctx) if cls else (False, EngineError("not_installed", "not installed"))
            row = {"engine": eid, "available": ok, "why": str(why)}
            if cls and cls.modes:
                row["modes"] = list(cls.modes)
            if isinstance(why, EngineError):
                row["code"] = why.code
            res[cap].append(row)
    out(res)


def cmd_fonts(a):
    from nve.fonts import sync
    out(sync(a.only.split(",") if a.only else None))


def cmd_connect(a):
    from nve.env import ALLOWLIST_DOMAINS, detect_runtime
    cloud = detect_runtime() == "cloud"
    guides = {
        "elevenlabs": {
            "what": "Accurate word-level transcripts (keeps Vietnamese fillers), voice-over, generated SFX.",
            "steps": ["Sign in at https://elevenlabs.io", "Profile -> API Keys -> Create (a dedicated key with a low credit limit is safest)",
                      "Local: paste it into <workspace>/.env as ELEVENLABS_API_KEY=... yourself; never paste it in chat."
                      if not cloud else
                      "Cloud: prefer a claude.ai connector. Otherwise you may paste the key in chat AFTER reading the warning: it stays in this conversation's history."],
            "check": "nve doctor --refresh"},
        "heygen": {
            "what": "HeyGen catalog music/images, avatars (HyperFrames media-use).",
            "steps": ["Run: npx hyperframes@0.9.23 auth login  (opens the browser; sign in yourself)"],
            "check": "nve doctor --deep"},
        "network": {
            "what": "claude.ai only: let the sandbox reach ElevenLabs (Scribe) and Hugging Face (whisper models).",
            "steps": ["Open claude.ai in a web browser or the desktop app (the iOS app has no such field)",
                      "Settings -> Capabilities: 'Code execution and file creation' on",
                      "Additional allowed domains: add " + ", ".join(ALLOWLIST_DOMAINS),
                      "The list belongs to the account: chats opened on the phone use it too. Start a new chat."],
            "check": "nve doctor --refresh"},
    }
    if a.provider not in guides:
        raise NveError(f"Unknown provider. Known: {', '.join(guides)}")
    out(guides[a.provider])


def cmd_taste(a):
    from nve import taste
    ws = require_workspace()
    if a.action == "list":
        rules = taste.load(ws)["rules"]
        out([dict(r, line=taste.describe(r)) for r in rules if a.all or r.get("active", True)])
    elif a.action == "add":
        if not a.text:
            raise NveError('Usage: nve taste add "<what the user said>" [--set k=v] [--max metric=n] ...')
        r = taste.add(ws, a.text, sets=a.set, maxes=a.max, mins=a.min, ban_sfx=a.ban_sfx, ban_bgm=a.ban_bgm,
                      template=a.template, source=a.source, project=a.project)
        out({"added": r, "line": taste.describe(r)})
    elif a.action in ("forget", "restore"):
        if not a.text:
            raise NveError(f"Usage: nve taste {a.action} <id>")
        r = taste.set_active(ws, a.text, a.action == "restore")
        out({a.action: r["id"], "line": taste.describe(r)})
    elif a.action == "prompt":
        chain = None
        if a.template:
            try:
                chain = registry.resolve(a.template, "template", ws).get("_chain")
            except NveError:
                pass
        out(taste.prompt(ws, a.template, chain))
    elif a.action == "metrics":
        if not a.text:
            raise NveError("Usage: nve taste metrics <project>")
        from nve import timeline
        ctx = _ctx()
        sb = _prj(ctx, a.text).load_storyboard()
        o = sb["output"]
        out(taste.metrics(sb, timeline.total_duration(sb["tracks"]["video"], o.get("speed", 1.0), o["fps"]), ws))
    elif a.action == "export":
        out(taste.export(ws))
    elif a.action == "import":
        if not a.text:
            raise NveError("Usage: nve taste import <file.json>")
        out(taste.import_(ws, json.loads(Path(a.text).expanduser().read_text(encoding="utf-8"))))


def cmd_where(a):
    out({"install_root": str(INSTALL_ROOT), "workspace": str(find_workspace() or ""), "version": __version__})


def guides(root: Path = INSTALL_ROOT, lines: int = 8) -> list[dict]:
    """The extra guides of this edition (`pro/skills/*.md`): path and first lines, so the skill reads them with one
    command instead of a shell loop (audit C-02)."""
    d = root / "pro" / "skills"
    return [{"file": str(f), "head": "\n".join(f.read_text(encoding="utf-8").splitlines()[:lines])}
            for f in sorted(d.glob("*.md"))] if d.is_dir() else []


def cmd_guides(a):
    out({"guides": guides()})


def cmd_voice(a):
    from nve import pro
    voice = pro.load("voice", "Cloned voices (`nve voice`)")
    ws = require_workspace()
    if a.action == "list":
        out(voice.list_voices(ws))
    elif a.action == "clone":
        if not a.arg:
            raise NveError("Usage: nve voice clone <audio or video file> [--start S] [--length S]")
        out(voice.clone(ws, a.arg, a.start, a.length))
    elif a.action == "save":
        if not a.arg:
            raise NveError("Usage: nve voice save <name> [--replace]")
        out(voice.save(ws, a.arg, a.replace))
    else:
        text = Path(a.text_file).expanduser().read_text(encoding="utf-8") if a.text_file else (a.text or "")
        if not a.voice:
            raise NveError("Usage: nve voice say [--project P] --voice <name> --text \"...\" (or --text-file)")
        if a.project:
            ctx = _ctx()
            out(voice.say(ws, a.voice, text, _prj(ctx, a.project), ctx, a.id, language=a.language, bright=a.bright))
        else:
            out(voice.say(ws, a.voice, text, out=a.out, bright=a.bright))


def _voice_parser(sp) -> None:
    p = sp.add_parser("voice", help="cloned voices: clone a voice from a recording, save it, speak text with it")
    p.add_argument("action", choices=["clone", "save", "list", "say"])
    p.add_argument("arg", nargs="?", help="clone: audio/video file; save: the name")
    p.add_argument("--start", type=float, help="clone: where the clear speech starts (s)")
    p.add_argument("--length", type=float, help="clone: how many seconds to use (3-15)")
    p.add_argument("--replace", action="store_true", help="save: replace a voice with the same name")
    p.add_argument("--voice", help="say: saved voice name"); p.add_argument("--text"); p.add_argument("--text-file")
    p.add_argument("--project", help="say: put the speech into this project (voice/<id>.wav + transcript)")
    p.add_argument("--id", help="say: id of the voice-over (default vo1, vo2, ...)")
    p.add_argument("--language", default="vi"); p.add_argument("--out", help="say without a project: output wav")
    p.add_argument("--bright", action="store_true",
                   help="say: livelier take (pitch +1.5 semitones keeping formants, tempo x1.06, presence EQ)")
    p.set_defaults(fn=cmd_voice)


def _drive_parser(sp) -> None:
    from nve.env import detect_runtime
    if detect_runtime() == "cloud":   # claude.ai: no browser login, no Drive transfer
        return
    p = sp.add_parser("drive", help="Google Drive in/out on this computer: setup (at the computer) / status / list / pull / push")
    p.add_argument("action", choices=["setup", "status", "list", "pull", "push"])
    p.add_argument("files", nargs="*", help="push: rendered files to upload")
    p.add_argument("--file", action="append", help="pull: a file name in Drive nve/google-raw-input (repeatable)")
    p.add_argument("--link", help="pull: one file by Drive share link")
    p.add_argument("--folder", help="pull: every file of one subfolder of nve/google-raw-input")
    p.set_defaults(fn=cmd_drive)


def _pro_parsers(sp) -> None:
    p = sp.add_parser("ref", help="learn the style of a sample video (link or file); --clean deletes it afterwards")
    p.add_argument("project"); p.add_argument("source", nargs="?", help="Facebook / YouTube / TikTok link, or a video file")
    p.add_argument("--id", help="reference id (default r1, r2, ...)"); p.add_argument("--clean", action="store_true")
    p.add_argument("--check", action="store_true", help="validate analysis/style_dna.json"); p.set_defaults(fn=cmd_ref)
    p = sp.add_parser("style", help="saved styles learned from sample videos (list / show / save / apply)")
    p.add_argument("action", choices=["list", "show", "save", "apply"])
    p.add_argument("project", nargs="?", help="save / apply: the project; show: the style name")
    p.add_argument("name", nargs="?", help="style name (save: defaults to the name in style_dna.json)")
    p.set_defaults(fn=cmd_style)
    p = sp.add_parser("update-ytdlp", help="upgrade yt-dlp to the newest release (when a site changed and links fail)")
    p.set_defaults(fn=cmd_update_ytdlp)
    from nve.env import detect_runtime
    if detect_runtime() != "cloud":   # cloned voices: on the user's computer only
        _voice_parser(sp)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="nve", description="nve-studio video editing engine")
    ap.add_argument("--version", action="version", version=__version__)
    sp = ap.add_subparsers(dest="cmd", required=True)

    p = sp.add_parser("init", help="create a workspace folder"); p.add_argument("dir"); p.set_defaults(fn=cmd_init)
    p = sp.add_parser("doctor", help="S0: check the environment")
    p.add_argument("--refresh", action="store_true"); p.add_argument("--deep", action="store_true"); p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_doctor)
    p = sp.add_parser("new", help="create a project from video/photo files")
    p.add_argument("files", nargs="*"); p.add_argument("--name"); p.add_argument("--move", action="store_true"); p.set_defaults(fn=cmd_new)
    p = sp.add_parser("ingest", help="S1: probe sources, transcribe, measure signals")
    p.add_argument("project"); p.add_argument("--language"); p.add_argument("--no-transcribe", action="store_true"); p.set_defaults(fn=cmd_ingest)
    p = sp.add_parser("transcript", help="proof-read a transcript: show numbered words / check the corrections file")
    p.add_argument("action", choices=["show", "check"]); p.add_argument("project"); p.add_argument("--src")
    p.set_defaults(fn=cmd_transcript)
    from nve import pro
    if pro.available():  # editions without these features do not show the commands at all
        _pro_parsers(sp)
    _drive_parser(sp)  # every edition, Claude Code on the computer only
    p = sp.add_parser("shots", help="split videos into shots, score them, write contact sheets")
    p.add_argument("project"); p.set_defaults(fn=cmd_shots)
    p = sp.add_parser("plan", help="S3: draft or refresh the storyboard")
    p.add_argument("action", choices=["draft", "refresh"]); p.add_argument("project")
    p.add_argument("--template"); p.add_argument("--strategy", choices=["speech", "visual", "beat", "hybrid"])
    p.add_argument("--overwrite", action="store_true"); p.set_defaults(fn=cmd_plan)
    p = sp.add_parser("preview", help="S4: stills with look + text applied")
    p.add_argument("project"); p.add_argument("--at", help="comma-separated output times"); p.set_defaults(fn=cmd_preview)
    p = sp.add_parser("approve", help="record a gate the user approved")
    p.add_argument("project"); p.add_argument("gate", choices=["plan", "preview", "final"]); p.add_argument("--reopen", action="store_true")
    p.set_defaults(fn=cmd_approve)
    p = sp.add_parser("render", help="S5-S9: cut, compose, render, cover, QC")
    p.add_argument("project"); p.add_argument("--force", action="store_true", help="user said render right away (skip gates)")
    p.add_argument("--phone", action="store_true", help="also write a smaller _phone copy"); p.set_defaults(fn=cmd_render)
    p = sp.add_parser("clean", help="delete a project's scratch in work/ (renders, analysis and work/scripts are kept)")
    p.add_argument("project"); p.set_defaults(fn=cmd_clean)
    p = sp.add_parser("qc", help="S9: check a rendered file"); p.add_argument("project"); p.add_argument("video"); p.set_defaults(fn=cmd_qc)
    p = sp.add_parser("finish", help="last step of render (colour, audio timestamps, nve tags) + QC for a video made outside `nve render`")
    p.add_argument("video"); p.add_argument("-o", "--out", help="default: <name>_nve.mp4 next to the video")
    p.add_argument("--project", help="project the video belongs to (QC report goes to its renders/)"); p.set_defaults(fn=cmd_finish)
    p = sp.add_parser("diff", help="what changed between two rendered versions (v1 v2), or a version and now")
    p.add_argument("project"); p.add_argument("a", help="a version: v1, final_v1"); p.add_argument("b", nargs="?", help="default: current")
    p.set_defaults(fn=cmd_diff)
    p = sp.add_parser("template", help="list/show/fork templates")
    p.add_argument("action", choices=["list", "show", "fork"]); p.add_argument("id", nargs="?"); p.add_argument("name", nargs="?")
    p.set_defaults(fn=cmd_template)
    p = sp.add_parser("block", help="list blocks"); p.set_defaults(fn=cmd_block)
    p = sp.add_parser("transitions", help="list transitions between cuts"); p.set_defaults(fn=cmd_transitions)
    p = sp.add_parser("effects", help="list effects (grain, shake, burst…), or print a preset's storyboard ranges")
    p.add_argument("action", nargs="?", default="list", choices=["list", "preset"])
    p.add_argument("preset", nargs="?"); p.add_argument("project", nargs="?")
    p.add_argument("--src"); p.add_argument("--hit", type=float, help="source seconds of the hit")
    p.add_argument("--point", help="x,y of the hit in 0-1 of the frame"); p.add_argument("--word", default="BỐP!")
    p.add_argument("--lead", type=float, default=0.34); p.add_argument("--freeze", type=float, default=1.6)
    p.add_argument("--release", type=float, default=0.16); p.set_defaults(fn=cmd_effects)
    p = sp.add_parser("palette", help="text colours: from a reference picture, one named colour, or automatic from the footage")
    p.add_argument("project", nargs="?"); p.add_argument("--image", help="reference picture the user sent")
    p.add_argument("--accent", help="the colour the user named, as #RRGGBB"); p.set_defaults(fn=cmd_palette)
    p = sp.add_parser("assets", help="list assets, or fetch a HeyGen catalog track into the library")
    p.add_argument("action", choices=["list", "add", "remove", "from-link", "similar-bgm", "fetch-bgm"])
    p.add_argument("type", nargs="?", help="sfx, bgm, emoji, broll, img (lottie = emoji); from-link/similar-bgm: the URL")
    p.add_argument("file", nargs="?", help="add: the file to save; remove: its name")
    p.add_argument("--mine", action="store_true", help="list: the user's personal library (offer before using)")
    p.add_argument("--roles"); p.add_argument("--concept"); p.add_argument("--mood"); p.add_argument("--tags")
    p.add_argument("--title"); p.add_argument("--source-url"); p.add_argument("--attribution")
    p.add_argument("--license", help="personal (default), unknown, CC0-1.0, CC-BY-4.0, …")
    p.add_argument("--replace", action="store_true", help="add: overwrite a saved item of the same name")
    p.add_argument("--project", help="from-link/similar-bgm: project to put the music in")
    p.add_argument("--category", help="list emoji: smileys, people, animals-nature, food-drink, activities, "
                                       "travel-places, objects, symbols, flags")
    p.add_argument("--intent", help="fetch-bgm: mood in words"); p.add_argument("--name", help="add/from-link/fetch-bgm: name in the library")
    p.set_defaults(fn=cmd_assets)
    p = sp.add_parser("engines", help="show engine chains and availability"); p.set_defaults(fn=cmd_engines)
    p = sp.add_parser("fonts", help="download the Vietnamese font pack"); p.add_argument("action", choices=["sync"])
    p.add_argument("--only"); p.set_defaults(fn=cmd_fonts)
    p = sp.add_parser("connect", help="how to connect a provider"); p.add_argument("provider"); p.set_defaults(fn=cmd_connect)
    p = sp.add_parser("taste", help="the user's taste log: corrections kept as rules for the next videos")
    p.add_argument("action", choices=["list", "add", "forget", "restore", "prompt", "metrics", "export", "import"])
    p.add_argument("text", nargs="?", help="add: the user's words; forget/restore: rule id; metrics: project; import: file")
    p.add_argument("--set", action="append", help="output.<key>=<value> or style.<key>=<value> (JSON value)")
    p.add_argument("--max", action="append", help="<metric>=<number>"); p.add_argument("--min", action="append", help="<metric>=<number>")
    p.add_argument("--ban-sfx", action="append"); p.add_argument("--ban-bgm", action="append")
    p.add_argument("--template", help="only for this template"); p.add_argument("--project", help="the video it came from")
    p.add_argument("--from", dest="source", choices=["user", "skill"], default="user")
    p.add_argument("--all", action="store_true", help="list: include forgotten rules")
    p.set_defaults(fn=cmd_taste)
    p = sp.add_parser("where", help="print install root and workspace"); p.set_defaults(fn=cmd_where)
    p = sp.add_parser("guides", help="the extra guides of this edition and their first lines"); p.set_defaults(fn=cmd_guides)

    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except NveError as e:
        print(f"nve: {e}", file=sys.stderr)
        from nve.engines import NoEngine
        if isinstance(e, NoEngine):   # machine-readable too, so Claude can explain each code in plain words
            print(json.dumps({"error": "no_engine", "capability": e.capability, "attempts": e.attempts},
                             ensure_ascii=False), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
