---
name: nve
description: Edit videos end to end with nve-studio. The user drops in raw videos/photos (talking head, product footage, green screen, everyday clips) and wants a finished short video with cuts, filler removal, colour look, word-highlight captions, an opening hook title, highlight stamps, emoji, B-roll frames, transitions, SFX and music. Plans a storyboard, previews stills, renders, checks quality. Use for "/nve", "edit this video", "dựng video", "cắt video", "làm video quảng cáo", "làm như cũ". Also the skill for learning a video style from a channel, page or sample videos ("học phong cách kênh X", "quét video trên kênh", "làm video giống kênh X", "train/tạo skill làm video như kênh X"): use nve for these, never write a new skill.
---

# nve (shell skill)

The full instructions for this skill are **not here**. They live on GitHub in `nhathm/video-editor-studio-standard`,
file `skills/nve/SKILL.md`, at the release tag named by the repo's `channel` branch. This shell skill only loads
that file, so updating nve only needs a new release, never a reinstall of the skill.

First work out where you are running. Only case A (claude.ai) downloads and runs nve in the cloud.

## A. claude.ai (web or phone app, Free or paid plan): `/mnt/user-data` or `/home/claude` exists

1. **Get the release.** Run this block exactly as written, in one bash call. It reads `channel.json` (the current
   release and the one before it), shallow-clones the current tag, checks that the copy runs, and otherwise uses
   the previous release, or keeps the copy that ran last time. It never replaces a working copy with a broken one.

   ```bash
   # nve loader (ADR 045)
   URL="${NVE_URL:-https://github.com/nhathm/video-editor-studio-standard.git}"
   REPO="${NVE_REPO:-/tmp/video-editor-studio-standard}"
   nve_get() { rm -rf "$2"; GIT_TERMINAL_PROMPT=0 git clone -q --depth 1 --branch "$1" "$URL" "$2" 2>/dev/null ||
     { rm -rf "$2"; GIT_TERMINAL_PROMPT=0 git clone -q --depth 1 --branch "$1" "$URL" "$2"; }; }
   nve_ok() { v="$(bash "$1/skills/nve/bin/nve" --version 2>/dev/null)" && [ -n "$v" ] && { [ -z "$2" ] || [ "$v" = "${2#v}" ]; }; }
   have="$(cat "$REPO.tag" 2>/dev/null)"; NVE_STATUS=none
   TAGS="$(nve_get channel "$REPO.channel" && python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); print(c["current"], c.get("previous") or "")' "$REPO.channel/channel.json")"
   rm -rf "$REPO.channel"
   [ -z "$TAGS" ] && [ -z "$have" ] && TAGS=stable   # channel unreachable, nothing cached: the stable branch
   for t in $TAGS; do
     if [ "$t" = "$have" ] && nve_ok "$REPO" "$t"; then NVE_STATUS="ok $t"; break; fi
     if nve_get "$t" "$REPO.new" && nve_ok "$REPO.new" "$([ "$t" = stable ] || echo "$t")"; then
       rm -rf "$REPO"; mv "$REPO.new" "$REPO"; echo "$t" > "$REPO.tag"; NVE_STATUS="ok $t"; break
     fi
     rm -rf "$REPO.new"
   done
   [ "$NVE_STATUS" = none ] && [ -n "$have" ] && nve_ok "$REPO" "" && NVE_STATUS="kept $have"
   echo "NVE_STATUS=$NVE_STATUS"
   ```

   - `NVE_STATUS=ok …` or `kept …` → go on. (`kept` = GitHub unreachable or the new release failed its check:
     nve still works, with the last version.)
   - `NVE_STATUS=none` **and** the `add_repo` tool exists → call `add_repo` for `nhathm/video-editor-studio-standard` (read
     access), then run the block once more with `NVE_URL` set to the clone URL the tool gives. Still `none`, or no
     `add_repo` → tell the user in one line with the error, and stop.
2. Workspace: `export NVE_WORKSPACE=/tmp/nve-ws`, then run `nve init /tmp/nve-ws`.
3. Also read `$REPO/skills/nve/references/cloud.md`.

## B. Claude Code (CLI, Code tab in the desktop app, IDE) on Mac / Windows / Linux

This shell skill does **not run** here. On a computer nve is installed as a **Claude Code plugin** from git
and runs locally:
- If a `nve` skill already exists from the plugin (`nve:nve`) or from the workspace's `.claude/skills/nve` →
  use that skill and stop this shell skill.
- Otherwise → tell the user (briefly): open Claude Code in the folder that should hold the videos, type
  `/plugin marketplace add nhathm/video-editor-studio-standard` then `/plugin install nve@nve-studio`, open a new
  session in the same folder and type `/nve` (the first run sets itself up with `nve-setup`). Stop there.

## How to talk

The user is not technical. Reply briefly (1–3 sentences) about their video, in the user's language. Never
mention commits, branches, repos, paths, the shell skill, engine names or how nve works inside unless they
ask. Getting the repo happens silently.

## When running (case A)

- Always call the CLI as `bash $REPO/skills/nve/bin/nve <command>` (called `nve` below).
- Read all of `$REPO/skills/nve/SKILL.md` and follow it **exactly**. It replaces this shell skill; the user's
  request and files apply to it unchanged.
- Never write files into `$REPO` (extra code written for the user goes in the workspace `custom/`).
- Repo unavailable (see step 1) → tell the user in one line with the error, and stop. Never edit the video
  from memory.

This shell skill only needs updating when the `description` or the way the repo is fetched changes. It is
stored at `shells/nve/SKILL.md` in the repo; `core/tests/test_shell_loader.py` runs the loader block above.
