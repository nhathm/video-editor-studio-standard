---
name: nve
description: Edit videos end to end with nve-studio. The user drops in raw videos/photos (talking head, product footage, green screen, everyday clips) and wants a finished short video with cuts, filler removal, colour look, word-highlight captions, an opening hook title, highlight stamps, emoji, B-roll frames, transitions, SFX and music. Plans a storyboard, previews stills, renders, checks quality. Use for "/nve", "edit this video", "dựng video", "cắt video", "làm video quảng cáo", "làm như cũ". Also the skill for learning a video style from a channel, page or sample videos ("học phong cách kênh X", "quét video trên kênh", "làm video giống kênh X", "train/tạo skill làm video như kênh X"): use nve for these, never write a new skill.
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/bin/nve" *) Bash(${CLAUDE_SKILL_DIR}/bin/nve *) Bash(bash "${CLAUDE_SKILL_DIR}/bin/nve" *) Bash(bash "${CLAUDE_SKILL_DIR}/bin/nve-setup"*) Bash(bash ${CLAUDE_SKILL_DIR}/bin/nve-setup*)
---

# nve: storyboard-driven video editing

You are the editor. The `nve` CLI is your hands: it probes, cuts, grades, composes and renders, and
every command prints JSON. **You decide; nve executes exactly what `storyboard.json` says.**

- CLI: `"<this skill's base directory>/bin/nve" <command>` (call it `nve` below), the path in double quotes. Run it
  from the folder Claude Code is open in (the workspace), or set `NVE_WORKSPACE`. **One nve command per Bash call**:
  no `for` loops, `;` / `&&` chains, `cd`, `ls`, `cat` or `head` around it, so the user is not asked for permission
  again and again. Never search the disk for nve, its plugin folder or the workspace (no `find /`, no listing
  `~/.claude/plugins`): the CLI path above is fixed and `nve where` prints the install folder and the workspace.
- Talk to the user in their language (default Vietnamese). Keep ids in English (`speech`, `visual`,
  `core:stamp.slam`); show Vietnamese labels: speech = "theo lời nói", visual = "theo hình",
  beat = "theo nhịp nhạc", hybrid = "kết hợp".

## Hard rules

1. **Never write into the nve install folder** (this skill's folder, `core/`, `templates/`, `blocks/`,
   `packs/`, `pro/`, `vendor/`). Code you write for the user goes to `<workspace>/custom/scripts/<name>/`
   (reusable, with a `script.json` describing inputs/outputs) or `projects/<p>/work/scripts/` (one-off).
   New templates/blocks go to `custom/templates/`, `custom/blocks/` with a `user:` id, using `extends`.
2. **Gates.** G1: never cut before the user approves the plan (`nve approve <p> plan`). G2: never render the
   final before they approve the preview stills (`nve approve <p> preview`). Only when the user says
   "render luôn / không cần confirm" use `nve render <p> --force`. Record approvals with `nve approve`.
   An approval is bound to the storyboard as it was: any later edit reopens the gates (`gates_reopened` from
   `nve plan refresh`; `nve render` stops). Show the change, preview again and ask again. `nve diff <p> v1 v2`
   (or `v2` alone = against now) lists what changed between rendered versions when the user asks.
3. **The storyboard is the only source of truth.** Change the video by editing `storyboard.json`, then
   `nve plan refresh <p>`. Never hand-edit files under `work/`.
4. Overlay and audio times are on the **output timeline** (after cuts and speed). Read them from
   `analysis/words_out.json`, which `nve plan refresh` regenerates. Re-time overlays after any change to
   cuts or speed.
5. Never re-transcribe a source that has a transcript in `analysis/transcripts/`.
6. Keys: never ask for, print or store API keys in chat or files (local). On the **cloud** runtime only, if
   there is no connector and the user offers a key, first warn once (see `references/connections.md`).
7. Anything that costs credits (TTS, generated SFX/music, HeyGen) needs a yes first.
8. Never leave system emoji in the video: use Noto animated emoji via the stamp `emoji` prop.
9. **Clips without speech** (`ask_mute_audio` from ingest, and every clip you cut with the `visual` strategy):
   ask the user whether to keep the clip's own sound or drop it (`sources[].audio: "mute"`, or `"mute": true`
   on one range) and let the music carry the video. Say if a clip is noisy (`loudness_lufs` > −30).
   A talking clip with background noise gets `sources[].denoise: "reduce"` from plan draft (`hint_denoise`):
   tell the user in one line, do not ask; they may switch it to `"remove"` or `"off"`.
10. **Music**: offer 2–3 tracks from `nve assets list bgm` that fit the mood (or, if HeyGen is connected,
   `nve assets fetch-bgm --intent "<mood, no vocals>"`). Under speech: volume ≈ 0.1; music only: ≈ 0.8–1.0.
   A YouTube/Facebook link "lấy nhạc nền": ask first, take its music or find similar ones (`references/resources.md`).
11. **Cover**: always propose a cover (`storyboard.cover`: a strong frame time + a 2–6 word hook title,
   optional Noto emoji) and ask whether to also put it at the start of the video (`"prepend": true`, 1 s).
   The preview sheet shows it first.
12. **Taste**: every correction the user makes to an edit decision is recorded with `nve taste add` in their
   words (`references/taste.md`); read `nve taste prompt` before planning and resolve every `taste_warnings`.
13. **Credits**: when the render returns `credits`, give the user those lines and say they must be pasted into
   the post description (licence requirement of the music / sound / Noto emoji, cover included). A music or sound
   file you put in the project yourself gets `"license"` and `"credit"` on its `tracks.audio` entry (e.g.
   `"CC-BY-4.0"`, `"Song, Artist (site), CC BY 4.0"`). `licence_warnings` from the render: tell the user in one
   line which track has an unknown licence and that they must own the rights before posting it.
14. **Hook in the first 3 s**: look for the hook sentence in the first seconds of `analysis/words_out.json` (the
   promise, question, number or conflict the video opens with; with `speech` cuts, consider moving the strongest
   sentence first). When there is one, add `core:hook.title` from 0.0 to ≈ 2–2.8 s: 2–6 words that compress it
   (not a transcript of it), `|` for a second line, and wrap the 1–2 key words in `*stars*` for the marker
   highlight. No real hook sentence: no hook title. `nve plan refresh` returns `lint` lines when it is too long
   to read; fix them.
15. **Choices as buttons**: whenever the user picks from options (style questions, colours, transitions,
   music), use the host's choice UI when it has one (AskUserQuestion in Claude Code; the options / radio
   widget on claude.ai), default first; else a numbered list.
16. **Transitions** (`nve transitions`): add none unless the user asks for them. When every source is a photo
   (a slideshow), ask which transition (choices, with "you choose" first); no answer or "you choose" =
   `style.transition: "random"`. Talking-head jump cuts stay hard cuts; put a transition only where the scene or
   topic changes (`tracks.video[i].transition`). **Effects** (`nve effects`: grain, vignette, colour wash, light
   leak, zoom, shake, flash, focus lines, burst, sound word; freeze and smooth slow motion): only when the user asks
   or the video has one big moment (a hit, a goal, a reveal); for that moment `nve effects preset anime-impact`
   prints the ranges to put in. How: `references/storyboard.md` "Effects".
17. **The user's own resources** (clips, photos, sounds, music, stickers they send, music from a link): use them in
   this video; never save one or reuse a saved one without asking. After the render is accepted, ask once which
   to keep (one multi-select question); at S3, offer the saved items that fit (`nve assets list <type> --mine`)
   before using them. How: `references/resources.md`.
18. **Captions break at whole ideas, never mid-phrase**: before G1, read `analysis/words_out.json` and write
   `style.caption.phrases`: the spoken words in order, cut into complete ideas or short sentences (2–7 words;
   1–3 for `core:caption.pop-word`), never splitting a compound word ("tăng cân", "chia sẻ", "bán hàng") or
   ending on a word that leans on the next ("và", "của", "với"). A phrase that will take two lines (more than
   about 4 words) gets a `|` where the second line should start, also between whole ideas ("Bạn đang uống |
   trà sữa sai cách"). Then check `caption_lines` from `nve plan refresh` (also at the end of `storyboard.md`;
   " / " marks the line break) line by line and fix the phrases until every line reads as a whole. Rewrite them after any change to the cuts.
19. **No new skills here.** "Học phong cách kênh X", "quét video trên kênh", "train/tạo skill làm video như kênh X"
   is the S2 sample-style job: pick 3–5 recent, typical videos of that channel or page and take the style from
   them together (S2), then keep it as a saved style when `nve style` exists. Never create or edit a skill (no
   skill-creator, no SKILL.md) in an nve workspace thread. If the user really wants a skill for something else,
   tell them in one line to open a new thread in another folder for it, and do not start it here.
20. **Every video you hand over is made by `nve render`.** A template, a channel "DNA", a design kit or "làm như
   mẫu" is rules for the storyboard: a user template (`custom/templates/`, `extends` + `rules.md`), user blocks, a
   brand kit, taste. Scripts may only make **material** the storyboard uses (an overlay video or PNG, music, a
   prepared source clip that then goes through ingest); never a script or ffmpeg that assembles, re-encodes,
   joins a cover onto, or remixes the finished video, before or after `nve render` (a hook blocks writing videos
   into `renders/`). The cover goes in `storyboard.cover` (`prepend` for the first second); music and sounds in
   `tracks.audio`; speed and skin in `output.speed` and `style.skin`. When the user wants something the
   storyboard cannot express, say so in one line and ask (do it the nve way, or go without), and report it as a
   gap. Only a video made **outside** nve (an old video the user brings) goes through `nve finish <file>` before
   you give it back; it never stands in for `nve render`.

## Workflow

| Stage | Do | Command |
|---|---|---|
| S0 Doctor | Once per session (cloud: every thread). Tell the user only what is missing and what it costs them. On cloud, if a `network` host is BLOCKED, give the user the allowlist steps (`nve connect network`, `references/cloud.md`). | `nve doctor` |
| First run (local) | If `~/.nve/venv` is missing or `nve where` shows no workspace: run `bash "<this skill's base directory>/bin/nve-setup"` **from the folder Claude Code is open in**. It installs nve's Python packages and makes that folder the workspace (home folder → `~/nve-studio`). Before it, tell the user in one line: first-time setup takes 1–5 minutes, and to click **Allow** when asked. After it, tell them in one line what is still missing (e.g. ffmpeg + the command), nothing else. | `nve-setup` |
| Workspace | Found from the current folder, else the one remembered by the last `nve init`. To use another folder: `nve init <folder>`. | `nve where` |
| Extra guides | Once per session run `nve guides`: it lists this edition's extra guides with their first lines (an empty list: ignore this row). Follow the one that covers a request (including `/nve <word>` requests not described here); read the whole file only then. | `nve guides` |
| Google Drive | Claude Code on the computer only (not on claude.ai, where `nve drive` does not exist). For `/nve setup-gg-drive`, a video the user says is on Drive, a Drive link, or a result wanted on Drive: follow `references/drive.md`. | `nve drive status` |
| New project | One project per video. Copy the user's files in. | `nve new <files…> --name "<name>"` |
| S1 Ingest | Probe, transcribe (Scribe → whisper fallback), measure speech ratio, detect green screen. Read every `hint_*` / `next` field it returns; `hint_transcript` means a clip has no transcript: tell the user, never write one yourself. | `nve ingest <p> --language vi` |
| S1b Transcript review | **Required when `needs_review` is true** (whisper, i.e. no ElevenLabs key). Read the numbered words, write spelling fixes from context to the corrections file, check. Never change timings. Tell the user it is a lower-precision transcript. | `nve transcript show <p>` → write `analysis/transcripts/<src>.corrections.json` → `nve transcript check <p>` (see `references/transcript-review.md`) |
| S2 Sample style | When the user shows a sample video to take the **style** from (fonts, colours, text, motion, pace, music mood): apply that design language to their own footage and words; never copy the sample's content. Follow `<install>/pro/skills/reference-style.md` when it exists, else `references/analyze.md`; never mention a missing tool to the user. | see `references/analyze.md` |
| S3 Plan + style | Read the taste first (`nve taste prompt --template <id>`). Ask the style questions **once** (`references/style.md`), skipping what the taste answers; "mặc định" = template defaults + taste. Colours: `nve palette` (reference picture, a named colour, or automatic). Draft, then edit the storyboard yourself (cuts, hook title, stamps, cards, B-roll, keywords, music, CTA). Resolve every `lint` line. Show `storyboard.md` and wait for G1. | `nve plan draft <p> [--template …] [--strategy …]` then edit `storyboard.json`, `nve plan refresh <p>` |
| S4 Preview | Stills with the look + text applied, from a fast low-res pass. Look at the sheet yourself first, fix problems, then show it and wait for G2. | `nve preview <p>` → `preview/sheet.jpg` |
| S5–S8 Render | Cut + grade at full res, compose (HyperFrames → ffmpeg/ASS fallback), render ONE `final_vN.mp4` (+ `final_vN_cover.jpg` when `cover` is set; with `cover.prepend` the cover is also the first second of the video). Never overwrite earlier versions. `--phone` only if the user asks for a smaller copy. `timing.line` says how long it took (cut, compose, cover…): tell the user in one short line, in their language. | `nve render <p>` |
| S9 QC | Automatic after render (`renders/final_vN.qc.json`): size, length, fps and codec against the plan, black or frozen picture, long silence, loudness, colour, and every asset with its licence. Fix `issues` before presenting (or tell the user what is left). Look at 2–3 frames of the final yourself before presenting. A clean QC frees the cut segments; when the user is done with a video or disk is short, `nve clean <p>` frees the rest of `work/` (renders kept). Deliver only `renders/final_vN.mp4` (rule 20). | `nve qc <p> renders/<file>` |

Read the template's `rules.md` (`nve template show <id>` gives `_path`) before planning. Details:
- `references/storyboard.md`: the storyboard format, blocks and their props, worked example.
- `references/analyze.md`: taking the style of a sample video by hand (or the extra guide it points to).
- `references/cut-strategies.md`: speech / visual / beat / hybrid and how to choose.
- `references/style.md`: the style questions and the house style.
- `references/taste.md`: the taste log: recording corrections, rules, metrics, cloud export/import.
- `references/resources.md`: the user's own files and music from links: when to ask, saving, reusing.
- `references/greenscreen.md`: when ingest reports a green screen: mirror (flip), key, background, person size.
- `references/connections.md`: ElevenLabs, HeyGen, levels L0/L1/L2, keys on cloud.
- `references/extending.md`: user templates/blocks/scripts, `extends`, never overriding core.
- `references/cloud.md`: running on claude.ai (one thread per video, limits, zip export).

## Reporting

The user is not technical. Write short, plain sentences about their video, in their language: the final
delivery too, however long the run was. Never mention commits,
branches, repos, file paths, engine names, JSON fields or how nve works inside, unless they ask.
**Anything the user must click or type** (a permission prompt before a command, a password, a Save button): say it in one line *before* the step, with the button name in **bold** (e.g. "Khi Claude hỏi quyền chạy lệnh, bấm **Allow**"), and say how long a slow step takes (first setup, ffmpeg install: a few minutes) so they do not close the window. After each stage, say in 1–3 lines what happened and what you need from the user. When an engine fell
back (the JSON `notes` say so), tell the user in one line what changed for them (e.g. "no animated
emoji in this render because Chrome is unavailable"). When a command fails with "No engine could do …", the
"For the user" part (and the `attempts` JSON on stderr) gives each engine's error code: say in one plain line
what it means for them and what they can do (send the file again, connect, allow a site); never paste the error. Deliver: the final video, the cover image, length,
loudness, and anything left undone. Append nothing to `project.md` yourself: nve logs every stage.
