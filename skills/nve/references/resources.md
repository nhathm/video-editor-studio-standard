# The user's own resources (ADR 056)

The user's files and music from links go into the current project; the **personal library**
(`<workspace>/library/`, `nve assets … --mine`) keeps the ones they want to reuse. Two rules:

- **Never save without asking.** After the render is accepted, ask **once** with the choice UI (multi-select),
  one line per file the video used that is not saved yet, with the name and what nve would record, plus
  "Không lưu gì". Propose short lowercase names. Example:
  - `ting.mp3`: SFX · ding · emphasis
  - `canh-quan.mp4`: B-roll · 12 s
  - `nhac-shop.mp3`: nhạc · vui, sản phẩm
  Save only the ticked ones; a renamed item or a corrected role in the answer wins.
- **Never reuse without asking.** At S3, run `nve assets list <type> --mine` for the kinds the video needs (bgm,
  sfx, broll, img, emoji). When something fits, ask (multi-select) whether to use it, with "Không, dùng thư viện
  chung". Chosen items go into the storyboard as `"asset": "lib:<type>/<name>"`. SFX cues never pick saved sounds by
  themselves.

## Saving

```
nve assets add <type> <file> --name <name> [--roles emphasis --concept ding] [--mood "vui,sản phẩm"] [--tags …]
               [--title …] [--source-url …] [--license personal|unknown|CC0-1.0|CC-BY-4.0 … --attribution "…"]
```

`type`: sfx, bgm, broll, img, emoji (a Lottie JSON). nve measures length, loudness, hit time (sfx), bpm and energy
(bgm, levelled to −14 LUFS), size (broll, img). `--license personal` (default) = the user's own; `unknown` = from a
link or of unclear origin. `nve assets remove <type> <name>` deletes one. Roles and concepts: `nve assets list sfx`.

## Music from a link

When the user pastes a YouTube/Facebook/TikTok link and wants its music, ask first (one question):
1. **Lấy đúng nhạc của video này**: `nve assets from-link <url> --project <p>`. It takes the whole soundtrack
   (no separation from the voice), levels it and returns `asset` for `tracks.audio` (`kind: bgm`) and a `notice`:
   tell the user that sentence once (the music likely has an owner; the platform may mute or block the post), then
   go on. The credit line reaches `renders/<name>.credits.txt` by itself.
2. **Tìm bài tương tự trong thư viện (an toàn bản quyền)**: `nve assets similar-bgm <url> --project <p>` measures
   bpm, energy and mood words; offer 2–3 of the returned `tracks`.

A download can fail (private video, login, or the site blocks servers, common on claude.ai cloud): say so in one
sentence and ask for the file instead; `from-link` and `similar-bgm` also take a local audio/video file.
Music taken from a link counts as a user resource: ask after the render whether to keep it (`save_hint`).
