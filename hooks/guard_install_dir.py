#!/usr/bin/env python3
"""Claude Code PreToolUse hook: block writes into the nve install folder, and videos written into a
project's renders/ by anything but nve.

User customisations and code Claude writes for the user belong in <workspace>/custom/ or
projects/<p>/work/scripts/. A template, a channel "DNA" or a script is rules and material for the storyboard;
the video itself is always made by `nve render` (its last step fixes colour and audio timestamps, then QC).
Exit code 2 blocks the tool call and shows the message to Claude.
Set NVE_DEV=1 to allow edits (maintainers working on nve itself).
"""
import json
import os
import re
import shlex
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parents[1]).resolve()
MSG = (f"nve: do not write into the nve install folder ({ROOT}). Put user templates/blocks/scripts in "
       "<workspace>/custom/ (reusable code: custom/scripts/<name>/) or projects/<p>/work/scripts/ (one-off).")


RENDER_MSG = ("nve: only `nve render` writes videos into a project's renders/. A template or channel DNA is rules "
              "for the storyboard (custom/templates, custom/blocks); a script may make material the storyboard uses "
              "(overlay video/PNG, music, a prepared source clip in work/scripts output), but the finished video is "
              "always `nve render <p>`. If something the user wants cannot be expressed in the storyboard, say so "
              "and ask; never assemble the final with ffmpeg or a script.")
VIDEO = re.compile(r"\.(mp4|mov|m4v|webm|mkv)$", re.I)
RENDERS = re.compile(r"(^|[/\\])projects[/\\].+[/\\]renders[/\\]")
COPIERS = {"ffmpeg", "cp", "mv", "ln", "rsync", "ditto", "install"}
OUT_FLAGS = {"-o", "--out", "--output", ">", ">>"}


def writes_render_video(cmd: str, cwd: str = "") -> bool:
    """True when a shell command other than the nve CLI writes a video file into projects/<p>/renders/
    (relative paths are read against `cwd` and any `cd` earlier in the command)."""
    here = cwd
    for part in re.split(r"&&|\|\||;|\||\n", cmd):
        try:
            toks = shlex.split(part.replace(">>", " >> ").replace(">", " > ").replace(" >  > ", " >> "))
        except ValueError:
            toks = part.split()
        while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):   # VAR=x prefixes
            toks = toks[1:]
        if not toks:
            continue
        prog = Path(toks[0]).name
        if prog == "cd" and len(toks) > 1:
            here = os.path.join(here, os.path.expanduser(toks[1]))
            continue
        if prog == "nve" or (prog == "bash" and len(toks) > 1 and Path(toks[1]).name == "nve"):
            continue
        outs = [toks[i + 1] for i, t in enumerate(toks[:-1]) if t in OUT_FLAGS]
        outs += [t.split("=", 1)[1] for t in toks if t.startswith(("--out=", "--output="))]
        if prog in COPIERS or (prog.startswith("python") and "ffmpeg" in part):
            outs.append(toks[-1])
        if any(VIDEO.search(o) and RENDERS.search(os.path.join(here, os.path.expanduser(o))) for o in outs):
            return True
    return False


def inside(p: str) -> bool:
    try:
        Path(p).expanduser().resolve().relative_to(ROOT)
        return True
    except (ValueError, OSError):
        return False


def main() -> None:
    if os.environ.get("NVE_DEV") == "1":
        return
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    tool, ti = data.get("tool_name", ""), data.get("tool_input", {}) or {}
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        target = ti.get("file_path") or ti.get("notebook_path") or ""
        if target and inside(target):
            print(MSG, file=sys.stderr)
            sys.exit(2)
    elif tool == "Bash":
        cmd = ti.get("command", "")
        if writes_render_video(cmd, data.get("cwd") or os.getcwd()):
            print(RENDER_MSG, file=sys.stderr)
            sys.exit(2)
        root = str(ROOT)
        if root in cmd and re.search(r"(>|\btee\b|\bcp\b|\bmv\b|\brm\b|\bsed\s+-i|\btouch\b|\bmkdir\b|\bln\b)", cmd):
            # allow read-only use and running the CLI itself
            writes_into = re.search(r"(>{1,2}|\btee\b|\bcp\b.*|\bmv\b.*|\btouch\b|\bmkdir\b|\bln\b.*)\s*['\"]?" + re.escape(root), cmd)
            if writes_into or re.search(r"\b(rm|sed\s+-i)\b[^|;&]*" + re.escape(root), cmd):
                print(MSG, file=sys.stderr)
                sys.exit(2)


if __name__ == "__main__":
    main()
