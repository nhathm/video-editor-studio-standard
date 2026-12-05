# Running on claude.ai (cloud sandbox, also the Claude iPhone/Android app)

## Install (once per account)

Install the **shell skill** (`shells/nve/SKILL.md`, steps in `INSTALL.md`). In each conversation it loads the
current release tag named by the repo's `channel` branch, falling back to the previous release or the copy
that ran last time. Fallback: upload `nve-cloud-<edition>-<version>.zip` (`build/pack.py`) in
Settings → Capabilities → Skills.

## Network allowlist (once per account)

The sandbox may only reach allowed domains. Package hosts (github.com, PyPI, npm) are reachable without
adding them, and that is all nve strictly needs: the asset library (SFX, BGM, emoji) and the whisper
models (large-v3-turbo, 814 MB; whisper-small as the fallback) come from the git mirror `nhathm/nve-resources`. Optional domains:

| Domain | For |
|---|---|
| `api.elevenlabs.io` | Scribe transcripts (with an ElevenLabs key) |
| `huggingface.co`, `*.huggingface.co`, `*.hf.co` | whisper model from Hugging Face (the git mirror covers it when blocked) |

`nve doctor` on cloud checks these and marks a blocked host `BLOCKED`. Send the user to the allowlist only
when it matters: they have an ElevenLabs key and `api.elevenlabs.io` is blocked, or doctor reports
`captions: []` (github.com blocked too). Then tell the user (in their language):

1. Open **claude.ai in a web browser or the desktop app**. The iOS app's Settings → Capabilities has no
   "Additional allowed domains" field.
2. Settings → Capabilities: "Code execution and file creation" on; add the four domains above to
   "Additional allowed domains".
3. The list is stored on the account, and the code runs in Anthropic's cloud sandbox, not on the phone, so
   chats opened on iPhone use it too. Adding it once on the web is enough. Start a new chat afterwards.

`nve connect network` prints the same steps.

**Free plan** (not a target: nve is for paid plans, Claude Pro or higher): only package hosts (github.com, PyPI, npm, …) are reachable and no domain can be added; there
is no `add_repo`. nve still cuts, grades and renders (compose falls back to ASS). Captions: Scribe and the
Hugging Face whisper models are blocked, so `nve doctor` reports `captions: []` and says to paste the spoken
words; tell the user that in one line and do not send them to the allowlist settings. When github.com is
reachable, doctor reports `captions: ["whisper-git"]` instead: whisper large-v3-turbo (814 MB, peaks at ~1.6 GB of
memory; whisper-small below 3 GB) comes from the git mirror `nhathm/nve-resources` (cached in
`~/.cache/nve/<model>`), so captions work without the allowlist. The first transcript of a chat downloads it.

## Reference links (optional)

When `nve ref` exists, it downloads a sample video with yt-dlp (`pip install -U yt-dlp` in the sandbox first). The sandbox can
only fetch it when the platform is in the allowlist (`youtube.com`, `*.youtube.com`, `*.googlevideo.com`;
`facebook.com`, `*.facebook.com`, `*.fbcdn.net`; `tiktok.com`, `*.tiktok.com`, `*.tiktokcdn.com`), and YouTube
often refuses servers even then. When the download fails, ask the user in one line to send the video file.

## Per conversation

`nve doctor` reports `runtime=cloud` when `/mnt/user-data` or `/mnt/skills` exists.

- **One thread per video.** Nothing persists between threads. Start with:
  `export NVE_WORKSPACE=/tmp/nve-ws && bash <skill dir>/bin/nve init /tmp/nve-ws`
  (always call the CLI as `bash <skill dir>/bin/nve ...`: the executable bit may be lost on upload).
- Uploaded files are in `/mnt/user-data/uploads/`. Pass them to `nve new`.
- Deliver to `/mnt/user-data/outputs/`: the final video, the cover image, the credits text and `project.zip`
  (`storyboard.json`, `storyboard.md`, `analysis/`, `project.md`, without `work/`) so the user can continue later.
- Engines: without Node/Chrome, compose falls back to ffmpeg/ASS automatically (no animated emoji).
  Transcripts: Scribe (key) → faster-whisper (pip + large-v3-turbo download) → whisper (Node) → none. With none,
  nve measures speech on the audio and cuts on pauses, but there are **no captions**: tell the user and
  offer captions from a script they paste.
- Python: nve needs numpy + Pillow (usually present). Skin retouch needs opencv
  (`pip install opencv-python-headless` if PyPI is reachable); without it the look is approximated.
- Keep videos short (≤ 1–3 min): CPU and time are limited. Measure on the first run and tell the user.
- Keys: see `connections.md` (cloud-only consent rule).
- Taste (`taste.md`): lives only in this thread; at delivery give the user `nve taste export` to paste next time.
