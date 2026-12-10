# Changelog

Versions go up by 0.1 per release (0.3 → 0.4 → 0.5…) unless a number is chosen. (0.2 was skipped.) `stable` always points at the latest release tag.

## 1.0.16 — 2026-12-06
- Render time, step by step. `nve render` and `nve preview` say how long they took, e.g. `Rendered in 6m08s (cut
  41s, compose 5m12s, cover 6s, qc 4s)`, and note it in `project.md`. Each render keeps the details in
  `renders/final_vN.timing.json` (a preview in `preview/timing.json`): seconds per step and per engine phase, the
  encoder each step used, nve/HyperFrames/Node/ffmpeg versions, the computer, and the sha256 of every input file
  and of the storyboard, so the same video rendered again on a later version can be compared fairly. Every edition.
- `nve ingest` records each source's sha256 (`analysis/ingest.json`); it is computed once and reused.

## 1.0.15 — 2026-12-06
- ASS engine: overlays (frames, cards, stamps) can no longer slip one frame behind the picture from a cut join on
  (a repeated frame, then the picture 33 ms late; seen on ffmpeg 9.0.2 with a still image as the first range).
- No more jumps in the sound's timestamps after levelling (ffmpeg 9.0.x left a 43 ms jump near the end of a
  3-minute render on the ASS engine). If one still reaches the last step, the render says so.
- Phone clips with a variable frame rate get a 30 fps video (a 20 fps average used to pick 24).
- An overlay with `"sfx": false` plays no sound, its block's default whoosh included; `media.frame` with
  `"radius": 0` has square corners.
- The ASS engine links the cut instead of copying it, and a render without a cover removes the previous cover's
  work files (together about 1.1 GB on a 3-minute video).
- Word times line up with the picture on clips whose sound starts a little after the picture (0.027 s on an
  iPhone .MOV, more on some phones): the transcript used to come out that much early, so cuts and captions did.
- Smooth slow motion on phone footage with a variable frame rate: the picture ran ahead of the sound by about
  90 ms on average (up to 200 ms); it now follows the source clock like other cuts.
- The plan check flags cut ranges shorter than 0.3 s: slivers left when a range is split (a stutter such as
  "không… không biết", or a flash of picture).

## 1.0.14 — 2026-12-06
- Every video handed over is made by `nve render`. A channel template or "DNA" is rules for the storyboard (user
  template, blocks, brand kit); scripts only make material it uses. Claude no longer assembles the final with
  its own script or ffmpeg (a hook blocks writing videos into a project's `renders/` other than through nve), so
  every delivery gets the last step: BT.709 colour, audio timestamps checked, QC.
- `nve finish <video>`: that last step and QC for a video made outside nve (e.g. an old one the user brings).
  Writes `<name>_nve.mp4` next to it; the original is left alone.
- Lip sync on phone footage with a variable frame rate: each cut used to start its picture on the first frame
  after the cut point, so on such clips the picture ran ahead of the sound by about 30 ms on average and up to
  150 ms. The picture now follows the source clock; measured on 67 cuts it is within half a frame of the sound.
- Sound no longer plays early in QuickTime and on phones when a render has a hole in its audio timestamps (VLC
  played it in sync). The last step of every render fills such a hole with silence, and QC reports it.
- `nve assets list sfx`: every entry has the same fields (`concept`, `duration`, `intensity` are `null` when
  unknown).
- The motion project links the cut instead of copying it: a few minutes of video no longer keeps a second
  copy of hundreds of MB in `work/`.
- Where ElevenLabs cannot be reached (claude.ai without the allowlist, e.g. the Free plan), nve no longer tells
  Claude to offer an ElevenLabs key or a new domain; it offers captions from pasted words instead.
- Approvals now follow the storyboard: if the plan or the preview is edited after you approved it, nve reopens the
  approval and will not render until you have seen the change and said yes again.
- Every render keeps the storyboard it was made from (`final_vN.storyboard.json`), and `nve diff <project> v1 v2`
  shows what changed between two versions.
- Wider quality check after each render: black picture, frozen picture, long silence, and length, frame rate,
  size and codec against the plan, on top of loudness and colour.
- Credits are complete: emoji on the cover and music or sounds placed in the project now get their credit line.
  The quality report lists every music, sound and emoji used with its licence, and warns when a licence is unknown.
- Fewer permission prompts on the computer: nve's own commands run without asking, and Claude no longer searches
  the whole disk or runs shell loops to find nve and its guides (`nve guides`).
- Windows: the install-folder guard finds Python as `python3`, `python` or `py`.
- Videos keep the frame rate of your footage (24, 25 or 30 fps) instead of always 30.
- `nve doctor --deep` checks Google Drive on the computer again.
- The preview sheet writes "ẢNH BÌA" correctly instead of boxes; effect and transition names keep their usual
  English terms (Crossfade, Wipe, Focus lines, Burst).
- Clearer voice on noisy clips, in every edition. nve measures the background noise of each clip when it reads
  your footage; on a noisy talking clip it turns on "clear voice, quiet background" by itself (the background
  about 18 dB quieter, with a little air kept) and the plan says so. You can switch a clip to "remove background"
  (useful under music) or "keep original" in the storyboard; nve never asks before each video. It uses the
  DPDFNet speech model (Apache-2.0, 15 MB, downloaded once; from the GitHub mirror on claude.ai Free), with a
  lighter fallback when that cannot run; the first render of a clip takes roughly its length on claude.ai.
- When the speech engine hears no words in a noisy clip, nve tries once more on the cleaned-up sound before
  falling back to cuts on pauses.

## 1.0.13 — 2026-12-05
- Better Vietnamese transcripts without an ElevenLabs key. faster-whisper now uses whisper large-v3-turbo
  (about 4 % of words wrong on a noisy phone clip, against 45-49 % for whisper-small) when the machine or
  sandbox has at least 3 GB of memory. Where Hugging Face is blocked (claude.ai Free) it comes from the GitHub
  mirror `nhathm/nve-resources` (814 MB, downloaded once per chat); whisper-small stays the fallback.
- Fewer made-up captions: voice detection skips stretches with no one talking, audio is levelled before
  transcription, and the sentences whisper invents on noise ("Hãy subscribe cho kênh … để không bỏ lỡ những
  video hấp dẫn") are dropped.
- A clip whose transcript comes back empty is no longer treated as "no speech": it is cut on pauses, kept in
  the draft, and ingest says why there are no captions (`hint_transcript`) instead of asking to mute it.
- Transcript engines: Scribe (key) → faster-whisper → whisper (Node).
## 1.0.12 — 2026-12-05
- Requests to learn a channel's style ("học phong cách kênh X", "train/tạo skill làm video như kênh X") now go
  to nve (sample style, saved style) instead of creating a new skill. The workspace CLAUDE.md gets an nve
  section, written by `nve init` and kept current by `nve doctor` (your own text outside it is kept): every
  video request goes through `/nve`, and no skill is created in the workspace; for another skill, open a new
  thread in another folder.
## 1.0.11 — 2026-12-04
- Photos keep their colours: every video nve writes is now BT.709, limited (tv) range. A JPEG used to carry its
  full range and BT.601 matrix into the render, which some platforms and players show washed out or too
  contrasty, with reds shifted, and a video mixing photos and clips could be wrong in one part.
- Colour QC on every render: a final video that is not BT.709 tv range, however it was made, is fixed before it
  is handed over (labels written without re-encoding; full range or another matrix converted). `qc` reports the
  colour and flags it.
- Finished renders (and the `_phone` copy) now say they were made with nve: the FFmpeg/x264 traces (Lavf/Lavc
  encoder tags, the x264 banner in the stream, engine tags such as `hyperframes_*`) are removed and the file
  carries `comment = Made with nve <version>` and nve track names. Video is not re-encoded.
- Editions are now Pro, Premium and Standard (ADR 059). Free and Newbie are gone. Premium has its own tier
  `premium` with every Pro feature; an install without `EDITION.json` counts as Standard.
- claude.ai install prompt no longer asks Claude to work silently or reply with fixed wording, which kept it
  from running in the Claude iOS app; it now asks plainly for the save-skill card and a short reply.

## 1.0.10 — 2026-12-03
- Windows install: Claude checks the computer and gives each missing program as one command with a Run button
  (no typing in PowerShell, no Y/N question from winget).

## 1.0.9 — 2026-12-03
- Install guides list what each computer needs (Git, Python, ffmpeg; Node.js recommended for animated emoji)
  and say that claude.ai needs no extra allowed domains: libraries and the caption model come from GitHub.
  Setup on Windows no longer stops at the Microsoft Store `python3` placeholder.
- Install guides and nve say in advance, in bold, every button you must press (permission prompts, the Windows
  installer questions, the Save skill card) and how long the slow steps take.
- Fix: on some Linux computers (and claude.ai) the last frames of a cut could be dropped.
- Caption fixes can cover several words: `"text_fixes": {"câu lạc bộ": "CLB"}` turns the three spoken words into
  one caption word, for the clips' own speech and for voice-overs alike.
- Effects (ADR 057), in every edition: film grain, vignette, a colour wash in a blend mode, light leak, slow zoom,
  shake, flash, RGB split, focus lines, star burst and a comic sound word ("BỐP!"), for the whole video or one
  moment. A clip can freeze on a frame (`hold`) and slow down smoothly (`smooth`, motion-interpolated).
  `nve effects` lists them; `nve effects preset anime-impact` turns one hit into an anime moment (slow-motion ramp,
  freeze, shake, burst, sound word, sounds) on any clip.
- Your own files can be kept for later (ADR 056): after a video, nve asks which of the clips, photos, sounds and
  music you sent to save in your library; next time it offers the saved ones that fit, and only uses them if you
  say so. `nve assets add`, `nve assets list <type> --mine`.
- Music from a YouTube/Facebook/TikTok link, in every edition: take the video's own music as background, or find
  similar tracks in the free library (safe for copyright). nve says once that such music usually has an owner.
- Sound effects are chosen by what they do, not by file name (ADR 055): blocks and transitions ask for "a pop",
  "a whoosh", "a boom", and nve picks one from the libraries, a different one each time the same kind repeats in a
  video, always the same for the same project. The hit of each sound lands on the moment (the zoom-punch boom used
  to stop before its drop). Banning a sound now swaps in another of its kind; `--ban-sfx pop` bans every pop.
- `nve assets list emoji` lists the animated emoji ready to use, with name, category and tags
  (`--category food-drink`, …), so the assistant can pick emoji by meaning instead of guessing codepoints.
- Music: the bundled tracks now carry bpm, energy and length like the library ones; two library tracks that were
  too quiet or too loud ("Scissors", "Second Coming - no percussion") are re-levelled to the same loudness as the rest.

## 1.0.8 — 2026-12-01
- Asset libraries (ADR 054): sound effects, music, fonts and emoji are now described by catalogs (`nve.assets/1`)
  with source and licence for every file. nve can read extra libraries from GitHub, fetched only when first used,
  and writes the credit lines from them. The bundled fonts, music and emoji work as before, also offline.
- First free sound-effect library: 105 CC0 sounds (whooshes, pops, typing, camera, risers, dings, impacts, UI
  clicks, short jingles), fetched once (about 2 MB) when a video first uses one. The old sound names keep working.
- A second batch of 86 CC0 sound effects (sparkle, chime, ping, ka-ching, coins, wrong buzzer, sad trombone, boing,
  laughter, applause, drum roll, heartbeat, page turn) and quiet ambience beds (café chatter, street, rain, nature,
  room tone). 57 music tracks (Kevin MacLeod CC BY, Freesound CC0) in seven moods, and 95 more animated emoji.
  A music track is downloaded only when a video uses it.
- The Pixabay sound effects (fetched from an npm package) are gone: every old sound name now plays a CC0 sound.

## 1.0.7 — 2026-11-29 (fix)
- macOS: Homebrew's `ffmpeg` has no subtitles support (libass) since version 9, so the ffmpeg render engine, the
  fallback when Node is missing, stopped working after `brew upgrade`. Setup now installs Homebrew's `ffmpeg-full`
  when needed, and nve uses it automatically (it is not on PATH by itself). `nve doctor` says how to fix a missing
  libass (ADR 053).

## 1.0.6 — 2026-11-29 (refactor, no new features)
- The edition is read in one place (`nve.edition`, ADR 046). Every install carries `EDITION.json` (the Pro repo
  too); a missing or unreadable file means Free, so a copy without it never shows Pro content. The cloud zips
  and the public exports take their file lists from `editions/*.json` only.
- claude.ai: the shell skill now loads the current **release tag** (named by the `channel` branch) instead of the
  latest commit on `stable`. It checks that the new copy runs before using it, otherwise it uses the previous release or
  the copy that ran last time. Reinstall the shell skill once to get this (ADR 045).
- Claude Code: the plugin installs the current release tag.
- Sound effects are no longer stored in the repos: nve downloads them (about 8 MB, once per computer or chat)
  from the npm package that publishes them, checks every file, and uses them as before. Without network, renders
  simply have no sound effects (ADR 047).
- Pro: 7 sound effects of unknown licence and one music track that may not be redistributed are removed.
- Tests: two golden end-to-end renders (a talking head with speech cuts, captions and a cover; a photo slideshow
  with a crossfade, a cut effect, a hook title, a stamp and music) compared on duration, loudness and frames; the
  engine fallback chain; `pytest` runs from the repo root. Skill evals (3 workflow cases, 10 trigger queries) live
  in `evals/`.
- Engine failures now carry a code (`no_network`, `no_key`, `missing_tool`, `bad_input`, `failed`, `crashed`…) and
  a plain hint, so Claude can say what went wrong without showing an error trace. When an engine crashes on a bug
  and nve falls back to another one, it is counted and `nve doctor` shows it. The jobs and results of the four
  engine sockets have written contracts, checked in every test run (ADR 048).
- Better picture: the cut is now kept near-lossless, so the video is compressed once, in the final render. The
  cover at the start is added without compressing the video again. A render frees its cut segments once QC passes,
  and `nve clean <project>` frees the rest of the scratch files (renders are kept) (ADR 051).
- Google Drive: when Google stops accepting the sign-in that the transfer tool (rclone) uses, nve now says so in one
  plain sentence and suggests working with local files, instead of asking to sign in again. `nve doctor --deep`
  shows the Drive state (ADR 052).
- The skill description is the same in the shell and the full skill (green screen was missing in the full one).
- Setup installs exact, hash-checked versions of nve's Python packages (the ones the tests run on), and so does
  the first use of faster-whisper. A computer those versions do not support (macOS 12, an Intel Mac on macOS 13)
  gets the newest compatible ones, as before. yt-dlp (reference style) is pinned too; `nve update-ytdlp` upgrades it
  when a site changed.
- Releases: GitHub Actions runs the tests on every push, and `build/release.py` only tags a commit whose tests are
  green. A bad release can be rolled back with one push.

## 1.0.5 — 2026-11-29
- **Standard** is released again, next to Free (same features for now).
- Automatic captions where Hugging Face is blocked (e.g. claude.ai without the extra allowed domains): the
  whisper model now also comes from a mirror on GitHub (`nhathm/nve-resources`, every file checked by SHA-256),
  in every edition. `nve doctor` shows `whisper-git` when it will be used.
- Google Drive: videos in a subfolder of google-raw-input (e.g. `Video-1111`) are listed and can be fetched one
  by one or the whole folder at once; they keep their folder on the computer.

## 1.0.4 — 2026-11-17
- **Voice-over track**: `tracks.audio` entries of kind `voice` (a spoken clip at `at`, with its word transcript)
  are mixed in and their words become captions. A video range with `"mute": true` now also drops its captions.
- Fixed: product videos made only of photos failed at the plan step (no frame read from a still with ffmpeg 7).
- Fixed: videos rendered with HyperFrames came out about 3 dB quieter than the -14 LUFS target.

## 1.0.3 — 2026-11-16
- Guide for Google Drive from the iPhone, in Vietnamese: [GOOGLE-DRIVE.md](GOOGLE-DRIVE.md) (update, check the version,
  connect Drive, upload, list, download and edit).

## 1.0.2 — 2026-11-16
- **Google Drive in / out** for Claude Code on your computer, so big videos can come from and go back to your
  phone through Drive: type `/nve setup-gg-drive` once while at the computer (sign in to Google in the browser),
  then upload videos to Drive › nve › google-raw-input; finished videos appear in Drive › nve ›
  google-edited-output. Nothing is ever deleted and no share links are made. Not on claude.ai.

## 1.0.1 — 2026-11-16
- The skill reads extra guides shipped with the install, when there are any.
- Whisper models come from Hugging Face only.

## 1.0.0 — 2026-11-16 · first official release

nve 1.0 is the first release we call finished: an AI editor inside Claude that takes raw clips to a ready-to-post
short video, with captions, a hook, motion graphics, transitions, music and a quality check, and that learns
your taste as you correct it.

### Captions
- **New default look** `core:caption.bold-outline`: no background, white heavy words with a dark outline, the
  word being spoken lights up in your accent colour, keywords stay coloured with a small pop.
- Two more looks: `core:caption.word-box` (the spoken word sits in a colour box) and `core:caption.pop-word`
  (very big, 1–3 words at a time, popping in). The dark karaoke pill stays as a choice.
- **Whole ideas, never cut mid-phrase.** Claude writes the caption lines as complete ideas
  (`style.caption.phrases`); nve aligns them on the speech, so they survive later cut changes, and lists them in
  the storyboard for review. Without them, nve breaks at sentence ends, commas and pauses, before words like
  "và / nhưng / để", and never after a word that leans on the next.
- A word cut at the edge of a range is shown once, in the range that holds most of it.

### Hook and graphics
- **Hook title** `core:hook.title`: Claude looks for the hook sentence in the first 3 seconds and puts its
  2–6 word essence on screen; words rise one by one, then a marker sweeps in behind the key words.
- **One word in its own colour**: `*word*` in stamp, hook and cover text.
- **B-roll in a rounded frame** `core:media.frame`: a video clip (muted) or photo with a border and shadow over
  the talking video, popping or sliding in.

### Transitions
- Cut effects that keep the video length: zoom punch, white flash, whip pan, glitch, shake. Between two photos:
  crossfade, slide left / up, zoom in, wipe, circle. Each comes with its own short sound.
- Off unless you ask. For a photo slideshow Claude asks which one; no answer means a random pick that stays the
  same if you render again. Jump cuts inside one clip stay clean cuts.

### Colours and choices
- `nve palette`: text colours from a reference picture, from a colour you name (made readable on video), or an
  automatic accent that stands out from your footage.
- Style questions come as buttons where the app has them.
- `nve plan refresh` now warns (`lint`) when a hook is too long to read in its time, when captions sit under the
  app's buttons, or when a transition cannot be done as asked.

### Quality
- The fallback renderer (ffmpeg/ASS) sizes caption and hook text from the font's own metrics, so it matches the
  main renderer (its captions were about 25% smaller before).
- Fixed: photos were not read at ingest with ffmpeg 7.

### Editions
- New **Free** edition (same as Standard, its own repo).
- **Newbie** now also learns the style of a sample video (`nve ref`, `nve style`), and is the only edition that
  carries the whisper model mirror on GitHub.

## 0.9.0 — 2026-11-14
- Taste log (`nve taste`, `references/taste.md`): every correction the user makes is kept in `<workspace>/taste.json` in their words, with optional defaults (`--set style.*/output.*`), limits on storyboard metrics (`--max stamps_per_min=5`, …) and banned SFX/music. `nve plan draft` applies the defaults and bans, `nve plan refresh` / `nve preview` return `taste_warnings`, banned SFX are skipped in the mix (`style.ban_sfx`). Cloud: `nve taste export` / `import` carry it between chats. Idea from kurbaitaev/ghost-editor (MIT).
- Sample style by hand (`references/analyze.md`): when the user shows a sample video, Claude takes its design language (fonts, colours, text treatments, pace, music feel) and applies it to the user's own footage and words; the sample's content is never copied and the scratch project is deleted afterwards.
- Better shot detection for `nve shots` and the visual cut strategy: same-camera jump cuts, flashes no longer counted as cuts, fades through black or white, short inserts kept, fade-in openings joined to the first shot. Adapted from rea-video (Apache-2.0, `core/nve/analyze/NOTICE`), numpy only; ffmpeg scene detection stays as the fallback.
- Soundtrack analysis (`nve.analyze.beat`, adapted from rea-video): voice / music presence, tempo with half / double alternatives, beat grid, music sections, a no-drums guard, whether cuts land on the beat, and the music's character (brightness, drums, energy, mood hint; tempo and drums only count with a clear beat, so speech is not mistaken for drums). Groundwork for the beat cut strategy.
- New block `core:media.wall`: a full-screen picture over the talking video while the voice keeps going (e.g. a wall of the creator's past videos), zooming towards a focus point brought to the centre as far as the edges allow, with an optional tint and a centre badge (view count with an eye icon). Back-to-back walls join with a hard cut. Both compose engines (HyperFrames; ffmpeg zoompan in the ASS fallback).
- `nve new --name <name>` without files makes an empty project.

## 0.8.0 — 2026-11-14
- Shell skill (`shells/nve/SKILL.md`) is now written in English like every other skill file; behaviour unchanged (git clone first, `add_repo` as fallback, short non-technical replies in the user's language).
- Style questions (`references/style.md`) are written in English and asked in the user's language; the key warning in `references/connections.md` is said in the user's language.
- `INSTALL.md`: install prompt is silent, clones with git, and replies with one fixed sentence telling the user to send a video and type `/nve`.

## 0.7.1 — 2026-11-14
- Install prompt (claude.ai): fetch the shell skill with `git clone` first, `add_repo` only as a fallback.

## 0.7.0 — 2026-11-14
- claude.ai Free: shell skill clones the repo with plain `git clone` first (no `add_repo` on Free), `add_repo` only after two failed clones; claude.ai is recognised by `/mnt/user-data` or `/home/claude`.
- `nve doctor` knows when captions are impossible (Free: no domain can be added): one line "paste the spoken words to make captions" instead of the allowlist steps; Standard adds a gentle hint that Claude Pro gets automatic captions. Install docs: nve needs a paid Claude plan (Pro or higher).
- Whisper (Node) is skipped when huggingface.co is blocked; every `npx` runs from a neutral folder with `npm_config_prefix` from `~/.npmrc` (fixes "prefix cannot be changed from project config").
- faster-whisper gets a float32 16 kHz array decoded by nve (newer PyAV broke `decode_audio`).
- Resources catalog `resources.json` + `nve.resources`: large files (models first) pinned by repo folder, version and SHA-256 of every file, fetched with a sparse partial git clone of `nhathm/nve-resources` (only github.com needed; ~8 s for whisper-small on a claude.ai sandbox), parts joined and cached in `~/.cache/nve/<id>/<version>`.
- New **newbie** edition (`build/export_newbie.py`, `EDITION.json` `"resources": ["whisper-small"]`): when Hugging Face is blocked, whisper-small (CTranslate2 int8) comes from nve-resources.
- Exports keep each public repo's own README / LICENSE.

## 0.6.0 — 2026-11-13
- Claude Code: the folder Claude Code is opened in becomes the workspace. Install = open Claude Code in an empty folder, `/plugin marketplace add` + `/plugin install`, new session, `/nve`: the skill runs `nve-setup` on first use (home folder → `~/nve-studio`; inside an existing workspace → that one).
- `nve init` remembers the workspace (`~/.nve/workspace`), so `/nve` still finds it from another folder.

## 0.5.0 — 2026-11-13
- Retry once: nve retries a failed install/download/network step exactly once (`pip install faster-whisper`, whisper model download, `npx` whisper, Scribe network/5xx errors), then reports the error. Same rule in the skill for commands Claude runs (hard rule 13) and in the shell skill for clone/fetch.
- Network allowlist on claude.ai: `nve doctor` on cloud checks `api.elevenlabs.io` and `huggingface.co` and marks blocked hosts; `nve connect network` and `INSTALL.md` explain adding `api.elevenlabs.io`, `huggingface.co`, `*.huggingface.co`, `*.hf.co` in Settings → Capabilities on the web or desktop app (account-wide, so iPhone chats use it too).

- Claude Code plugin installs the `stable` branch (marketplace source `ref: stable`), not whatever is on `main`.
- `nve engines` / doctor no longer pip-install faster-whisper as a side effect; it is installed on first transcription.
- Plain, short replies: the skill and shell skill tell Claude not to mention commits, branches, paths or engine names unless asked; the install prompt asks for one sentence and the file unchanged.

## 0.4.0 — 2026-11-13
- One deliverable: `final_vN.mp4` only (`--phone` for a smaller copy on request).
- Cover image: `storyboard.cover` (frame time + hook title + emoji) renders `final_vN_cover.jpg` with the same engine; shown first on the preview sheet.
- Option to prepend the cover to the video (`cover.prepend`, default 1 s).

## 0.3.0 — 2026-11-13
- Clips without speech: ingest measures loudness and asks whether to drop the clip's own sound (`sources[].audio: "mute"`, or `mute` on one range).
- Background music: 6 bundled tracks (Kevin MacLeod, CC BY 4.0, normalised to −14 LUFS) with mood tags (`nve assets list bgm`); HeyGen catalog search into the library (`nve assets fetch-bgm --intent …`).
- Credits: renders write `final_vN.credits.txt` with the attribution lines the licences require (music, Noto emoji).
- Green screen (Standard): detection, keyfill → greenkey, flip, gradient/section/image backgrounds.
- Transcript review for whisper transcripts; pause detection repairs whisper word timings; faster-whisper fallback; speech estimated from audio when nothing can transcribe.
- Cloud: shell skill (`shells/nve`) loads `stable` on claude.ai; Claude Code uses the plugin; cross-OS launcher + `nve-setup`.
- Short `INSTALL.md`.

## 0.1.0 — 2026-11-13
- First release: storyboard engine, `/nve` skill, talking-head and product-ad templates, HyperFrames + ffmpeg/ASS engines.
