"""The nve section of the workspace's CLAUDE.md.

Claude Code reads CLAUDE.md of the folder a thread is opened in. The workspace is an nve folder, so every thread
there should go through the nve skill, also for requests that sound like something else ("train a skill that
makes videos like channel X"). nve owns only the part between the markers and rewrites it on `nve init` and
`nve doctor`; anything the user writes outside the markers is kept.
"""
from __future__ import annotations

from pathlib import Path

BEGIN, END = "<!-- nve:begin (managed by nve, edits here are replaced) -->", "<!-- nve:end -->"

RULES = f"""{BEGIN}
# nve workspace

This folder is an nve-studio workspace. Talk to the user in Vietnamese.

- Every video request in this folder goes through the `nve` skill (`/nve`): editing, cutting, captions, music,
  covers, and learning a style.
- Learning the style of a channel, page or sample videos ("học phong cách kênh X", "quét video trên kênh",
  "train/tạo skill làm video như kênh X") is the nve skill's sample-style step: take the style from 3–5 typical
  videos and keep it as a saved style when `nve style` exists. It is not a new skill.
- Never create or edit a skill here (no skill-creator, no SKILL.md). If the user wants a skill for something
  else, tell them in one line to open a new thread in another folder for it.
- Projects live in `projects/`, the user's own templates and scripts in `custom/`. Never modify the nve install
  folder.
{END}
"""

OLD_HEADER = {"# nve workspace",
              "This folder is an nve-studio workspace. To edit a video, use the `/nve` skill. Talk to me in Vietnamese.",
              "Projects live in `projects/`, my own templates/scripts in `custom/`. Never modify the nve install folder."}


def write(ws: Path) -> bool:
    """Put the current nve section into <ws>/CLAUDE.md. True when the file changed.

    A file without markers (written by hand or by an older setup) gets the section at the top and keeps its text
    below, minus the lines of the old short nve header (OLD_HEADER), which the section replaces."""
    p = ws / "CLAUDE.md"
    old = p.read_text(encoding="utf-8") if p.exists() else ""
    if BEGIN in old and END in old:
        head, rest = old.split(BEGIN, 1)
        new = head + RULES.rstrip("\n") + rest.split(END, 1)[1]
    else:
        body = "\n".join(ln for ln in old.splitlines() if ln.strip() not in OLD_HEADER).strip()
        new = RULES + ("\n" + body + "\n" if body else "")
    if new == old:
        return False
    p.write_text(new, encoding="utf-8")
    return True
