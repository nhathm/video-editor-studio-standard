# storyboard.json (schema `nve.storyboard/1`)

`nve plan draft` writes a first version; you then edit it. `nve plan refresh <p>` validates it, writes
`storyboard.md` (what the user reads at G1) and `analysis/words_out.json` (every spoken word with its
OUTPUT time, after cuts, filler removal, speed and `text_fixes`).

```jsonc
{
  "schema": "nve.storyboard/1",
  "project": "mate thắm",
  "template": "core:talking-head",
  "cut_strategy": "speech",            // speech | visual | beat | hybrid
  "brief": "Unimate Chanh Gừng ad, Thắm talking to camera",
  "output": {"aspect": "9:16", "width": 1080, "height": 1920, "fps": 30, "speed": 1.15, "platform": "tiktok"},
  "style": {
    "look": "trong-tro",               // none | trong-tro
    "skin": true,                      // skin retouch
    "font": {"title": "Montserrat", "caption": "Montserrat"},
    "palette": {"ink": "#1F2A44", "accent": "#FFD84D", "text": "#FFFFFF", "spoken": "#9EE6FF"},
    "caption": {"block": "core:caption.bold-outline",
                "keywords": ["unimate", "chanh", "gừng", "inbox", "thắm"],   // "block": "none" = no captions
                "phrases": ["Nghiện trà sữa", "mà sợ tăng cân", "sợ vòng hai to"]},  // caption lines = whole ideas
    "transition": "none"               // default for every change of source: a name, "random" or "none"
  },
  "sources": [{"id": "a", "path": "source/IMG_2701.MOV", "kind": "video", "transcript": "analysis/transcripts/a.json",
               "denoise": "reduce"}],      // background noise: reduce (set by plan draft on noisy clips) / remove / off
  "tracks": {
    "video": [                          // SOURCE times, in playback order; a source may appear many times
      {"src": "a", "in": 0.98, "out": 6.12, "note": "hook"},
      {"src": "a", "in": 7.12, "out": 16.54, "transition": "zoom-punch"}  // INTO this range; or {"type", "duration"}
    ],
    "overlay": [                        // OUTPUT times
      {"block": "core:hook.title", "start": 0.0, "end": 2.4,
       "props": {"text": "BẠN ĐANG *UỐNG SAI*|TRÀ SỮA?"}},          // *stars* = highlighted
      {"block": "core:stamp.slam", "start": 0.08, "end": 1.30,
       "props": {"text": "NGHIỆN TRÀ SỮA", "emoji": ["1f9cb"]}},
      {"block": "core:stamp.slam", "start": 1.32, "end": 3.75,
       "props": {"text": "SỢ TĂNG CÂN|SỢ VÒNG 2 TO", "emoji": ["1f631", "1f62b"], "alt": true},
       "sfx": [{"cue": "fail", "concept": "error-beep", "at": 0.35, "volume": 0.25}]},  // extra SFX, at = after start
      {"block": "core:card.image", "start": 3.82, "end": 5.15,
       "props": {"img": "assets/unimate.png", "label": "UNIMATE"}}
    ],
    "audio": [
      {"kind": "bgm", "asset": "lib:bgm/carefree", "volume": 0.1},
      {"kind": "sfx", "cue": "ui", "concept": "notification", "at": 19.2, "volume": 0.45}
      // voice-over: {"kind": "voice", "asset": "voice/vo1.wav", "transcript": "analysis/transcripts/vo1.json",
      //               "at": 0.0, "volume": 1}  -> its words become captions from `at`
    ]
  },
  "cover": {"text": "UNIMATE|TRÀ CHANH GỪNG", "at": 3.0, "emoji": ["1f34b"],  // output time of the frame
            "prepend": true, "seconds": 1.0},     // also show it as the first second of the video
  "text_fixes": {"Tranh": "Chanh", "Inbốc": "Inbox",   // one word: regex -> replacement, captions only
                 "câu lạc bộ": "CLB"},                  // several words (case/punctuation ignored): joined into one
  "engines": {},                        // pin one, e.g. {"compose": "ass"}; empty = default chain
  "gates": {"plan": null, "preview": null, "final": null}  // set only via `nve approve`
}
```

`sources[].denoise` cleans a clip's own sound (ADR 062): `reduce` = clear voice, background about 18 dB quieter
(plan draft sets it when ingest measured noise: say so in one line, never ask), `remove` = background out (offer it
when music goes over a noisy clip), `off` or absent = original sound. The first cut with it takes about the clip's
length on claude.ai (cached after that).

A video range with `"mute": true` loses its sound **and its captions** (e.g. a sentence redone as a voice-over
that plays over it).

## Blocks (`nve block` lists them with props)

| id | what | props |
|---|---|---|
| `core:caption.bold-outline` | **default** captions: no background, white heavy text with a dark outline, 2–4 words on ≤ 2 lines, the spoken word turns accent, keywords stay accent + pop | group_min, group_max, keywords, top (fraction of height, ≤ 0.75 on vertical), size (fraction of width), uppercase |
| `core:caption.word-box` | same, the spoken word sits in a rounded accent box | same |
| `core:caption.pop-word` | very big, 1–3 words at a time, each group pops in | same (uppercase default true) |
| `core:caption.karaoke-pill` | 3–5 words on a dark pill, spoken words light up, keywords accent + pop | same |
| `core:hook.title` | the opening promise, 2–6 words in the first 2–3 s; words fade up, then an accent marker sweeps behind the `*starred*` words; whoosh + pop automatic | text (`\|` = new line, `*word*` = highlight), top, size, marker (colour; empty = accent) |
| `core:media.frame` | B-roll video or photo in a rounded frame with a white border and shadow over the talking video (voice keeps going; the clip is muted); pops in; whoosh automatic | src (project path), in (start inside the clip), top, width, aspect (4:3, 1:1, 16:9, 4:5), radius, border, anim (pop / slide-up / fade) |
| `core:stamp.slam` | big outlined text slammed in, Noto animated emoji above; SFX whoosh + impact (+ pop with emoji) added automatically | text (`\|` = new line, `*word*` = one word in its own colour), emoji [codepoints], alt, top |
| `core:card.image` | white card with an image + label, pops in; SFX pop + sparkle automatic | img (project path or `lib:img/<name>`), label, top |
| `core:media.wall` | a picture over the whole frame while the voice goes on (e.g. a wall of the creator's past videos), zooming towards `focus` (brought to the centre as far as the edges allow); optional colour tint and a badge in the middle (view count with an eye icon); stamps and captions stay on top; SFX whoosh automatic | img, focus [x, y], zoom [from, to], tint, tint_opacity, badge, badge_icon (eye / play / none), badge_color |

## Transitions (`nve transitions`)

Cut effects (any cut, length unchanged): `zoom-punch`, `flash`, `whip`, `glitch`, `shake`. Photo crossings (only
between two photos; elsewhere the closest cut effect is used and `lint` says so): `crossfade`, `slide-left`,
`slide-up`, `zoom-in`, `wipe`, `circle`. Each brings its own short SFX. `style.transition` applies to every change of
source (never to jump cuts inside one clip); `tracks.video[i].transition` sets or cancels (`"none"`) one cut.
Use few: at a change of scene, topic or product, not on every cut.

## Effects (`nve effects`)

Effects are code, listed with their params by `nve effects`. Put them on one range, or on every range via
`style.effects`; `from` / `to` limit one to a window (seconds from the range start in the output):

```jsonc
"style": {"effects": [{"id": "grain", "strength": 0.25}, {"id": "vignette", "strength": 0.4}]},
{"src": "a", "in": 12.0, "out": 14.0, "effects": [{"id": "light-leak", "side": "right"},
                                                  {"id": "zoom", "start": 1.0, "end": 1.12, "point": [0.5, 0.4]}]}
```

- Look (cheap): `grain`, `vignette`, `tint` (a colour in a blend mode: softlight, screen, overlay, multiply…).
- Per frame: `zoom`, `shake`, `rgb-split`, `impact-frames`, `light-leak`, `focus-lines`, `burst`, `sound-word`
  (`text`, title font), `flash`. Points are `[x, y]` in 0–1 of the frame: look at a preview still to place them.
- Time, on the range itself: `"hold": 1.2` freezes the frame at `in` (set `out` = `in`; no sound, no words);
  `"smooth": true` makes a slow range (`speed` < 1) interpolated instead of stuttering. A ramp = consecutive ranges
  of the same clip with falling speeds.
- An effect may carry SFX cues: `"sfx": [{"cue": "impact", "concept": "boom", "at": 0}]` (`at` from its start).
- **Anime impact** for one big moment: `nve effects preset anime-impact <p> --src a --hit <source s of the hit>
  --point <x,y of the hit> [--word "BỐP!"] [--freeze 1.6]`. It prints `ranges` (ramp, freeze with flash, impact
  frames, shake, focus lines, burst, the word and its sounds, release), `replaces` [from, to] in the source and
  `next_in`. End the range before at `replaces[0]`, put the ranges in, start the next one at `next_in`. Adds ≈ 3 s.
  Do not also add transition SFX around it. Slow-motion ranges take a while to render (motion interpolation).
- Use effects sparingly: one look for the whole video, a moment effect on one or two moments.

## Colours

`style.palette`: `ink` (outline / box, dark), `accent` (spoken word, keywords, hook marker), `text`, `spoken`
(karaoke pill only). `nve palette --image <file>` / `--accent <#hex>` / `<project>` (automatic) returns one.

## Assets

- SFX: write a **cue** and let nve pick the sound: `{"cue": "<role>", "concept": "<concept>", "at": …}`. `at` is
  where the sound's hit lands. Roles: transition, text-in, emphasis, impact, ui, riser, reveal, comedy, ambience,
  money, success, fail, camera; concepts (whoosh, pop, ding, boom, ka-ching, wrong-buzzer, sparkle…) and what
  exists: `nve assets list sfx`. Optional `intensity` 1–3, `max_len` (longest file, s). The same cue twice in a
  video gives two different sounds when the library has more. Name a file (`"asset": "lib:sfx/<name>"`, `at` =
  file start) only when the user picked that exact sound. Block and transition sounds are cues already.
- `lib:bgm/<name>`: `nve assets list bgm`.
- Emoji: Noto codepoints (`1f604` = 😄). Pick from `nve assets list emoji` (codepoint, name, category, tags;
  `--category smileys|people|animals-nature|food-drink|activities|travel-places|objects|symbols|flags`): those
  render offline or from the library. Other codepoints are downloaded once into the workspace library; if a
  codepoint has no animated version, nve warns: pick another.
- Images the user gives for cards: copy them into `projects/<p>/assets/` and reference `assets/<file>`.

## Timing tips

- Take times from `analysis/words_out.json`: a stamp starts ~0.05 s before its first word, ends at the
  next stamp or when the idea is over (min 0.8 s, ideal 1.2–3 s). Leave ≥ 0.02 s between stamps.
- A card shows only while the thing is named (start at the word, 1.2–2.5 s).
- After changing `output.speed` or `tracks.video`, re-read `words_out.json` and re-time every overlay.
- Caption phrases (`style.caption.phrases`): the spoken words in order, one entry per caption, each a
  whole idea (2–7 words); `|` inside a phrase = where its second line starts (otherwise nve picks an even split). nve aligns them on the words, so cut-away words are just skipped; a silence over 1 s
  still breaks a line. Without phrases nve breaks at punctuation and pauses, which cannot see Vietnamese compound
  words: always write them. Check `caption_lines` in the `nve plan refresh` output.
- Hook title: start at 0.0, keep it ≥ 0.6 s + 0.3 s per word (`lint` checks), end before the first stamp.
- B-roll frame: while the thing it shows is being said, 1.2–3 s; keep it above the captions and off the face.
